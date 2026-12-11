"""Sjekker at alle ELF-filer i en mappe kan lastes med 16 KB minnesider (Asahi Linux / Fedora på Apple Silicon).

Asahi-kjernen bruker 16 KB sider. Et bibliotek der LOAD-segmentene bare er justert til 4 KB
kan ikke lastes der («ELF load command address/offset not page-aligned»). Skriptet leser
programhodene direkte og feiler hvis et LOAD-segment har p_align < 16384.
"""
import struct
import sys
from pathlib import Path

PT_LOAD = 1
MIN_ALIGN = 16384


def load_aligns(path: Path):
    with open(path, "rb") as f:
        ident = f.read(16)
        if ident[:4] != b"\x7fELF":
            return None
        is64 = ident[4] == 2
        end = "<" if ident[5] == 1 else ">"
        if is64:
            hdr = f.read(48)
            e_phoff = struct.unpack(end + "Q", hdr[16:24])[0]
            e_phentsize, e_phnum = struct.unpack(end + "HH", hdr[38:42])
        else:
            hdr = f.read(36)
            e_phoff = struct.unpack(end + "I", hdr[12:16])[0]
            e_phentsize, e_phnum = struct.unpack(end + "HH", hdr[26:30])
        aligns = []
        for i in range(e_phnum):
            f.seek(e_phoff + i * e_phentsize)
            ph = f.read(e_phentsize)
            p_type = struct.unpack(end + "I", ph[:4])[0]
            if p_type != PT_LOAD:
                continue
            p_align = struct.unpack(end + "Q", ph[48:56])[0] if is64 else struct.unpack(end + "I", ph[28:32])[0]
            aligns.append(p_align)
        return aligns


def main(root: str) -> int:
    bad, n = [], 0
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        try:
            al = load_aligns(p)
        except (OSError, struct.error):
            continue
        if al is None:
            continue
        n += 1
        if al and min(al) < MIN_ALIGN:
            bad.append((p, min(al)))
    print(f"{n} ELF-filer sjekket.")
    for p, a in bad:
        print(f"  FOR LAV JUSTERING ({a} B): {p}")
    if bad:
        print(f"{len(bad)} filer kan ikke lastes med 16 KB sider.")
        return 1
    print("Alle LOAD-segmenter er justert til minst 16 KB.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "dist"))
