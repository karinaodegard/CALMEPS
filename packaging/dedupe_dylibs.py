"""Gir medfølgende dylib-er i hjul (wheels) unike navn per pakke før PyInstaller (bare macOS).

pyproj, netCDF4 og andre hjul kan ha hver sine kopier av f.eks. curl, sqlite og HDF5. Kopiene har
samme filnavn, men er bygget forskjellig (rasterio bytter f.eks. navn på PROJ-symbolene). PyInstaller
samler biblioteker etter filnavn, så en pakke kan ende opp med en annen pakkes kopi
("Symbol not found: _proj_context_create"). Her får hver pakke sine egne navn (f.eks. libproj… → ppjproj… for pyproj).
"""
import subprocess
import sys
import sysconfig
from pathlib import Path

# Tre-tegns merke per pakke. Navnet beholder lengden (de tre første tegnene byttes ut), slik at
# install_name_tool aldri trenger mer plass i Mach-O-hodet.
PKGS = {"pyproj": "ppj", "rasterio": "rio", "pyogrio": "pyo", "netCDF4": "nc4", "cftime": "cft",
        "shapely": "shp", "fiona": "fio", "scipy": "scp", "PIL": "pil"}


def otool_deps(f: Path) -> list[str]:
    out = subprocess.run(["otool", "-L", str(f)], capture_output=True, text=True).stdout.splitlines()[1:]
    return [line.strip().split(" (")[0] for line in out if line.strip()]


def otool_id(f: Path) -> str | None:
    out = subprocess.run(["otool", "-D", str(f)], capture_output=True, text=True).stdout.splitlines()
    return out[1].strip() if len(out) > 1 else None


def main() -> int:
    if sys.platform != "darwin":
        print("Ikke macOS – hopper over.")
        return 0
    sp = Path(sysconfig.get_paths()["purelib"])
    for pkg, tag in PKGS.items():
        root = sp / pkg
        libdirs = [d for d in (root / ".dylibs", sp / f"{pkg}.libs") if d.is_dir()]
        if not libdirs:
            continue
        rename = {}
        for d in libdirs:
            for f in d.glob("*.dylib"):
                if f.name.startswith(tag) or len(f.name) < 8:
                    continue
                new = tag + f.name[3:]
                f.rename(d / new)
                rename[f.name] = new
        if not rename:
            continue
        files = [f for f in root.rglob("*") if f.is_file() and f.suffix in (".so", ".dylib")]
        for d in libdirs:
            if d not in (root / ".dylibs",):
                files += [f for f in d.glob("*.dylib")]
        for f in files:
            changed = False
            for dep in otool_deps(f):
                base = dep.rsplit("/", 1)[-1]
                if base in rename:
                    subprocess.run(["install_name_tool", "-change", dep, dep[: -len(base)] + rename[base], str(f)],
                                   check=True, capture_output=True)
                    changed = True
            if f.name in rename.values():
                ident = otool_id(f)
                if ident:
                    old_base = ident.rsplit("/", 1)[-1]
                    if old_base in rename:
                        subprocess.run(["install_name_tool", "-id", ident[: -len(old_base)] + rename[old_base], str(f)],
                                       check=True, capture_output=True)
                        changed = True
            if changed:
                subprocess.run(["codesign", "--force", "-s", "-", str(f)], capture_output=True)
        print(f"{pkg}: {len(rename)} biblioteker fikk unike navn")
    return 0


if __name__ == "__main__":
    sys.exit(main())
