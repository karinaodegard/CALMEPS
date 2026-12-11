"""Lagrer brukerens valg mellom øktene (e-post, mappe, siste senter osv.)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP = "CALMEPS"


def config_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP


def default_out_dir() -> Path:
    return Path.home() / "Documents" / "CALMEPS"


def load() -> dict:
    p = config_dir() / "innstillinger.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    p = config_dir() / "innstillinger.json"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
