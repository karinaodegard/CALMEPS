import os

import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    yield home


def pytest_collection_modifyitems(config, items):
    if os.environ.get("CALMEPS_NETWORK_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="sett CALMEPS_NETWORK_TESTS=1 for nettverkstester")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)
