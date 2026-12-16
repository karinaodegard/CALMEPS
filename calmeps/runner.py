"""Kjører CALMEPS-uttrekket: én prosess per måned, logg, fremdrift og QA-Excel."""

from __future__ import annotations

import multiprocessing as mp
import os
import queue
import threading
from dataclasses import dataclass
from functools import partial
from typing import Callable

import pandas as pd

from . import core
from . import resume as R
from .geo import merge_cloud_files, month_chunks, parse_date, safe_name


@dataclass
class Job:
    project: str
    out_dir: str
    center_x: float
    center_y: float
    zone: int
    domain_km: float
    start: str = ""
    end: str = ""
    email: str = ""
    cores: int = 4
    forecast: bool = False
    grid: dict | None = None  # CALMET-gitteret (fra CALMET.inp/CALPUFF.inp) for gridded CLOUD.DAT
    lakes: bool = True  # lag også Lakes CALPUFF View-format i CALMET_READY_3D_Lakes/
    resume: bool = True  # hopp over måneder som er ferdige, og bruk dager som allerede er hentet
    refetch_gaps: bool = False  # hent dager som ble fylt med kopi (gap-fill) på nytt
    day_budget_min: float = 30.0  # gi opp en dag (gap-fill) etter så mange minutter

    def validate(self) -> None:
        if "@" not in self.email or "." not in self.email.split("@")[-1]:
            raise ValueError("MET Norway krever en gyldig e-postadresse (brukes som identifikasjon mot THREDDS).")
        if int(self.zone) not in (32, 33, 34, 35):
            raise ValueError("UTM-sonen må være 32, 33, 34 eller 35.")
        if not (-300_000 < self.center_x < 1_300_000 and 6_000_000 < self.center_y < 8_000_000):
            raise ValueError("Senteret ligger utenfor MEPS-området (sjekk koordinater og UTM-sone).")
        if self.domain_km <= 0:
            raise ValueError("Domenestørrelsen må være positiv.")
        if not self.out_dir:
            raise ValueError("Velg en mappe for resultatene.")
        if not self.forecast:
            s, e = parse_date(self.start), parse_date(self.end)
            if e < s:
                raise ValueError("Sluttdato er før startdato.")
            from datetime import date

            if e.date() > date.today():
                raise ValueError(f"Sluttdatoen {e.date().isoformat()} er i framtiden. Arkivet har bare data til og med "
                                 "i dag, og dager uten data ville blitt fylt med kopier av forrige dag. "
                                 "Bruk «Prognose» for varsel.")


def _fmt_day(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


class Runner:
    def __init__(self, job: Job, log: Callable[[str], None] = print,
                 progress: Callable[[float], None] | None = None, worker_fn=None, forecast_fn=None):
        self.job = job
        self.log = log
        self.progress = progress or (lambda f: None)
        self.worker_fn = worker_fn or core.worker_process
        self.forecast_fn = forecast_fn or core.worker_process_forecast
        self.result: tuple[bool, str] | None = None
        self.qa_file: str | None = None
        self.lakes_dir: str | None = None
        self._t0 = 0.0
        self._pool = None
        self._cancelled = False
        self._cdir = None
        self.gap_days: list[str] = []

    # ------------------------------------------------------------------ felles
    def _pump(self, q, alive: Callable[[], bool], total: int, done: int = 0):
        rows: list = []
        meta = None
        while alive() or not q.empty():
            try:
                kind, data = q.get(timeout=0.2)
            except queue.Empty:
                continue
            except (EOFError, OSError):
                break
            if kind == "progress":
                done += data
                self.progress(min(1.0, done / max(1, total)))
            elif kind == "log":
                self.log(str(data))
            elif kind == "qa_data":
                rows.extend(data[0])
                meta = data[1]
        return rows, meta

    def run(self) -> tuple[bool, str]:
        j = self.job
        try:
            j.validate()
        except ValueError as exc:
            self.result = (False, str(exc))
            return self.result
        os.makedirs(j.out_dir, exist_ok=True)
        name = safe_name(j.project)
        import time

        self._t0 = time.time() - 2
        if j.forecast:
            return self._run_forecast(name)
        all_chunks = month_chunks(parse_date(j.start), parse_date(j.end))
        total = sum(len(c[0]) for c in all_chunks)
        cdir = R.cache_dir(j.out_dir, R.cache_key(j.zone, j.center_x, j.center_y, j.domain_km, j.grid))
        self._cdir = cdir
        if j.resume:
            plan = R.plan(j.out_dir, name, all_chunks, cdir, j.refetch_gaps)
        else:
            plan = [(c, "kjør", [], None) for c in all_chunks]
        chunks = [p[0] for p in plan if p[1] != "hopp"]
        refetch = sorted({d for p in plan if p[1] == "gap" for d in p[2]})
        skipped = [p for p in plan if p[1] == "hopp"]
        done0 = sum(len(p[0][0]) for p in skipped)
        n = max(1, min(int(j.cores), max(1, len(chunks))))
        self.log(f"Starter CALMEPS {core.VERSION}: {total} dag(er) i {len(all_chunks)} måned(er), {n} parallelle prosesser.")
        if skipped:
            self.log(f"Gjenopptar: {len(skipped)} måned(er) er allerede ferdige og hoppes over "
                     f"({', '.join(f'{p[0][0][0]:%Y-%m}' for p in skipped)}).")
        if refetch:
            self.log(f"Henter på nytt {len(refetch)} dag(er) som tidligere ble fylt med kopi: "
                     f"{', '.join(_fmt_day(d) for d in refetch)}.")
        if not j.resume:
            self.log("Gjenopptak er slått av: alle måneder hentes på nytt.")
        self.log(f"Senter {j.center_x:.0f} / {j.center_y:.0f} (UTM {j.zone}), domene {j.domain_km:g} km. "
                 f"Utmappe: {j.out_dir}")
        if j.grid:
            g = j.grid
            self.log(f"CLOUD.DAT lages på CALMET-gitteret {g['NX']} × {g['NY']} à {g['DGRIDKM']:g} km.")
        ctx = mp.get_context("spawn")
        manager = ctx.Manager()
        q = manager.Queue()
        worker = partial(self.worker_fn, p_name=name, zone=str(int(j.zone)), cx=float(j.center_x),
                         cy=float(j.center_y), out_dir=j.out_dir, domain_size=float(j.domain_km),
                         user_email=j.email, q_out=q, grid_params=j.grid,
                         cache_dir=cdir if j.resume else None,
                         day_budget_s=max(1.0, float(j.day_budget_min)) * 60.0, refetch=refetch)
        results: list = []
        errors: list = []

        def run_pool():
            if not chunks:
                return
            try:
                with ctx.Pool(processes=n) as pool:
                    self._pool = pool
                    results.extend(pool.map(worker, chunks))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        t = threading.Thread(target=run_pool, daemon=True)
        t.start()
        self.progress(done0 / max(1, total))
        rows, meta = self._pump(q, t.is_alive, total, done0)
        t.join()
        try:
            manager.shutdown()
        except Exception:  # noqa: BLE001
            pass
        if self._cancelled:
            self.result = (False, "Avbrutt.")
            return self.result
        if errors:
            self.result = (False, f"CALMEPS feilet: {errors[0]}")
            return self.result
        for r in results:
            self.log(str(r))
        if j.resume:  # QA også for måneder fra tidligere kjøringer
            rows, meta = self._qa_from_cache(all_chunks, rows, meta)
        self._save_qa(rows, meta, name)
        merged = merge_cloud_files(j.out_dir)
        if merged:
            self.log(f"Samlet sky-fil: {merged}")
        n_ok = sum(1 for r in results if "complete" in str(r)) + len(skipped)
        self._export_lakes(name, self._month_files(all_chunks, name) if j.resume else None)
        self._report_gaps(all_chunks)
        self.progress(1.0)
        self.result = (n_ok == len(all_chunks), f"CALMEPS ferdig: {n_ok} av {len(all_chunks)} måned(er) OK.")
        return self.result

    # ------------------------------------------------------------------ gjenopptak
    def _month_files(self, chunks, name):
        files = []
        for c in chunks:
            st = R.read_status(self._cdir, c[0])
            f = os.path.join(self.job.out_dir, st["fil"]) if st else R.find_dat(self.job.out_dir, name, c[0])
            if f and os.path.exists(f):
                files.append(f)
        return files

    def _qa_from_cache(self, chunks, rows, meta):
        allrows = list(rows)
        for c in chunks:
            got = R.load_qa(self._cdir, c[0])
            if got:
                allrows.extend(got[0])
                meta = meta or got[1]
        if not allrows:
            return rows, meta
        df = pd.DataFrame(allrows).drop_duplicates(subset="Timestamp", keep="last")
        return df.to_dict("records"), meta

    def _report_gaps(self, chunks):
        gaps = []
        for c in chunks:
            st = R.read_status(self._cdir, c[0])
            if st:
                gaps.extend(st.get("gap_fill", []))
        self.gap_days = sorted(gaps)
        if gaps:
            self.log(f"OBS: {len(gaps)} dag(er) er fylt med kopi av nabodag (gap-fill): "
                     f"{', '.join(_fmt_day(d) for d in self.gap_days)}. Kjør på nytt med «Hent gap-fill-dager "
                     "på nytt» for å prøve dem igjen – resten hoppes over.")

    def _run_forecast(self, name: str) -> tuple[bool, str]:
        j = self.job
        self.log(f"Starter CALMEPS {core.VERSION} prognose (nyeste varsel). Utmappe: {j.out_dir}")
        q: queue.Queue = queue.Queue()
        out: list = []

        def work():
            try:
                out.append(self.forecast_fn(name, str(int(j.zone)), float(j.center_x), float(j.center_y),
                                            j.out_dir, float(j.domain_km), j.email, q))
            except Exception as exc:  # noqa: BLE001
                out.append(f"Prognose feilet: {exc}")

        t = threading.Thread(target=work, daemon=True)
        t.start()
        rows, meta = self._pump(q, t.is_alive, 1)
        t.join()
        res = str(out[0]) if out else "Prognose feilet."
        self.log(res)
        self._save_qa(rows, meta, name + "_PROGNOSE")
        self._export_lakes(name)
        self.progress(1.0)
        self.result = ("fullført" in res or "complete" in res, res)
        return self.result

    def _export_lakes(self, name: str, files: list | None = None):
        """Lakes CALPUFF View-format av 3D.DAT-filene for perioden (eller fra denne kjøringen)."""
        if not self.job.lakes:
            return
        import glob

        if files is None:
            files = [f for f in glob.glob(os.path.join(self.job.out_dir, "MEPS_*_3D.DAT"))
                     if os.path.getmtime(f) >= self._t0]
        try:
            from .lakes import export_lakes

            self.lakes_dir = export_lakes(files, self.job.out_dir, name, log=self.log)
            if self.lakes_dir:
                self.log(f"Lakes CALPUFF View-filer: {self.lakes_dir}")
        except Exception as exc:  # noqa: BLE001
            self.log(f"Feil ved Lakes-konvertering: {exc}")

    def cancel(self):
        self._cancelled = True
        if self._pool is not None:
            try:
                self._pool.terminate()
            except Exception:  # noqa: BLE001
                pass

    def _save_qa(self, rows, meta, name: str):
        if not rows:
            return
        fn = os.path.join(self.job.out_dir, f"QA_Data_{name}.xlsx")
        try:
            df = pd.DataFrame(rows).sort_values("Timestamp")
            with pd.ExcelWriter(fn, engine="openpyxl") as writer:
                df.to_excel(writer, index=False, sheet_name="QA_Timeseries")
                if meta:
                    pd.DataFrame([
                        {"Property": "Latitude", "Value": meta[0]},
                        {"Property": "Longitude", "Value": meta[1]},
                        {"Property": "UTM_X", "Value": meta[2]},
                        {"Property": "UTM_Y", "Value": meta[3]},
                    ]).to_excel(writer, index=False, sheet_name="Metadata")
            self.qa_file = fn
            self.log(f"Lagret QA-data: {fn}")
        except Exception as exc:  # noqa: BLE001
            self.log(f"Feil ved lagring av QA: {exc}")
