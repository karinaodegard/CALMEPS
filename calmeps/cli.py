"""Kommandolinje og selvtester.

Uten argumenter startes GUI-et. Eksempel uten GUI:
    CALMEPS --lat 60.365 --lon 5.348 --domene 15 --fra 2026-11-30 --til 2026-12-01 \\
            --epost navn@firma.no --mappe ./ut
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .geo import DOMAIN_CHOICES_KM, domain_choice_for, latlon_to_utm, read_inp, utm_to_latlon, utm_zone_norway


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="CALMEPS", description="MEPS (MET Norway) til CALMET 3D.DAT og CLOUD.DAT.")
    p.add_argument("--version", action="version", version=f"CALMEPS {__version__}")
    p.add_argument("--inp", help="hent gitter, sone og periode fra CALMET.inp eller CALPUFF.inp "
                                 "(gir også CLOUD.DAT på CALMET-gitteret)")
    p.add_argument("--prosjekt", help="prosjektnavn (brukes i filnavn)")
    p.add_argument("--lat", type=float)
    p.add_argument("--lon", type=float)
    p.add_argument("--x", type=float, help="UTM øst (m)")
    p.add_argument("--y", type=float, help="UTM nord (m)")
    p.add_argument("--sone", type=int, choices=[32, 33, 34, 35], help="UTM-sone (standard: automatisk)")
    p.add_argument("--domene", type=int, choices=list(DOMAIN_CHOICES_KM), help="side i kvadratet (km)")
    p.add_argument("--fra", help="startdato ÅÅÅÅ-MM-DD")
    p.add_argument("--til", help="sluttdato ÅÅÅÅ-MM-DD")
    p.add_argument("--epost", help="e-post (MET Norway krever identifikasjon)")
    p.add_argument("--mappe", help="utmappe")
    p.add_argument("--kjerner", type=int, default=4)
    p.add_argument("--prognose", action="store_true", help="hent nyeste varsel i stedet for arkivet")
    p.add_argument("--ikke-gjenoppta", action="store_true",
                   help="hent alle måneder på nytt (standard: hopp over ferdige måneder og dager)")
    p.add_argument("--hent-gap", action="store_true",
                   help="hent dager som ble fylt med kopi (gap-fill) i en tidligere kjøring, på nytt")
    p.add_argument("--gi-opp-min", type=float, default=30.0,
                   help="minutter før en dag som ikke lar seg hente, gis opp og fylles (standard 30)")
    p.add_argument("--ikke-lakes", action="store_true",
                   help="ikke lag Lakes CALPUFF View-format (CALMET_READY_3D_Lakes/)")
    p.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--selftest-gui", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--selftest-net", action="store_true", help=argparse.SUPPRESS)
    return p


def job_from_args(a):
    from .runner import Job

    d = read_inp(a.inp) if a.inp else {}
    zone = a.sone or d.get("utm_zone")
    grid = d.get("grid")
    if a.x is not None and a.y is not None:
        if not zone:
            raise SystemExit("Oppgi --sone sammen med --x/--y.")
        cx, cy = a.x, a.y
        grid = None
    elif a.lat is not None and a.lon is not None:
        zone = zone or utm_zone_norway(a.lon)
        cx, cy = latlon_to_utm(a.lat, a.lon, zone)
        grid = None
    elif "center_x" in d:
        cx, cy = d["center_x"], d["center_y"]
    else:
        raise SystemExit("Oppgi senter med --lat/--lon, --x/--y eller --inp.")
    if grid and int(grid["IUTMZN"]) != int(zone):
        grid = None
    dom = a.domene or (domain_choice_for(d["domain_km"]) if "domain_km" in d else 15)
    if not a.mappe:
        raise SystemExit("Oppgi --mappe.")
    return Job(project=a.prosjekt or d.get("project_name") or "CALMEPS", out_dir=a.mappe, center_x=float(cx),
               center_y=float(cy), zone=int(zone), domain_km=float(dom), start=a.fra or d.get("start_date", ""),
               end=a.til or d.get("end_date", ""), email=a.epost or "", cores=a.kjerner, forecast=a.prognose,
               grid=grid, lakes=not a.ikke_lakes, resume=not a.ikke_gjenoppta, refetch_gaps=a.hent_gap,
               day_budget_min=a.gi_opp_min)


def check_opendap(email: str, out_dir: str | None = None) -> tuple[bool, list[str]]:
    """Sjekker forbindelsen til thredds.met.no både med requests og med netCDF-biblioteket (OPeNDAP).

    Returnerer (ok, linjer med resultat). Brukes av «Test forbindelse» og --selftest-net.
    """
    import os
    import tempfile
    from datetime import date, timedelta

    import netCDF4

    from . import core

    lines = [f"netCDF4 {netCDF4.__version__}, netCDF-C {netCDF4.__netcdf4libversion__}"]
    d_out = out_dir if out_dir and os.path.isdir(out_dir) else tempfile.mkdtemp()
    core.setup_dods_conf(d_out, email)
    if os.environ.get("https_proxy"):
        lines.append(f"Proxy: {os.environ['https_proxy']}")
    urls = []
    for back in range(5, 10):
        d = date.today() - timedelta(days=back)
        urls.append(f"https://thredds.met.no/thredds/dodsC/meps25epsarchive/{d:%Y/%m/%d}/"
                    f"meps_det_ml_{d:%Y%m%d}T00Z.ncml")
    import time

    import xarray as xr

    errors = []
    for url in urls:
        name = url.rsplit('/', 1)[-1]
        t0 = time.time()
        code, _ = core.probe_dap(url)
        dt = time.time() - t0
        lines.append(f"HTTPS {name}.das: " + (f"HTTP {code} ({dt:.0f} s)" if code else f"ingen svar etter {dt:.0f} s"))
        if code not in (None, 200):
            errors.append(f"{name}: HTTP {code}")
            continue
        ok_any = False
        for engine in ("netcdf4", "pydap"):
            if engine == "pydap" and not core.pydap_available():
                continue
            try:
                ds = (xr.open_dataset(url, engine="netcdf4", chunks=None) if engine == "netcdf4"
                      else core.open_pydap(url))
                v = ds["air_temperature_ml"].isel(time=0, hybrid=-1, y=slice(500, 502), x=slice(400, 402)).values
                ds.close()
                lines.append(f"OPeNDAP OK med {engine}: {name} (T = {float(v.ravel()[0]) - 273.15:.1f} °C)")
                ok_any = True
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{engine} {name}: {type(exc).__name__}: {exc}")
        if ok_any:
            if any(e.startswith("netcdf4 ") for e in errors):
                lines.append("netCDF-biblioteket virker ikke her, men pydap gjør det. CALMEPS bytter "
                             "automatisk til pydap under uttrekket.")
            return True, lines
    lines += [f"OPeNDAP FEIL: {e}" for e in errors[:4]]
    if any("HTTP 4" in e or "HTTP 5" in e for e in errors):
        lines.append("THREDDS avviser eller er overbelastet akkurat nå. Prøv igjen om litt, og kjør "
                     "bare ett uttrekk om gangen fra samme nettverk.")
    else:
        lines.append("Forbindelsen til MET virker ikke fra netCDF-biblioteket.")
    return False, lines


def selftest() -> int:
    import numpy  # noqa: F401
    import openpyxl  # noqa: F401
    import pandas  # noqa: F401
    import xarray  # noqa: F401
    import netCDF4

    from . import core, plot  # noqa: F401

    x, y = latlon_to_utm(60.365, 5.348, 32)
    lat, lon = utm_to_latlon(x, y, 32)
    assert abs(lat - 60.365) < 1e-6 and abs(lon - 5.348) < 1e-6, "PROJ-feil"
    print(f"PROJ OK ({x:.1f}, {y:.1f})")
    print(f"netCDF4 {netCDF4.__version__}, netCDF-C {netCDF4.__netcdf4libversion__}")
    print(f"CALMEPS {__version__} (kjerne {core.VERSION}) OK")
    return 0


def selftest_gui() -> int:
    import tkinter as tk

    from .gui import App, set_window_icon

    root = tk.Tk()
    root.withdraw()
    ikon = set_window_icon(root)
    print("Vindusikon:", "OK" if ikon else "ikke brukt (macOS bruker ikonet i .app)", flush=True)
    if root.tk.call("tk", "windowingsystem") != "aqua":
        assert ikon, "vindusikonet ble ikke lastet"
    app = App(root)
    app.v_email.set("test@example.com")
    app.set_center(60.365, 5.348)
    job = app.make_job(False)
    assert job.zone == 32 and abs(job.center_x - 297630) < 2000, job
    app.mapview.update_idletasks()
    _stop_map(app)
    root.destroy()
    print("GUI OK", flush=True)
    _hard_exit(0)
    return 0


def _stop_map(app):
    m = getattr(app.mapview, "map", None)
    if m is not None:
        m.running = False


def _hard_exit(code: int):
    """Avslutt uten å rydde opp i tolken: tkintermapview lager bilder i bakgrunnstråder, og de kan
    krasje (segfault) når Tk avsluttes under dem."""
    import os

    for stream in (sys.stdout, sys.stderr):  # er None i Windows-programmet uten konsoll
        try:
            if stream is not None:
                stream.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(code)


def selftest_net() -> int:
    import os

    ok, lines = check_opendap(os.environ.get("CALMEPS_EPOST", "calmeps-selftest@users.noreply.github.com"))
    for line in lines:
        print(line)
    return 0 if ok else 1


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    if a.selftest:
        return selftest()
    if a.selftest_gui:
        return selftest_gui()
    if a.selftest_net:
        return selftest_net()
    from .runner import Runner

    job = job_from_args(a)
    r = Runner(job, log=lambda m: print(m, flush=True))
    ok, msg = r.run()
    print(msg, flush=True)
    return 0 if ok else 1


def entry() -> int:
    if len(sys.argv) > 1:
        return main()
    from .gui import main as gui_main

    gui_main()
    _hard_exit(0)
    return 0
