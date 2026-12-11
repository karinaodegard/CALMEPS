"""Kart med søk og bakgrunnsvalg (tkintermapview), som i mCALMET og HentBygninger."""

from __future__ import annotations

import re
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .maps import TILE_SERVERS, geocode, parse_number

try:
    import tkintermapview
except Exception:  # noqa: BLE001
    tkintermapview = None

DOMAIN_COLOR = "#d62728"
MEPS_COLOR = "#1f5fbf"


class MapView(ttk.Frame):
    """on_click(lat, lon) kalles ved klikk i kartet."""

    def __init__(self, parent, on_click=None, on_search=None, tiles: str = "Kartverket topo"):
        super().__init__(parent)
        self.on_click = on_click
        self.on_search = on_search or on_click
        self.overlays: dict[str, list] = {}
        self._marker = None
        self.var_tiles = tk.StringVar(value=tiles if tiles in TILE_SERVERS else "Kartverket topo")
        self.var_search = tk.StringVar()

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 4))
        e = ttk.Entry(top, textvariable=self.var_search, width=30)
        e.pack(side="left")
        e.bind("<Return>", lambda ev: self.search())
        ttk.Button(top, text="Søk", width=5, command=self.search).pack(side="left", padx=(4, 10))
        ttk.Label(top, text="Bakgrunn:").pack(side="left")
        cb = ttk.Combobox(top, textvariable=self.var_tiles, values=list(TILE_SERVERS), state="readonly", width=18)
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda ev: self.apply_tiles())
        ttk.Label(self, text="Søk etter adresse/sted, eller klikk i kartet for å sette senter.",
                  foreground="#555").pack(anchor="w")

        self.lbl_attr = ttk.Label(self, text="", foreground="#777")
        if tkintermapview is None:
            ttk.Label(self, text="Kartet er ikke tilgjengelig (tkintermapview mangler).").pack(expand=True)
            self.map = None
            return
        self.map = tkintermapview.TkinterMapView(self, width=640, height=520, corner_radius=0)
        self.map.pack(fill="both", expand=True)
        self.lbl_attr.pack(anchor="e")
        self.apply_tiles()
        self.map.set_position(64.5, 13.0)
        self.map.set_zoom(5)
        self.map.add_left_click_map_command(self._clicked)

    def apply_tiles(self):
        if self.map is None:
            return
        url, max_zoom, attr = TILE_SERVERS[self.var_tiles.get()]
        self.map.set_tile_server(url, max_zoom=max_zoom)
        self.lbl_attr.configure(text=attr)

    def search(self):
        text = self.var_search.get().strip()
        if not text:
            return
        m = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)\s*[,; ]\s*(-?\d+(?:[.,]\d+)?)\s*$", text)
        if m:
            a, b = parse_number(m.group(1)), parse_number(m.group(2))
            if abs(a) <= 90 and abs(b) <= 180:
                self._choose(a, b)
                return

        def work():
            hits = geocode(text)
            self.after(0, lambda: self._show_hits(text, hits))

        threading.Thread(target=work, daemon=True).start()

    def _choose(self, lat, lon):
        """Treff fra søk: sett senter og zoom inn."""
        if self.on_search:
            self.on_search(lat, lon)

    def _show_hits(self, text, hits):
        if not hits:
            messagebox.showinfo("Søk", f"Fant ingen treff for «{text}».")
            return
        if len(hits) == 1:
            self._choose(hits[0][1], hits[0][2])
            return
        win = tk.Toplevel(self)
        win.title("Velg treff")
        win.transient(self.winfo_toplevel())
        lb = tk.Listbox(win, width=60, height=min(12, len(hits)))
        for h in hits:
            lb.insert("end", h[0])
        lb.pack(fill="both", expand=True, padx=8, pady=8)
        lb.selection_set(0)

        def choose(_e=None):
            sel = lb.curselection()
            if sel:
                h = hits[sel[0]]
                self._choose(h[1], h[2])
            win.destroy()

        lb.bind("<Double-Button-1>", choose)
        lb.bind("<Return>", choose)
        ttk.Button(win, text="Velg som senter", command=choose).pack(pady=(0, 8))

    def _clicked(self, coords):
        lat, lon = coords
        if self.on_click:
            self.on_click(float(lat), float(lon))

    # ------------------------------------------------------------------ overlegg
    def set_center(self, lat: float, lon: float):
        if self.map is None:
            return
        if self._marker is not None:
            try:
                self._marker.delete()
            except Exception:  # noqa: BLE001
                pass
        self._marker = self.map.set_marker(lat, lon, text="Senter")

    def set_polygon(self, name: str, ring_latlon, color=DOMAIN_COLOR, width=2):
        self.clear(name)
        if self.map is None or len(ring_latlon) < 3:
            return
        self.overlays[name] = [self.map.set_polygon(list(ring_latlon), outline_color=color, fill_color=None,
                                                    border_width=width)]

    def clear(self, name: str):
        for obj in self.overlays.pop(name, []):
            try:
                obj.delete()
            except Exception:  # noqa: BLE001
                pass

    def fit(self, ring_latlon, pad=0.15):
        if self.map is None or not ring_latlon:
            return
        lats = [p[0] for p in ring_latlon]
        lons = [p[1] for p in ring_latlon]
        dlat = (max(lats) - min(lats)) * pad + 0.001
        dlon = (max(lons) - min(lons)) * pad + 0.002
        self.map.fit_bounding_box((max(lats) + dlat, min(lons) - dlon), (min(lats) - dlat, max(lons) + dlon))
