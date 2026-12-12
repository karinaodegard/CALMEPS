# -*- mode: python ; coding: utf-8 -*-
# Bygges fra repo-roten:  pyinstaller --noconfirm packaging/CALMEPS.spec
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent  # noqa: F821
version = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "calmeps" / "__init__.py").read_text()).group(1)

datas, binaries, hiddenimports = [], [], []
for pkg in ("pyproj", "netCDF4", "cftime", "tkintermapview", "certifi", "pydap"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
datas += collect_data_files("xarray")
for pkg in ("xarray", "pandas", "numpy", "netCDF4", "scipy", "openpyxl", "pydap", "requests"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass
hiddenimports += collect_submodules("calmeps")
datas += [(str(ROOT / "calmeps" / "assets"), "calmeps/assets")]
ICON_DIR = ROOT / "packaging" / "ikon"
hiddenimports += ["openpyxl", "scipy.interpolate", "scipy.spatial", "PIL._tkinter_finder",
                  "xarray.backends.netCDF4_", "xarray.backends.pydap_", "matplotlib.backends.backend_agg"]

a = Analysis(
    [str(ROOT / "run_calmeps.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["PySide6", "PyQt6", "PyQt5", "IPython", "pytest", "notebook", "jupyter", "dask", "distributed",
              "geopandas", "rasterio", "shapely", "sklearn", "numba", "torch"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="CALMEPS", debug=False, strip=False, upx=False,
          console=False, icon=str(ICON_DIR / "CALMEPS.ico"))
exes = [exe]
if sys.platform.startswith("win"):
    # Egen konsollversjon for kommandolinje og selvtester (GUI-exe har ingen stdout på Windows)
    exes.append(EXE(pyz, a.scripts, [], exclude_binaries=True, name="CALMEPS-cli", debug=False, strip=False,
                    upx=False, console=True, icon=str(ICON_DIR / "CALMEPS.ico")))
coll = COLLECT(*exes, a.binaries, a.datas, strip=False, upx=False, name="CALMEPS")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="CALMEPS.app",
        icon=str(ICON_DIR / "CALMEPS.icns"),
        bundle_identifier="no.karinaodegard.calmeps",
        version=version,
        info_plist={
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
