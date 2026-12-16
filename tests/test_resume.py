import os
from datetime import datetime

import pandas as pd
import pytest

from calmeps import resume as R
from calmeps.runner import Job, Runner


def _job(tmp_path, **kw):
    d = dict(project="Gjen", out_dir=str(tmp_path / "ut"), center_x=297630.0, center_y=6697639.0, zone=32,
             domain_km=15.0, start="2026-11-29", end="2026-12-02", email="a@b.no", cores=2, lakes=False)
    d.update(kw)
    return Job(**d)


def _hentet(path):
    return open(path).read().split() if os.path.exists(path) else []


def test_dat_complete(tmp_path):
    from fakes import write_fake_dat

    days = [datetime(2026, 12, 1), datetime(2026, 12, 2)]
    f = tmp_path / "a_3D.DAT"
    write_fake_dat(f, days)
    assert R.dat_complete(str(f), days[-1])
    txt = open(f).read()
    open(f, "w").write(txt[: len(txt) // 2])  # avbrutt midt i skrivingen
    assert not R.dat_complete(str(f), days[-1])
    assert not R.dat_complete(str(tmp_path / "finnes_ikke"), days[-1])


def test_cache_key_changes_with_domain_and_grid():
    a = R.cache_key(32, 297630, 6697639, 15)
    assert a == R.cache_key(32, 297630.2, 6697639, 15.0)
    assert a != R.cache_key(32, 297630, 6697639, 10)
    assert a != R.cache_key(32, 297630, 6697639, 15, {"NX": 100})


def test_resume_skip_and_refetch_gaps(tmp_path, monkeypatch):
    from fakes import fake_worker_resume

    hentet = tmp_path / "hentet.txt"
    monkeypatch.setenv("CALMEPS_TEST_HENTET", str(hentet))
    # 1. kjøring: 1. desember mangler på serveren → gap-fill
    monkeypatch.setenv("CALMEPS_TEST_FEIL", "20261201")
    logs = []
    r = Runner(_job(tmp_path), log=logs.append, worker_fn=fake_worker_resume)
    ok, msg = r.run()
    assert ok and r.gap_days == ["20261201"], (msg, logs)
    assert any("OBS: 1 dag(er) er fylt med kopi" in m and "2026-12-01" in m for m in logs)
    assert sorted(_hentet(hentet)) == ["20261129", "20261130", "20261202"]

    # 2. kjøring: alt er ferdig – ingenting hentes, QA er komplett
    hentet.unlink()
    logs = []
    r = Runner(_job(tmp_path), log=logs.append, worker_fn=fake_worker_resume)
    ok, msg = r.run()
    assert ok and msg == "CALMEPS ferdig: 2 av 2 måned(er) OK."
    assert _hentet(hentet) == []
    assert any("2 måned(er) er allerede ferdige" in m for m in logs)
    assert len(pd.read_excel(r.qa_file)) == 3 * 24  # gap-dagen har ingen egne QA-rader i fakes

    # 3. kjøring: hent gap-dagene på nytt (serveren svarer nå) – bare 1. desember hentes
    monkeypatch.setenv("CALMEPS_TEST_FEIL", "")
    logs = []
    r = Runner(_job(tmp_path, refetch_gaps=True), log=logs.append, worker_fn=fake_worker_resume)
    ok, msg = r.run()
    assert ok and r.gap_days == []
    assert _hentet(hentet) == ["20261201"]
    assert any("cache 20261202" in m for m in logs)
    assert any("Henter på nytt 1 dag(er)" in m for m in logs)
    # måneden er nå uten hull: hurtiglageret for dagene er ryddet
    cdir = r._cdir
    assert not os.listdir(os.path.join(cdir, "dager"))


def test_interrupted_month_uses_cached_days(tmp_path, monkeypatch):
    """Et brudd midt i en måned: dagene som var hentet, brukes i neste kjøring."""
    from fakes import fake_worker_resume

    hentet = tmp_path / "hentet.txt"
    monkeypatch.setenv("CALMEPS_TEST_HENTET", str(hentet))
    monkeypatch.setenv("CALMEPS_TEST_FEIL", "")
    job = _job(tmp_path, start="2026-12-01", end="2026-12-03")
    cdir = R.cache_dir(job.out_dir, R.cache_key(job.zone, job.center_x, job.center_y, job.domain_km, job.grid))
    R.save_day(cdir, datetime(2026, 12, 1), {"found": True})  # som om kjøringen stoppet etter 1. desember
    r = Runner(job, log=lambda m: None, worker_fn=fake_worker_resume)
    ok, _ = r.run()
    assert ok and _hentet(hentet) == ["20261202", "20261203"]


def test_legacy_month_adopted(tmp_path):
    """Måneder laget før gjenopptak fantes: 3D.DAT + logg gir status og gap-dager."""
    from fakes import write_fake_dat
    from calmeps.geo import month_chunks

    out = tmp_path / "ut"
    out.mkdir()
    days = [datetime(2025, 10, d) for d in range(1, 32)]
    base = out / "MEPS_20251001-20251031_Gjen_11"
    write_fake_dat(str(base) + "_3D.DAT", days)
    (out / "MEPS_20251001-20251031_Gjen_11.log").write_text(
        "[1] Process started for chunk 11: 20251001 to 20251031\n[2]   [MISSING DATA] 20251015 - Marked\n"
        "[3] Process started for chunk 11: 20251001 to 20251031\n[4]   [MISSING DATA] 20251029 - Marked\n")
    chunks = month_chunks(datetime(2025, 10, 1), datetime(2025, 11, 2))
    cdir = str(tmp_path / "c")
    p = R.plan(str(out), "Gjen", chunks, cdir, refetch_gaps=False)
    assert [x[1] for x in p] == ["hopp", "kjør"]
    assert p[0][2] == ["20251029"]  # bare siste kjøring i loggen teller
    assert R.read_status(cdir, days)["gap_fill"] == ["20251029"]
    p = R.plan(str(out), "Gjen", chunks, cdir, refetch_gaps=True)
    assert p[0][1] == "gap"


def test_resume_off_refetches_all(tmp_path, monkeypatch):
    from fakes import fake_worker_resume

    hentet = tmp_path / "hentet.txt"
    monkeypatch.setenv("CALMEPS_TEST_HENTET", str(hentet))
    monkeypatch.setenv("CALMEPS_TEST_FEIL", "")
    Runner(_job(tmp_path), log=lambda m: None, worker_fn=fake_worker_resume).run()
    hentet.unlink()
    Runner(_job(tmp_path, resume=False), log=lambda m: None, worker_fn=fake_worker_resume).run()
    assert len(_hentet(hentet)) == 4


def test_check_dap_gives_up_at_deadline(monkeypatch):
    import time

    from calmeps import core

    monkeypatch.setattr(core, "probe_dap", lambda url: (502, None))
    slept = []
    core._NET["deadline"] = time.time() + 30  # mindre enn første ventetid (20 s) + neste (60 s)
    try:
        with pytest.raises(core.DayTimeout):
            core.check_dap("https://x/y.ncml", sleep=slept.append)
    finally:
        core._NET["deadline"] = None
    assert slept == [20]
