import os

import pandas as pd

from calmeps.runner import Job, Runner


def _job(tmp_path, **kw):
    d = dict(project="Test prosjekt", out_dir=str(tmp_path / "ut"), center_x=297630.0, center_y=6697639.0,
             zone=32, domain_km=15.0, start="2026-11-29", end="2026-12-02", email="a@b.no", cores=2)
    d.update(kw)
    return Job(**d)


def test_validate(tmp_path):
    import pytest

    for kw, msg in [({"email": "nei"}, "e-post"), ({"zone": 31}, "sonen"), ({"center_y": 100.0}, "utenfor"),
                    ({"end": "2026-11-01"}, "før")]:
        with pytest.raises(ValueError, match=msg):
            _job(tmp_path, **kw).validate()


def test_runner_with_fake_worker(tmp_path):
    from fakes import fake_worker

    logs, prog = [], []
    grid = {"NX": 30, "NY": 30, "XORIGKM": 295.63, "YORIGKM": 6694.639, "DGRIDKM": 0.2, "IUTMZN": 32}
    r = Runner(_job(tmp_path, grid=grid), log=logs.append, progress=prog.append, worker_fn=fake_worker)
    ok, msg = r.run()
    assert ok, (msg, logs)
    assert msg == "CALMEPS ferdig: 2 av 2 måned(er) OK."
    out = tmp_path / "ut"
    names = sorted(os.listdir(out))
    assert "MEPS_20261129-20261130_Test_prosjekt_01_3D.DAT" in names
    assert "MEPS_20261201-20261202_Test_prosjekt_02_3D.DAT" in names
    assert open(out / "ALL_CLOUD.DAT").read() == "CLOUD 1 30\nCLOUD 2 30\n"
    qa = pd.read_excel(r.qa_file, sheet_name="QA_Timeseries")
    assert len(qa) == 4 * 24 and qa["Timestamp"].is_monotonic_increasing
    meta = pd.read_excel(r.qa_file, sheet_name="Metadata")
    assert list(meta["Property"]) == ["Latitude", "Longitude", "UTM_X", "UTM_Y"]
    assert prog[-1] == 1.0 and any("sone 32, domene 15.0" in m for m in logs)


def test_forecast_with_fake(tmp_path):
    from fakes import fake_forecast

    r = Runner(_job(tmp_path, forecast=True, start="", end=""), log=lambda m: None, forecast_fn=fake_forecast)
    ok, msg = r.run()
    assert ok and "fullført" in msg


def test_runner_without_grid_makes_no_cloud(tmp_path):
    from fakes import fake_worker

    r = Runner(_job(tmp_path, end="2026-11-30"), log=lambda m: None, worker_fn=fake_worker)
    ok, _ = r.run()
    assert ok and not (tmp_path / "ut" / "ALL_CLOUD.DAT").exists()


def test_future_end_date_rejected(tmp_path):
    import datetime as dt

    import pytest

    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    with pytest.raises(ValueError, match="framtiden"):
        _job(tmp_path, start="2026-11-01", end=tomorrow).validate()
    _job(tmp_path, start="2026-11-01", end=dt.date.today().isoformat()).validate()
