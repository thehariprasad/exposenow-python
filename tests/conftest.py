import pytest


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Each test gets an empty home, so no real ssh keys are found or created."""
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    return h
