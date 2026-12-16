"""Gjenopptak av lange uttrekk.

Hver måned (chunk) får en statusfil når 3D.DAT er skrevet ferdig. Dager som er hentet, lagres
i et hurtiglager til måneden er ferdig, slik at et brudd midt i en måned ikke koster mer enn
den dagen som var i arbeid. Alt ligger i <utmappe>/_calmeps_gjenoppta/<nøkkel>/, der nøkkelen
er laget av senter, sone, domene og CALMET-gitteret – endres noe av dette, starter vi på nytt.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import pickle
import re
from datetime import datetime

CACHE_DIRNAME = "_calmeps_gjenoppta"


# ---------------------------------------------------------------- nøkkel og stier
def cache_key(zone, cx, cy, domain_km, grid=None) -> str:
    g = {k: grid[k] for k in sorted(grid)} if grid else None
    raw = json.dumps([int(zone), round(float(cx)), round(float(cy)), float(domain_km), g], sort_keys=True,
                     default=str)
    h = hashlib.sha1(raw.encode()).hexdigest()[:8]
    return f"Z{int(zone)}_X{round(float(cx))}_Y{round(float(cy))}_D{float(domain_km):g}_{h}"


def cache_dir(out_dir: str, key: str) -> str:
    return os.path.join(out_dir, CACHE_DIRNAME, key)


def _span(days) -> str:
    return f"{days[0]:%Y%m%d}-{days[-1]:%Y%m%d}"


def status_path(cdir: str, days) -> str:
    return os.path.join(cdir, f"maaned_{_span(days)}.json")


def qa_path(cdir: str, days) -> str:
    return os.path.join(cdir, f"qa_{_span(days)}.pkl")


def day_path(cdir: str, day) -> str:
    return os.path.join(cdir, "dager", f"{day:%Y%m%d}.pkl")


def grid_path(cdir: str) -> str:
    return os.path.join(cdir, "gitter.pkl")


# ---------------------------------------------------------------- lagring
def _dump(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        pickle.dump(obj, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, path)  # atomisk: et brudd midt i skrivingen etterlater ingen halv fil


def _load(path: str):
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except Exception:  # noqa: BLE001 – ødelagt eller manglende fil: hent på nytt
        return None


def save_day(cdir, day, packet):
    if cdir:
        _dump(day_path(cdir, day), packet)


def load_day(cdir, day):
    return _load(day_path(cdir, day)) if cdir else None


def save_grid(cdir, state: dict):
    if cdir:
        _dump(grid_path(cdir), state)


def load_grid(cdir):
    return _load(grid_path(cdir)) if cdir else None


def save_qa(cdir, days, rows, meta):
    if cdir:
        _dump(qa_path(cdir, days), (rows, meta))


def load_qa(cdir, days):
    return _load(qa_path(cdir, days)) if cdir else None


def write_status(cdir, days, dat_file: str, gap_days: list[str]):
    if not cdir:
        return
    os.makedirs(cdir, exist_ok=True)
    st = {"fil": os.path.basename(dat_file), "gap_fill": sorted(gap_days), "ferdig": datetime.now().isoformat(
        timespec="seconds"), "dager": len(days)}
    tmp = status_path(cdir, days) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, status_path(cdir, days))


def read_status(cdir, days):
    try:
        with open(status_path(cdir, days), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


def drop_days(cdir, days, keep=()):
    """Sletter dagene i hurtiglageret for måneden (unntatt «keep»)."""
    for d in days:
        if f"{d:%Y%m%d}" in keep:
            continue
        try:
            os.remove(day_path(cdir, d))
        except OSError:
            pass


# ---------------------------------------------------------------- 3D.DAT-sjekk
def dat_complete(path: str, last_day) -> bool:
    """Er 3D.DAT skrevet helt ferdig? Siste time i måneden må stå i siste overflatelinje."""
    try:
        nz = None
        with open(path, "r", encoding="ascii", errors="replace") as f:
            for i, line in enumerate(f):
                if line.startswith("LCC"):
                    nz = int(line.split()[-1])
                    break
                if i > 50:
                    break
        if not nz:
            return False
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - 200 * (nz + 3)))
            tail = f.read().decode("ascii", errors="replace").splitlines()
        if len(tail) < nz + 1:
            return False
        sfc = tail[-(nz + 1)]
        return sfc.startswith(f"{last_day:%Y%m%d}23")
    except Exception:  # noqa: BLE001
        return False


def find_dat(out_dir: str, p_name: str, days) -> str | None:
    """3D.DAT for måneden, uansett løpenummer (løpenummeret avhenger av startdatoen)."""
    pat = os.path.join(out_dir, f"MEPS_{_span(days)}_{glob.escape(p_name)}_[0-9][0-9]_3D.DAT")
    files = sorted(glob.glob(pat))
    return files[-1] if files else None


def legacy_gaps(dat_file: str) -> list[str]:
    """Gap-fill-dager fra loggen til en måned laget før gjenopptak fantes (siste kjøring teller)."""
    log = dat_file[: -len("_3D.DAT")] + ".log"
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    start = max((i for i, ln in enumerate(lines) if "Process started for chunk" in ln), default=0)
    return sorted({m.group(1) for ln in lines[start:] for m in [re.search(r"\[MISSING DATA\] (\d{8})", ln)] if m})


# ---------------------------------------------------------------- plan
def plan(out_dir: str, p_name: str, chunks, cdir: str, refetch_gaps: bool):
    """Hva skal gjøres med hver måned? Gir liste med (chunk, handling, gap_dager, 3D.DAT-fil).

    handling: «hopp» (ferdig), «gap» (ferdig, men gap-fill-dagene hentes på nytt) eller «kjør».
    """
    out = []
    for ch in chunks:
        days = ch[0]
        st = read_status(cdir, days)
        dat = os.path.join(out_dir, st["fil"]) if st else find_dat(out_dir, p_name, days)
        if dat and os.path.exists(dat) and dat_complete(dat, days[-1]):
            gaps = list(st["gap_fill"]) if st else legacy_gaps(dat)
            if not st:  # tidligere kjøring uten statusfil: ta den inn
                write_status(cdir, days, dat, gaps)
            out.append((ch, "gap" if (gaps and refetch_gaps) else "hopp", gaps, dat))
        else:
            out.append((ch, "kjør", [], dat))
    return out
