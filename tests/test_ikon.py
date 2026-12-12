import tkinter as tk
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_ikonfiler_finnes():
    from PIL import Image

    png = ROOT / "calmeps" / "assets" / "calmeps.png"
    assert Image.open(png).size == (256, 256)
    assert {(16, 16), (32, 32), (256, 256)} <= Image.open(ROOT / "packaging" / "ikon" / "CALMEPS.ico").info["sizes"]
    assert Image.open(ROOT / "packaging" / "ikon" / "CALMEPS.icns").size[0] >= 512


def test_vindusikon():
    from calmeps.gui import set_window_icon

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("ingen skjerm")
    root.withdraw()
    try:
        ok = set_window_icon(root)
        assert ok == (root.tk.call("tk", "windowingsystem") != "aqua")
    finally:
        root.destroy()
