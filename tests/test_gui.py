import os

import pytest

tk = pytest.importorskip("tkinter")


@pytest.fixture
def app():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("ingen skjerm")
    root.withdraw()
    from calmeps.gui import App

    a = App(root)
    yield a
    root.destroy()


def test_center_zone_and_job(app):
    app.v_email.set("a@b.no")
    app.set_center(60.365, 5.348)
    assert app.zone() == 32
    job = app.make_job(False)
    assert job.zone == 32 and job.domain_km == 15.0
    app.v_zone.set("33")
    app._zone_changed()
    job = app.make_job(False)
    assert job.zone == 33 and job.center_x < 0  # Bergen ligger vest for UTM33-gitteret
    assert set(app.mapview.overlays) >= {"domene", "meps"} or app.mapview.map is None


def test_domain_dropdown(app):
    from calmeps.gui import DOMAIN_LABELS

    assert list(DOMAIN_LABELS.values()) == [10, 15, 40, 100]
    lab = [k for k, v in DOMAIN_LABELS.items() if v == 40][0]
    assert "±20 km" in lab
    app.v_domain.set(lab)
    assert app.domain_km() == 40


def test_utm_entry_updates_latlon(app):
    app.v_zone.set("32")
    app.v_x.set("297630")
    app.v_y.set("6697639")
    app._from_utm()
    assert abs(float(app.v_lat.get()) - 60.36) < 0.02


def test_settings_saved(app, isolated_home):
    app.v_email.set("a@b.no")
    app.set_center(63.43, 10.39)
    app.save_settings()
    from calmeps import settings

    d = settings.load()
    assert d["email"] == "a@b.no" and abs(d["lat"] - 63.43) < 1e-9
