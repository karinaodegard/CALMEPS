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


def test_read_mpv(tmp_path):
    p = tmp_path / "Leaparken.mpv"
    p.write_text(json.dumps({"project_name": "Leaparken", "utm_zone": "32", "center_x": "297630.0",
                             "center_y": "6697639.0", "lat": "60.365", "lon": "5.348", "domain_km": "6.0",
                             "start_date": "20261130", "end_date": "2026-12-01"}), encoding="utf-8")
    d = geo.read_mpv(str(p))
    assert d["utm_zone"] == 32 and d["center_x"] == 297630.0 and d["domain_km"] == 6.0
    assert d["start_date"] == "2026-11-30" and d["end_date"] == "2026-12-01"


def test_merge_cloud(tmp_path):
    (tmp_path / "A_01_CLOUD.DAT").write_text("a\n")
    (tmp_path / "A_02_CLOUD.DAT").write_text("b\n")
    out = geo.merge_cloud_files(str(tmp_path))
    assert open(out).read() == "a\nb\n"
    assert geo.merge_cloud_files(str(tmp_path)) == out and open(out).read() == "a\nb\n"
