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


def _inp_values(text: str) -> dict:
    """Alle «! NØKKEL = verdi !» i en CALMET/CALPUFF-kontrollfil (første forekomst gjelder)."""
    vals: dict = {}
    for m in re.finditer(r"!\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*([^!]*?)\s*!", text):
        vals.setdefault(m.group(1).upper(), m.group(2).strip())
    return vals


def parse_abtz(text) -> float:
    """«UTC+0100» → 1.0, «UTC-0530» → -5.5. Ukjent format gir 1.0 (norsk normaltid)."""
    m = re.search(r"([+-])\s*(\d{1,2}):?(\d{2})?", str(text))
    if not m:
        return 1.0
    h = int(m.group(2)) + int(m.group(3) or 0) / 60.0
    return -h if m.group(1) == "-" else h


def read_inp(path: str) -> dict:
    """Leser gitter, sone og periode fra CALMET.inp eller CALPUFF.inp.

    Returnerer project_name, utm_zone, center_x/center_y (m), domain_km (lengste side),
    grid (NX, NY, XORIGKM, YORIGKM, DGRIDKM, IUTMZN) og start_date/end_date hvis de finnes.
    """
    with open(path, "r", encoding="latin-1") as f:
        text = f.read()
    v = _inp_values(text)

    def num(key):
        try:
            return float(str(v[key]).replace(",", ".").split()[0])
        except (KeyError, ValueError, IndexError):
            return None

    pmap = str(v.get("PMAP", "UTM")).strip("'\" ").upper()
    if pmap and pmap != "UTM":
        raise ValueError(f"Kartprojeksjonen i filen er {pmap}. CALMEPS støtter bare UTM.")
    nx, ny, dg = num("NX"), num("NY"), num("DGRIDKM")
    x0, y0, zone = num("XORIGKM"), num("YORIGKM"), num("IUTMZN")
    if None in (nx, ny, dg, x0, y0, zone):
        raise ValueError("Fant ikke NX, NY, DGRIDKM, XORIGKM, YORIGKM og IUTMZN i filen.")
    hem = str(v.get("UTMHEM", "N")).strip("'\" ").upper()
    if hem.startswith("S"):
        raise ValueError("Filen bruker sørlig halvkule (UTMHEM = S).")
    out: dict = {
        "project_name": os.path.splitext(os.path.basename(path))[0],
        "utm_zone": int(zone),
        "center_x": (x0 + nx * dg / 2) * 1000.0,
        "center_y": (y0 + ny * dg / 2) * 1000.0,
        "domain_km": max(nx, ny) * dg,
        "grid": {"NX": int(nx), "NY": int(ny), "XORIGKM": x0, "YORIGKM": y0, "DGRIDKM": dg,
                 "IUTMZN": int(zone), "ABTZ": parse_abtz(v.get("ABTZ", "UTC+0100"))},
    }
    try:
        b = datetime(int(num("IBYR")), int(num("IBMO")), int(num("IBDY")))
        out["start_date"] = b.date().isoformat()
        if num("IEYR") is not None:
            # Sluttdagen tas med (litt for mye MEPS-data skader ikke)
            e = datetime(int(num("IEYR")), int(num("IEMO")), int(num("IEDY")))
        elif num("IRLG") is not None:
            e = b + timedelta(hours=int(num("IBHR") or 0) + int(num("IRLG")) - 1)
        else:
            e = b
        out["end_date"] = e.date().isoformat()
    except (TypeError, ValueError):
        pass
    return out


def domain_choice_for(km: float) -> int:
    """Minste valg i nedtrekkslisten som dekker et domene på km (største hvis ingen)."""
    for c in DOMAIN_CHOICES_KM:
        if c >= km - 1e-9:
            return c
    return DOMAIN_CHOICES_KM[-1]
