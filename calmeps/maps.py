"""Bakgrunnskart og stedssøk (samme kilder som i HentBygninger og mCALMET)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from . import __version__

TILE_SERVERS = {
    "Kartverket topo": ("https://cache.kartverket.no/v1/wmts/1.0.0/topo/default/webmercator/{z}/{y}/{x}.png",
                        18, "© Kartverket"),
    "Kartverket gråtone": ("https://cache.kartverket.no/v1/wmts/1.0.0/topograatone/default/webmercator/{z}/{y}/{x}.png",
                           18, "© Kartverket"),
    "OpenStreetMap": ("https://tile.openstreetmap.org/{z}/{x}/{y}.png", 19, "© OpenStreetMap-bidragsytere"),
}


def parse_number(text: str) -> float:
    t = str(text).strip().replace(" ", "").replace(" ", "")
    if t.count(",") == 1 and "." not in t:
        t = t.replace(",", ".")
    return float(t)


def open_path(path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:  # noqa: BLE001
        pass


def geocode(text: str) -> list[tuple[str, float, float]]:
    """Søk etter adresse/stedsnavn hos Kartverket. Returnerer [(tekst, lat, lon)]."""
    import requests

    hits: list[tuple[str, float, float]] = []
    headers = {"User-Agent": f"CALMEPS/{__version__}"}
    try:
        r = requests.get("https://ws.geonorge.no/adresser/v1/sok",
                         params={"sok": text, "treffPerSide": 8, "fuzzy": "true"}, headers=headers, timeout=15)
        if r.ok:
            for a in r.json().get("adresser", []):
                rp = a.get("representasjonspunkt") or {}
                if "lat" in rp and "lon" in rp:
                    label = f"{a.get('adressetekst', '')}, {a.get('postnummer', '')} {a.get('poststed', '')}".strip(", ")
                    hits.append((label, float(rp["lat"]), float(rp["lon"])))
    except Exception:  # noqa: BLE001
        pass
    try:
        r = requests.get("https://api.kartverket.no/stedsnavn/v1/sted",
                         params={"sok": text, "treffPerSide": 8, "utkoordsys": 4258, "fuzzy": "true"},
                         headers=headers, timeout=15)
        if r.ok:
            for n in r.json().get("navn", []):
                try:
                    rp = n.get("representasjonspunkt") or {}
                    lat = rp.get("nord", rp.get("lat"))
                    lon = rp.get("øst", rp.get("ost", rp.get("lon")))
                    if lat is None or lon is None:
                        continue
                    names = n.get("stedsnavn") or [{}]
                    navn = names[0].get("skrivemåte") or text
                    kom = ", ".join(k.get("kommunenavn", "") for k in n.get("kommuner") or [] if k.get("kommunenavn"))
                    typ = n.get("navneobjekttype", "")
                    hits.append((f"{navn} ({typ}{', ' + kom if kom else ''})", float(lat), float(lon)))
                except (AttributeError, IndexError, TypeError, ValueError):
                    continue
    except Exception:  # noqa: BLE001
        pass
    return hits


def resource_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) if base else Path(__file__).resolve().parent
