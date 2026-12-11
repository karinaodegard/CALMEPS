"""Koordinater, UTM-sone, domene og datohjelpere."""

from __future__ import annotations

import glob
import os
import re
from datetime import date, datetime, timedelta

from pyproj import Transformer

# Sider på kvadratet (km). Halve siden går ut fra senteret: 5, 7,5, 20 og 50 km.
DOMAIN_CHOICES_KM = (10, 15, 40, 100)
ZONES = (32, 33, 34, 35)
MEPS_DX_KM = 2.5


def utm_zone_norway(lon: float) -> int:
    """Samme regel som MacPuff View og mCALMET: under 9° Ø → 32, under 15° Ø → 33, ellers 35.

    Sonen må være den samme som CALMET-prosjektet bruker. Bruk overstyring hvis prosjektet
    har en annen sone.
    """
    if lon < 9:
        return 32
    if lon < 15:
        return 33
    return 35


def _tf(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def latlon_to_utm(lat: float, lon: float, zone: int) -> tuple[float, float]:
    x, y = _tf("EPSG:4326", f"EPSG:326{int(zone)}").transform(lon, lat)
    return float(x), float(y)


def utm_to_latlon(x: float, y: float, zone: int) -> tuple[float, float]:
    lon, lat = _tf(f"EPSG:326{int(zone)}", "EPSG:4326").transform(x, y)
    return float(lat), float(lon)


def square_latlon(cx: float, cy: float, zone: int, side_km: float, n: int = 8) -> list[tuple[float, float]]:
    """Kvadratet (side_km) rundt (cx, cy) i UTM som (lat, lon)-ring, med punkter langs kantene."""
    h = side_km * 500.0
    pts = []
    corners = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
    for i in range(4):
        (x0, y0), (x1, y1) = corners[i], corners[(i + 1) % 4]
        for k in range(n):
            s = k / n
            pts.append((x0 + (x1 - x0) * s, y0 + (y1 - y0) * s))
    tf = _tf(f"EPSG:326{int(zone)}", "EPSG:4326")
    return [(float(lat), float(lon)) for lon, lat in (tf.transform(x, y) for x, y in pts)]


def meps_cells(side_km: float) -> int:
    """Antall MEPS-celler per side i uttrekket (samme formel som i core.worker_process)."""
    return int(side_km / MEPS_DX_KM) + 4


def parse_date(text: str) -> datetime:
    t = str(text).strip()
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    raise ValueError(f"Ugyldig dato «{text}». Bruk ÅÅÅÅ-MM-DD.")


def default_period(today: date | None = None) -> tuple[str, str]:
    today = today or date.today()
    end = today - timedelta(days=7)
    start = end - timedelta(days=1)
    return start.isoformat(), end.isoformat()


def month_chunks(start: datetime, end: datetime) -> list[tuple[list[datetime], int]]:
    """Dagene delt i måneder med løpenummer. Hver måned er én jobb (én prosess)."""
    if end < start:
        raise ValueError("Sluttdato er før startdato.")
    all_days = [start + timedelta(days=x) for x in range((end - start).days + 1)]
    chunks = []
    cur = [all_days[0]]
    idx = 1
    for i in range(1, len(all_days)):
        if all_days[i].month == all_days[i - 1].month:
            cur.append(all_days[i])
        else:
            chunks.append((cur, idx))
            idx += 1
            cur = [all_days[i]]
    chunks.append((cur, idx))
    return chunks


def merge_cloud_files(out_dir: str) -> str | None:
    """Slår sammen *_CLOUD.DAT til ALL_CLOUD.DAT (som i MacPuff View)."""
    all_cloud = os.path.join(out_dir, "ALL_CLOUD.DAT")
    files = sorted(glob.glob(os.path.join(out_dir, "*_CLOUD.DAT")))
    if all_cloud in files:
        files.remove(all_cloud)
    if not files:
        return None
    with open(all_cloud, "w", encoding="ascii", newline="\n") as out:
        for cf in files:
            with open(cf, "r", encoding="ascii") as inp:
                out.write(inp.read())
    return all_cloud


def safe_name(text: str) -> str:
    """Prosjektnavn som kan brukes i filnavn."""
    t = re.sub(r"[^\w\-]+", "_", str(text).strip(), flags=re.UNICODE).strip("_")
    return t or "CALMEPS"


def read_mpv(path: str) -> dict:
    """Leser senter, sone, domene og periode fra en MacPuff View/mCALMET-prosjektfil (.mpv)."""
    import json

    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    out: dict = {"project_name": d.get("project_name") or os.path.splitext(os.path.basename(path))[0]}
    zone = d.get("utm_zone")
    if zone not in (None, ""):
        out["utm_zone"] = int(float(zone))
    try:
        out["lat"], out["lon"] = float(d["lat"]), float(d["lon"])
    except (KeyError, TypeError, ValueError):
        pass
    try:
        cx, cy = float(d["center_x"]), float(d["center_y"])
        if cx > 0 and cy > 0:
            out["center_x"], out["center_y"] = cx, cy
    except (KeyError, TypeError, ValueError):
        pass
    try:
        dom = float(d.get("domain_km") or float(d["nx"]) * float(d["dgrid_km"]))
        out["domain_km"] = dom
    except (KeyError, TypeError, ValueError):
        pass
    for k in ("start_date", "end_date"):
        if d.get(k):
            try:
                out[k] = parse_date(str(d[k])).date().isoformat()
            except ValueError:
                pass
    if d.get("work_dir"):
        out["work_dir"] = d["work_dir"]
    return out


def domain_choice_for(km: float) -> int:
    """Minste valg i nedtrekkslisten som dekker et domene på km (største hvis ingen)."""
    for c in DOMAIN_CHOICES_KM:
        if c >= km - 1e-9:
            return c
    return DOMAIN_CHOICES_KM[-1]
