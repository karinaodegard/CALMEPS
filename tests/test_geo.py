import json
from datetime import datetime

import pytest

from calmeps import geo


def test_zone_rule_matches_macpuff():
    assert geo.utm_zone_norway(5.3) == 32
    assert geo.utm_zone_norway(10.7) == 33
    assert geo.utm_zone_norway(18.9) == 35


def test_utm_roundtrip_and_square():
    x, y = geo.latlon_to_utm(60.365, 5.348, 32)
    lat, lon = geo.utm_to_latlon(x, y, 32)
    assert abs(lat - 60.365) < 1e-7 and abs(lon - 5.348) < 1e-7
    ring = geo.square_latlon(x, y, 32, 10, n=1)
    assert len(ring) == 4
    xs, ys = zip(*(geo.latlon_to_utm(a, b, 32) for a, b in ring))
    assert abs(min(xs) - (x - 5000)) < 0.01 and abs(max(xs) - (x + 5000)) < 0.01
    assert abs(min(ys) - (y - 5000)) < 0.01 and abs(max(ys) - (y + 5000)) < 0.01


@pytest.mark.parametrize("km,cells", [(10, 8), (15, 10), (40, 20), (100, 44)])
def test_meps_cells(km, cells):
    assert geo.meps_cells(km) == cells


def test_domain_choices():
    assert geo.DOMAIN_CHOICES_KM == (10, 15, 40, 100)
    assert geo.domain_choice_for(6) == 10
    assert geo.domain_choice_for(15) == 15
    assert geo.domain_choice_for(15.2) == 40
    assert geo.domain_choice_for(300) == 100


def test_month_chunks():
    ch = geo.month_chunks(datetime(2026, 11, 29), datetime(2026, 12, 2))
    assert [len(c[0]) for c in ch] == [2, 2] and [c[1] for c in ch] == [1, 2]
    with pytest.raises(ValueError):
        geo.month_chunks(datetime(2026, 12, 2), datetime(2026, 12, 1))


def test_parse_date():
    assert geo.parse_date("2026-11-30") == geo.parse_date("20261130") == geo.parse_date("30.11.2026")
    with pytest.raises(ValueError):
        geo.parse_date("30/11/26")


def test_safe_name():
    assert geo.safe_name("Lea parken/ø") == "Lea_parken_ø"
    assert geo.safe_name("  ") == "CALMEPS"


CALMET_INP = """CALMET.INP      2.1             Hour Start and End Times with Seconds
     Starting date:    Year   (IBYR)  --    No default   ! IBYR = 2026 !
                       Month  (IBMO)  --    No default   ! IBMO = 11 !
                       Day    (IBDY)  --    No default   ! IBDY = 30 !
     Starting time:    Hour   (IBHR)  --    No default   ! IBHR = 0 !
     Ending date:      Year   (IEYR)  --    No default   ! IEYR = 2026 !
                       Month  (IEMO)  --    No default   ! IEMO = 12 !
                       Day    (IEDY)  --    No default   ! IEDY = 1 !
     Ending time:      Hour   (IEHR)  --    No default   ! IEHR = 0 !
     (PMAP)                     Default: UTM    ! PMAP = UTM !
     (IUTMZN)                   No Default      ! IUTMZN = 32 !
     (UTMHEM)                   Default: N      ! UTMHEM = N !
            No. X grid cells (NX)      No default     ! NX = 30 !
            No. Y grid cells (NY)      No default     ! NY = 40 !
     Grid spacing (DGRIDKM)            No default     ! DGRIDKM = 0.2 !
        X coordinate (XORIGKM)         No default     ! XORIGKM = 295.630 !
        Y coordinate (YORIGKM)         No default     ! YORIGKM = 6694.639 !
"""


def test_read_calmet_inp(tmp_path):
    p = tmp_path / "Leaparken.inp"
    p.write_text(CALMET_INP, encoding="latin-1")
    d = geo.read_inp(str(p))
    assert d["project_name"] == "Leaparken" and d["utm_zone"] == 32
    assert abs(d["center_x"] - 298630.0) < 1e-6 and abs(d["center_y"] - 6698639.0) < 1e-6
    assert abs(d["domain_km"] - 8.0) < 1e-9
    assert d["grid"] == {"NX": 30, "NY": 40, "XORIGKM": 295.63, "YORIGKM": 6694.639, "DGRIDKM": 0.2, "IUTMZN": 32,
                         "ABTZ": 1.0}
    assert d["start_date"] == "2026-11-30" and d["end_date"] == "2026-12-01"
    assert geo.domain_choice_for(d["domain_km"]) == 10


def test_read_calpuff_style_and_errors(tmp_path):
    txt = CALMET_INP.replace("! IEYR = 2026 !", "").replace("! IEMO = 12 !", "").replace("! IEDY = 1 !", "")
    txt += "  Length of run (hours)  ! IRLG = 48 !\n"
    p = tmp_path / "CALPUFF.INP"
    p.write_text(txt, encoding="latin-1")
    d = geo.read_inp(str(p))
    assert d["end_date"] == "2026-12-01"
    p.write_text(CALMET_INP.replace("PMAP = UTM", "PMAP = LCC"), encoding="latin-1")
    with pytest.raises(ValueError, match="LCC"):
        geo.read_inp(str(p))
    p.write_text("ingenting her", encoding="latin-1")
    with pytest.raises(ValueError, match="NX"):
        geo.read_inp(str(p))


def test_merge_cloud(tmp_path):
    (tmp_path / "A_01_CLOUD.DAT").write_text("a\n")
    (tmp_path / "A_02_CLOUD.DAT").write_text("b\n")
    out = geo.merge_cloud_files(str(tmp_path))
    assert open(out).read() == "a\nb\n"
    assert geo.merge_cloud_files(str(tmp_path)) == out and open(out).read() == "a\nb\n"


def test_parse_abtz():
    assert geo.parse_abtz("UTC+0100") == 1.0
    assert geo.parse_abtz("UTC-0530") == -5.5
    assert geo.parse_abtz("UTC+0000") == 0.0
    assert geo.parse_abtz("tull") == 1.0
