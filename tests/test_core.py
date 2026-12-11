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
