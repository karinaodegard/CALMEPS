import numpy as np
import xarray as xr

from calmeps import core


def test_load_meta_keeps_only_needed_fields():
    ds = xr.Dataset(
        {"surface_geopotential": (("time", "y", "x"), np.full((5, 3, 4), 981.0)),
         "land_area_fraction": (("y", "x"), np.zeros((3, 4))),
         "air_temperature_ml": (("time", "y", "x"), np.ones((5, 3, 4)))},
        coords={"latitude": (("y", "x"), np.full((3, 4), 60.0)),
                "longitude": (("y", "x"), np.full((3, 4), 5.0)), "time": np.arange(5)})
    m = core._load_meta(ds)
    assert "air_temperature_ml" not in m
    assert m.latitude.shape == (3, 4) and m.surface_geopotential.shape == (3, 4)


def test_dodsrc(tmp_path, monkeypatch):
    monkeypatch.delenv("DODS_CONF", raising=False)
    core.setup_dods_conf(str(tmp_path), "a@b.no")
    txt = (tmp_path / ".dodsrc").read_text()
    assert "a@b.no" in txt and "HTTP.TIMEOUT" in txt


def test_pg_class_range():
    from datetime import datetime

    for ws in (0.5, 3, 8):
        for cl in (0, 5, 10):
            for h in (3, 12):
                assert 1 <= core.calculate_pg_class(ws, cl, datetime(2026, 6, 1, h)) <= 6


def test_no_personal_defaults():
    src = open(core.__file__, encoding="utf-8").read()
    assert "@nemko" not in src.lower() and "DEFAULTS" not in src


def test_network_settings_in_netcdf(tmp_path):
    import netCDF4
    import pytest

    if not hasattr(netCDF4, "rc_get"):
        pytest.skip("netCDF4 uten rc_get")
    core.setup_dods_conf(str(tmp_path), "a@b.no")
    assert "a@b.no" in (netCDF4.rc_get("HTTP.USERAGENT") or "")
    ca = netCDF4.rc_get("HTTP.SSL.CAINFO") or ""
    assert ca.endswith(".pem")


def test_solar_elevation_and_pg_winter_night():
    from datetime import datetime

    assert abs(core.solar_elevation(datetime(2026, 6, 21, 11), 63.43, 10.39) - 50.0) < 1.5
    assert core.solar_elevation(datetime(2026, 12, 1, 18), 63.43, 10.39) < -20
    assert 0 < core.solar_elevation(datetime(2026, 12, 1, 11), 63.43, 10.39) < 6
    # Desember kl. 18 UTC i Trondheim er natt: aldri klasse A/B
    assert core.calculate_pg_class(1.0, 1, datetime(2026, 12, 2, 18), 63.43, 10.39) >= 5
    # Lav vintersol: svak innstråling -> C, ikke A
    assert core.calculate_pg_class(1.0, 1, datetime(2026, 12, 2, 11), 63.43, 10.39) == 3
    # Sommer midt på dagen, klart og svak vind -> A
    assert core.calculate_pg_class(1.0, 1, datetime(2026, 6, 21, 11), 63.43, 10.39) == 1
    # Uten posisjon: som før
    assert core.calculate_pg_class(1.0, 1, datetime(2026, 12, 2, 18)) == 1


def _cloud_headers(tmp_path, abtz):
    import numpy as np
    import pandas as pd

    tm = pd.to_datetime([f"2026-12-01 {h:02d}:00" for h in range(3)])
    clouds = np.full((3, 2, 2), 0.5)
    mx, my = np.meshgrid([0.0, 5000.0], [0.0, 5000.0])
    params = {"NX": 2, "NY": 2, "XORIGKM": 0.0, "YORIGKM": 0.0, "DGRIDKM": 2.5, "IUTMZN": 33}
    if abtz is not None:
        params["ABTZ"] = abtz
    fn = tmp_path / f"c{abtz}.dat"
    core.write_clouddat_file_interp(str(fn), tm, clouds, clouds, mx, my, params)
    return [l.split()[1] for l in fn.read_text().splitlines() if "CLOUDFRA" in l]


def test_cloud_times_follow_abtz(tmp_path):
    # UTC+1 (og uten ABTZ): samme tider som tidligere versjoner -> 00, 01, 02 UTC = 334/24, 335/01, 335/02
    legacy = ["202633424", "202633501", "202633502"]
    assert _cloud_headers(tmp_path, None) == legacy
    assert _cloud_headers(tmp_path, 1.0) == legacy
    # UTC+0: én time tidligere
    assert _cloud_headers(tmp_path, 0.0) == ["202633423", "202633424", "202633501"]
    assert _cloud_headers(tmp_path, 2.0) == ["202633501", "202633502", "202633503"]


def test_version_in_3d_header():
    src = open(core.__file__, encoding="utf-8").read()
    assert "V1.4.5" not in src and core.VERSION == "2.0.0"
