"""CALMEPS – hovedvindu: skjema til venstre, kart til høyre, logg under."""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__, settings
from .geo import (DOMAIN_CHOICES_KM, ZONES, default_period, domain_choice_for, latlon_to_utm, meps_cells,
                  parse_date, read_inp, safe_name, square_latlon, utm_to_latlon, utm_zone_norway)
from .maps import open_path, parse_number
from .mapview import MEPS_COLOR, MapView

ZONE_AUTO = "Automatisk"


def domain_label(km: int) -> str:
    half = f"{km / 2:g}".replace(".", ",")
    return f"{km} km  (±{half} km fra senter)"


DOMAIN_LABELS = {domain_label(k): k for k in DOMAIN_CHOICES_KM}


class App(ttk.Frame):
    def __init__(self, master: tk.Tk):
        super().__init__(master, padding=8)
        self.master = master
        master.title(f"CALMEPS {__version__}")
        master.minsize(1100, 720)
        self.pack(fill="both", expand=True)
        self.cfg = settings.load()
        self.ui_q: queue.Queue = queue.Queue()
        self.runner = None
        self.busy = False
        self.center: tuple[float, float] | None = None  # (lat, lon)
        self.last_qa: str | None = None
        self.grid: dict | None = None  # CALMET-gitter fra .inp
        self._updating = False

        s, e = default_period()
        self.v_project = tk.StringVar(value=self.cfg.get("project", "Prosjekt"))
        self.v_lat = tk.StringVar()
        self.v_lon = tk.StringVar()
        self.v_zone = tk.StringVar(value=self.cfg.get("zone_mode", ZONE_AUTO))
        self.v_x = tk.StringVar()
        self.v_y = tk.StringVar()
        dom = int(self.cfg.get("domain_km", 15))
        self.v_domain = tk.StringVar(value=domain_label(dom if dom in DOMAIN_CHOICES_KM else 15))
        self.v_start = tk.StringVar(value=self.cfg.get("start", s))
        self.v_end = tk.StringVar(value=self.cfg.get("end", e))
        self.v_email = tk.StringVar(value=self.cfg.get("email", ""))
        ncpu = os.cpu_count() or 2
        self.v_cores = tk.StringVar(value=str(self.cfg.get("cores", min(4, ncpu))))
        self.v_out = tk.StringVar(value=self.cfg.get("out_dir", str(settings.default_out_dir())))
        self.v_lakes = tk.BooleanVar(value=bool(self.cfg.get("lakes", True)))
        self.v_resume = tk.BooleanVar(value=bool(self.cfg.get("resume", True)))
        self.v_refetch = tk.BooleanVar(value=False)  # bevisst valg hver gang
        self.v_budget = tk.StringVar(value=str(self.cfg.get("day_budget_min", 30)))
        self.v_status = tk.StringVar(value="Velg senter i kartet.")
        self.v_info = tk.StringVar()
        self.v_days = tk.StringVar()

        self._build()
        if self.cfg.get("lat") is not None and self.cfg.get("lon") is not None:
            try:
                self.set_center(float(self.cfg["lat"]), float(self.cfg["lon"]), fit=True)
            except (TypeError, ValueError):
                pass
        self._update_days()
        master.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._poll)

    # ------------------------------------------------------------------ oppbygging
    def _build(self):
        paned = ttk.PanedWindow(self, orient="vertical")
        paned.pack(fill="both", expand=True)
        top = ttk.Frame(paned)
        paned.add(top, weight=4)
        left = ttk.Frame(top)
        left.pack(side="left", fill="y", padx=(0, 8))
        self.mapview = MapView(top, on_click=lambda la, lo: self.set_center(la, lo),
                               on_search=lambda la, lo: self.set_center(la, lo, fit=True))
        self.mapview.pack(side="left", fill="both", expand=True)

        r = 0

        def row(label, widget, extra=None):
            nonlocal r
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=2, padx=(0, 6))
            widget.grid(row=r, column=1, sticky="ew", pady=2)
            if extra is not None:
                extra.grid(row=r, column=2, sticky="w", padx=(4, 0))
            r += 1

        frm = ttk.LabelFrame(left, text="Prosjekt", padding=8)
        frm.pack(fill="x")
        frm.columnconfigure(1, weight=1)
        row("Navn:", ttk.Entry(frm, textvariable=self.v_project, width=24))
        ttk.Button(frm, text="Hent fra CALMET.inp / CALPUFF.inp…", command=self.load_inp).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(2, 0))
        r += 1
        self.lbl_grid = ttk.Label(frm, text="", foreground="#555", wraplength=330, justify="left")
        self.lbl_grid.grid(row=r, column=0, columnspan=3, sticky="w")
        r += 1

        r = 0
        frm = ttk.LabelFrame(left, text="Senter", padding=8)
        frm.pack(fill="x", pady=(8, 0))
        frm.columnconfigure(1, weight=1)
        e_lat = ttk.Entry(frm, textvariable=self.v_lat, width=14)
        e_lon = ttk.Entry(frm, textvariable=self.v_lon, width=14)
        row("Breddegrad:", e_lat)
        row("Lengdegrad:", e_lon)
        for w in (e_lat, e_lon):
            w.bind("<Return>", lambda ev: self._from_latlon())
            w.bind("<FocusOut>", lambda ev: self._from_latlon())
        cb = ttk.Combobox(frm, textvariable=self.v_zone, values=[ZONE_AUTO] + [str(z) for z in ZONES],
                          state="readonly", width=12)
        cb.bind("<<ComboboxSelected>>", lambda ev: self._zone_changed())
        self.lbl_zone = ttk.Label(frm, text="", foreground="#555")
        row("UTM-sone:", cb, self.lbl_zone)
        e_x = ttk.Entry(frm, textvariable=self.v_x, width=14)
        e_y = ttk.Entry(frm, textvariable=self.v_y, width=14)
        row("UTM øst (m):", e_x)
        row("UTM nord (m):", e_y)
        for w in (e_x, e_y):
            w.bind("<Return>", lambda ev: self._from_utm())
            w.bind("<FocusOut>", lambda ev: self._from_utm())
        ttk.Label(frm, text="Sonen må være den samme som i CALMET-prosjektet.\n"
                            "Automatisk: under 9° Ø → 32, under 15° Ø → 33, ellers 35.",
                  foreground="#666", justify="left").grid(row=r, column=0, columnspan=3, sticky="w", pady=(4, 0))

        r = 0
        frm = ttk.LabelFrame(left, text="Domene", padding=8)
        frm.pack(fill="x", pady=(8, 0))
        frm.columnconfigure(1, weight=1)
        cbd = ttk.Combobox(frm, textvariable=self.v_domain, values=list(DOMAIN_LABELS), state="readonly", width=24)
        cbd.bind("<<ComboboxSelected>>", lambda ev: self._redraw(fit=True))
        row("Størrelse:", cbd)
        ttk.Label(frm, textvariable=self.v_info, foreground="#555", justify="left", wraplength=330).grid(
            row=r, column=0, columnspan=3, sticky="w")

        r = 0
        frm = ttk.LabelFrame(left, text="Periode", padding=8)
        frm.pack(fill="x", pady=(8, 0))
        frm.columnconfigure(1, weight=1)
        e_s = ttk.Entry(frm, textvariable=self.v_start, width=12)
        e_e = ttk.Entry(frm, textvariable=self.v_end, width=12)
        row("Fra (ÅÅÅÅ-MM-DD):", e_s)
        row("Til (ÅÅÅÅ-MM-DD):", e_e, ttk.Label(frm, textvariable=self.v_days, foreground="#555"))
        for w in (e_s, e_e):
            w.bind("<FocusOut>", lambda ev: self._update_days())
            w.bind("<Return>", lambda ev: self._update_days())

        r = 0
        frm = ttk.LabelFrame(left, text="Kjøring", padding=8)
        frm.pack(fill="x", pady=(8, 0))
        frm.columnconfigure(1, weight=1)
        row("E-post (krav fra MET):", ttk.Entry(frm, textvariable=self.v_email, width=24))
        row("Prosesser:", ttk.Combobox(frm, textvariable=self.v_cores, values=["1", "2", "4", "6", "8", "12"],
                                       width=6), ttk.Label(frm, text="én per måned", foreground="#666"))
        row("Lagre i:", ttk.Entry(frm, textvariable=self.v_out, width=24),
            ttk.Button(frm, text="…", width=3, command=self.browse))
        ttk.Checkbutton(frm, text="Lag også Lakes CALPUFF View-format", variable=self.v_lakes).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(2, 0))
        r += 1
        ttk.Checkbutton(frm, text="Gjenoppta: hopp over ferdige måneder og dager", variable=self.v_resume).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=(2, 0))
        r += 1
        ttk.Checkbutton(frm, text="Hent gap-fill-dager på nytt (dager fylt med kopi)", variable=self.v_refetch).grid(
            row=r, column=0, columnspan=3, sticky="w")
        r += 1
        row("Gi opp en dag etter:", ttk.Entry(frm, textvariable=self.v_budget, width=6),
            ttk.Label(frm, text="min (fylles, kan hentes senere)", foreground="#666"))

        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=(10, 0))
        self.btn_run = ttk.Button(btns, text="Start historisk uttrekk", command=lambda: self.start(False))
        self.btn_run.pack(fill="x")
        self.btn_fc = ttk.Button(btns, text="Prognose (nyeste varsel)", command=lambda: self.start(True))
        self.btn_fc.pack(fill="x", pady=(4, 0))
        row2 = ttk.Frame(btns)
        row2.pack(fill="x", pady=(4, 0))
        self.btn_cancel = ttk.Button(row2, text="Avbryt", command=self.cancel, state="disabled")
        self.btn_cancel.pack(side="left", expand=True, fill="x")
        ttk.Button(row2, text="Åpne mappe", command=self.open_out).pack(side="left", expand=True, fill="x", padx=4)
        self.btn_plot = ttk.Button(row2, text="QA-figur", command=self.qa_plot)
        self.btn_plot.pack(side="left", expand=True, fill="x")
        self.btn_test = ttk.Button(btns, text="Test forbindelse til MET", command=self.test_connection)
        self.btn_test.pack(fill="x", pady=(4, 0))
        self.pbar = ttk.Progressbar(left, mode="determinate", maximum=100)
        self.pbar.pack(fill="x", pady=(8, 2))
        ttk.Label(left, textvariable=self.v_status, wraplength=340, justify="left").pack(anchor="w")

        logf = ttk.Frame(paned)
        paned.add(logf, weight=1)
        self.txt = tk.Text(logf, height=9, wrap="word", font=("Courier", 10))
        sb = ttk.Scrollbar(logf, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(fill="both", expand=True)
        self.log(f"CALMEPS {__version__}. Data: MEPS 2,5 km fra MET Norway (CC BY 4.0) via thredds.met.no.")

    # ------------------------------------------------------------------ senter og domene
    def zone(self) -> int:
        z = self.v_zone.get()
        if z != ZONE_AUTO:
            return int(z)
        if self.center is None:
            return 33
        return utm_zone_norway(self.center[1])

    def domain_km(self) -> int:
        return DOMAIN_LABELS.get(self.v_domain.get(), 15)

    def set_center(self, lat: float, lon: float, fit: bool = False):
        if self.grid is not None and self.center is not None and (
                abs(lat - self.center[0]) > 1e-6 or abs(lon - self.center[1]) > 1e-6):
            self._clear_grid()
        self.center = (float(lat), float(lon))
        self._updating = True
        self.v_lat.set(f"{lat:.6f}")
        self.v_lon.set(f"{lon:.6f}")
        x, y = latlon_to_utm(lat, lon, self.zone())
        self.v_x.set(f"{x:.0f}")
        self.v_y.set(f"{y:.0f}")
        self._updating = False
        self._redraw(fit=fit)

    def _from_latlon(self):
        if self._updating:
            return
        try:
            lat, lon = parse_number(self.v_lat.get()), parse_number(self.v_lon.get())
        except ValueError:
            return
        if self.center and abs(lat - self.center[0]) < 1e-9 and abs(lon - self.center[1]) < 1e-9:
            return
        if 50 < lat < 75 and -5 < lon < 40:
            self.set_center(lat, lon, fit=True)

    def _from_utm(self):
        if self._updating:
            return
        try:
            x, y = parse_number(self.v_x.get()), parse_number(self.v_y.get())
        except ValueError:
            return
        if self.center:
            x0, y0 = latlon_to_utm(*self.center, self.zone())
            if abs(x - x0) < 0.5 and abs(y - y0) < 0.5:
                return
        if not (-300_000 < x < 1_300_000 and 6_000_000 < y < 8_000_000):
            return
        lat, lon = utm_to_latlon(x, y, self.zone())
        self._clear_grid()
        self.center = (lat, lon)
        self._updating = True
        self.v_lat.set(f"{lat:.6f}")
        self.v_lon.set(f"{lon:.6f}")
        self._updating = False
        self._redraw(fit=True)

    def _zone_changed(self):
        if self.center:
            self.set_center(*self.center)
        else:
            self._redraw()

    def _redraw(self, fit: bool = False):
        zone = self.zone()
        self.lbl_zone.configure(text=f"→ {zone}" if self.v_zone.get() == ZONE_AUTO and self.center else "")
        km = self.domain_km()
        n = meps_cells(km)
        self.v_info.set(f"Rødt kvadrat: valgt domene, {km} × {km} km.\n"
                        f"Blått: omtrentlig MEPS-uttrekk, {n} × {n} celler à 2,5 km.")
        if self.center is None:
            return
        lat, lon = self.center
        x, y = latlon_to_utm(lat, lon, zone)
        ring = square_latlon(x, y, zone, km)
        self.mapview.set_center(lat, lon)
        self.mapview.set_polygon("meps", square_latlon(x, y, zone, n * 2.5), color=MEPS_COLOR, width=1)
        self.mapview.set_polygon("domene", ring)
        if fit:
            self.mapview.fit(square_latlon(x, y, zone, n * 2.5))
        self.v_status.set(f"Senter {x:.0f} / {y:.0f} (UTM {zone}). Domene {km} km.")

    def _update_days(self):
        try:
            d = (parse_date(self.v_end.get()) - parse_date(self.v_start.get())).days + 1
            self.v_days.set(f"{d} dag(er)" if d > 0 else "ugyldig")
        except ValueError:
            self.v_days.set("ugyldig dato")

    # ------------------------------------------------------------------ handlinger
    def browse(self):
        p = filedialog.askdirectory(initialdir=self.v_out.get() or str(settings.default_out_dir()))
        if p:
            self.v_out.set(p)

    def open_out(self):
        p = self.v_out.get()
        if p:
            os.makedirs(p, exist_ok=True)
            open_path(p)

    def load_inp(self):
        fn = filedialog.askopenfilename(title="Velg CALMET.inp eller CALPUFF.inp",
                                        filetypes=[("CALMET/CALPUFF", "*.inp *.INP"), ("Alle filer", "*.*")])
        if fn:
            self.apply_inp(fn)

    def apply_inp(self, fn: str):
        try:
            d = read_inp(fn)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Kontrollfil", f"Kunne ikke lese {os.path.basename(fn)}:\n{exc}")
            return
        self.v_zone.set(str(d["utm_zone"]))
        lat, lon = utm_to_latlon(d["center_x"], d["center_y"], d["utm_zone"])
        self.grid = None
        km = domain_choice_for(d["domain_km"])
        self.v_domain.set(domain_label(km))
        if d.get("start_date"):
            self.v_start.set(d["start_date"])
        if d.get("end_date"):
            self.v_end.set(d["end_date"])
        self.set_center(lat, lon, fit=True)
        self.grid = g = d["grid"]
        self.lbl_grid.configure(text=f"Gitter fra {os.path.basename(fn)}: {g['NX']} × {g['NY']} à {g['DGRIDKM']:g} km "
                                     f"(UTM {g['IUTMZN']}). CLOUD.DAT lages på dette gitteret.")
        self._update_days()
        self.log(f"Hentet gitter, sone og periode fra {fn}. Domene {d['domain_km']:g} km → valgt {km} km.")

    def _clear_grid(self):
        if self.grid is not None:
            self.grid = None
            self.lbl_grid.configure(text="")
            self.log("Senteret er flyttet – CLOUD.DAT lages ikke lenger på gitteret fra kontrollfilen.")

    def test_connection(self):
        email = self.v_email.get().strip() or "calmeps-test@example.com"
        self.btn_test.configure(state="disabled")
        self.log("Tester forbindelsen til thredds.met.no …")

        def work():
            from .cli import check_opendap

            ok, lines = check_opendap(email, self.v_out.get().strip() or None)
            self.ui_q.put(("test", (ok, lines)))

        threading.Thread(target=work, daemon=True).start()

    def make_job(self, forecast: bool):
        from .runner import Job

        if self.center is None:
            raise ValueError("Velg et senter i kartet (eller skriv inn koordinater).")
        zone = self.zone()
        x, y = latlon_to_utm(*self.center, zone)
        cores = int(parse_number(self.v_cores.get() or "1"))
        job = Job(project=safe_name(self.v_project.get()), out_dir=self.v_out.get().strip(), center_x=x, center_y=y,
                  zone=zone, domain_km=float(self.domain_km()), start=self.v_start.get(), end=self.v_end.get(),
                  email=self.v_email.get().strip(), cores=max(1, cores), forecast=forecast,
                  grid=self.grid if (self.grid and int(self.grid["IUTMZN"]) == zone) else None,
                  lakes=bool(self.v_lakes.get()), resume=bool(self.v_resume.get()),
                  refetch_gaps=bool(self.v_refetch.get() and self.v_resume.get()),
                  day_budget_min=max(5.0, float(parse_number(self.v_budget.get() or "30"))))
        job.validate()
        return job

    def start(self, forecast: bool):
        if self.busy:
            return
        try:
            job = self.make_job(forecast)
        except ValueError as exc:
            messagebox.showerror("CALMEPS", str(exc))
            return
        from .runner import Runner

        self.save_settings()
        self.busy = True
        self._set_buttons()
        self.pbar["value"] = 0
        self.v_status.set("Kjører …")
        self.runner = Runner(job, log=lambda m: self.ui_q.put(("log", m)),
                             progress=lambda f: self.ui_q.put(("progress", f)))

        def work():
            try:
                res = self.runner.run()
            except Exception as exc:  # noqa: BLE001
                res = (False, f"Uventet feil: {exc}")
            self.ui_q.put(("done", res))

        threading.Thread(target=work, daemon=True).start()

    def cancel(self):
        if self.runner is not None:
            self.runner.cancel()
            self.log("Avbryter …")

    def qa_plot(self):
        qa = self.last_qa
        if not qa or not os.path.exists(qa):
            qa = filedialog.askopenfilename(title="Velg QA-fil", initialdir=self.v_out.get(),
                                            filetypes=[("QA-data", "QA_Data_*.xlsx"), ("Excel", "*.xlsx")])
            if not qa:
                return
        try:
            from .plot import create_meps_composite_plot

            out, msg = create_meps_composite_plot(qa)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("QA-figur", str(exc))
            return
        if msg:
            self.log(msg)
        self.log(f"QA-figur: {out}")
        open_path(out)

    def _set_buttons(self):
        st = "disabled" if self.busy else "normal"
        for b in (self.btn_run, self.btn_fc, self.btn_plot):
            b.configure(state=st)
        self.btn_cancel.configure(state="normal" if self.busy else "disabled")

    def _poll(self):
        try:
            while True:
                kind, data = self.ui_q.get_nowait()
                if kind == "log":
                    self.log(data)
                elif kind == "progress":
                    self.pbar["value"] = data * 100
                elif kind == "test":
                    ok, lines = data
                    self.btn_test.configure(state="normal")
                    for line in lines:
                        self.log(line)
                    (messagebox.showinfo if ok else messagebox.showerror)(
                        "Forbindelse", "\n".join(lines[-3:]))
                elif kind == "done":
                    ok, msg = data
                    self.busy = False
                    self._set_buttons()
                    self.log(("FERDIG: " if ok else "FEIL: ") + msg)
                    self.v_status.set(msg)
                    if self.runner is not None and self.runner.qa_file:
                        self.last_qa = self.runner.qa_file
                    (messagebox.showinfo if ok else messagebox.showwarning)("CALMEPS", msg)
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def log(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self.txt.insert("end", f"[{ts}] {msg}\n")
        self.txt.see("end")

    def save_settings(self):
        d = dict(self.cfg)
        d.update(project=self.v_project.get(), zone_mode=self.v_zone.get(), domain_km=self.domain_km(),
                 start=self.v_start.get(), end=self.v_end.get(), email=self.v_email.get().strip(),
                 cores=self.v_cores.get(), out_dir=self.v_out.get(), lakes=bool(self.v_lakes.get()),
                 resume=bool(self.v_resume.get()), day_budget_min=self.v_budget.get())
        if self.center:
            d.update(lat=self.center[0], lon=self.center[1])
        settings.save(d)
        self.cfg = d

    def on_close(self):
        if self.busy and not messagebox.askyesno("CALMEPS", "Uttrekket kjører. Avbryte og avslutte?"):
            return
        if self.busy:
            self.cancel()
        self.save_settings()
        if getattr(self.mapview, "map", None) is not None:
            self.mapview.map.running = False
        self.master.destroy()


def set_window_icon(root: tk.Tk) -> bool:
    """Ikon i tittellinjen og oppgavelinjen (Windows og Linux). På Mac brukes ikonet i .app-pakken."""
    if root.tk.call("tk", "windowingsystem") == "aqua":
        return False
    path = Path(__file__).resolve().parent / "assets" / "calmeps.png"
    try:
        root._calmeps_icon = tk.PhotoImage(file=str(path))  # behold referansen
        root.iconphoto(True, root._calmeps_icon)
        return True
    except (tk.TclError, OSError):
        return False


def main():
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("clam" if root.tk.call("tk", "windowingsystem") == "x11" else
                                  ttk.Style(root).theme_use())
    except tk.TclError:
        pass
    set_window_icon(root)
    App(root)
    root.mainloop()
