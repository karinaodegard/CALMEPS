"""Kommandolinje og selvtester.

Uten argumenter startes GUI-et. Eksempel uten GUI:
    CALMEPS --lat 60.365 --lon 5.348 --domene 15 --fra 2026-11-30 --til 2026-12-01 \\
            --epost navn@firma.no --mappe ./ut
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .geo import DOMAIN_CHOICES_KM, domain_choice_for, latlon_to_utm, read_mpv, utm_to_latlon, utm_zone_norway


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="CALMEPS", description="MEPS (MET Norway) til CALMET 3D.DAT og CLOUD.DAT.")
    p.add_argument("--version", action="version", version=f"CALMEPS {__version__}")
    p.add_argument("--mpv", help="hent senter, sone, domene og periode fra en .mpv-prosjektfil")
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
    p.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--selftest-gui", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--selftest-net", action="store_true", help=argparse.SUPPRESS)
    return p


def job_from_args(a):
    from .runner import Job

    d = read_mpv(a.mpv) if a.mpv else {}
    zone = a.sone or d.get("utm_zone")
    if a.x is not None and a.y is not None:
        if not zone:
            raise SystemExit("Oppgi --sone sammen med --x/--y.")
        cx, cy = a.x, a.y
    elif a.lat is not None and a.lon is not None:
        zone = zone or utm_zone_norway(a.lon)
        cx, cy = latlon_to_utm(a.lat, a.lon, zone)
    elif "center_x" in d and zone:
        cx, cy = d["center_x"], d["center_y"]
    elif "lat" in d:
        zone = zone or utm_zone_norway(d["lon"])
        cx, cy = latlon_to_utm(d["lat"], d["lon"], zone)
    else:
        raise SystemExit("Oppgi senter med --lat/--lon, --x/--y eller --mpv.")
    dom = a.domene or (domain_choice_for(d["domain_km"]) if "domain_km" in d else 15)
    out = a.mappe
    if not out and a.mpv:
        import os

        out = os.path.join(os.path.dirname(os.path.abspath(a.mpv)), "calmet_input")
    if not out:
        raise SystemExit("Oppgi --mappe.")
    return Job(project=a.prosjekt or d.get("project_name") or "CALMEPS", out_dir=out, center_x=float(cx),
               center_y=float(cy), zone=int(zone), domain_km=float(dom), start=a.fra or d.get("start_date", ""),
               end=a.til or d.get("end_date", ""), email=a.epost or "", cores=a.kjerner, forecast=a.prognose)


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

    from .gui import App

    root = tk.Tk()
    root.withdraw()
    app = App(root)
    app.v_email.set("test@example.com")
    app.set_center(60.365, 5.348)
    job = app.make_job(False)
    assert job.zone == 32 and abs(job.center_x - 297630) < 2000, job
    app.mapview.update_idletasks()
    root.destroy()
    print("GUI OK")
    return 0


def selftest_net() -> int:
    """Åpner ett MEPS-datasett over OPeNDAP og leser et lite utsnitt (sjekker DAP i netCDF-biblioteket)."""
    import os
    import tempfile
    from datetime import date, timedelta

    import xarray as xr

    from .core import setup_dods_conf

    tmp = tempfile.mkdtemp()
    setup_dods_conf(tmp, os.environ.get("CALMEPS_EPOST", "calmeps-selftest@users.noreply.github.com"))
    last = None
    for back in range(5, 12):
        d = date.today() - timedelta(days=back)
        url = (f"https://thredds.met.no/thredds/dodsC/meps25epsarchive/{d:%Y/%m/%d}/"
               f"meps_det_ml_{d:%Y%m%d}T00Z.ncml")
        try:
            ds = xr.open_dataset(url, engine="netcdf4")
            v = ds["air_temperature_ml"].isel(time=0, hybrid=-1, y=slice(500, 502), x=slice(400, 402)).values
            print(f"OPeNDAP OK: {url} -> {v.ravel()[:2]}")
            return 0
        except Exception as exc:  # noqa: BLE001
            last = exc
    print(f"OPeNDAP FEIL: {last}")
    return 1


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
    return 0
