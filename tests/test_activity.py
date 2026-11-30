from types import SimpleNamespace

import pytest
from flask import Flask

import activity
import mystar

ROWS = [
    {"id": "mlbb", "rank": 1, "name": "Mobile Legends", "status": "showing", "enabled": True, "pinnedUntil": None},
    {"id": "mystar", "rank": 2, "name": "My Star", "status": "ownoff", "enabled": True, "pinnedUntil": None},
]
H = {"X-Activity-Key": "k3y"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "SECRET", "k3y")
    monkeypatch.setattr(mystar, "SECRET", "s3cret")
    files = SimpleNamespace(state=str(tmp_path / "activity.json"), mystar=str(tmp_path / "mystar.json"))
    app = Flask(__name__)
    activity.register_web(app, files.state, files.mystar)
    return app.test_client(), files


def choice(v):
    return SimpleNamespace(value=v)


def test_sync_needs_the_key(env):
    c, files = env
    assert c.post("/activity/sync", json={"rows": ROWS}).status_code == 404
    assert c.post("/activity/sync", json={"rows": ROWS}, headers={"X-Activity-Key": "no"}).status_code == 404
    assert activity.load(files.state)["list"] is None


def test_sync_refuses_a_bad_body(env):
    c, _ = env
    assert c.post("/activity/sync", json={"rows": "x"}, headers=H).status_code == 400
    assert c.post("/activity/sync", data="hi", headers=H).status_code == 400


def test_sync_stores_the_list_and_hands_out_changes_once(env):
    c, files = env
    res = c.post("/activity/sync", json={"rows": ROWS, "winner": "mlbb", "discordOpen": True}, headers=H)
    assert res.get_json() == {"changes": [], "mystar": {"on": False, "at": 0}}
    out = activity._run(files.state, files.mystar, "Mobile Legends", choice("off"), None, choice("up"))
    assert "Done" in out and "15 seconds" in out
    changes = c.post("/activity/sync", json={"rows": ROWS}, headers=H).get_json()["changes"]
    assert [(x["source"], x["action"], x["value"]) for x in changes] == [("mlbb", "power", "off"), ("mlbb", "move", "up")]
    assert c.post("/activity/sync", json={"rows": ROWS}, headers=H).get_json()["changes"] == []


def test_old_changes_are_dropped():
    state = activity.empty_state()
    activity.queue_change(state, "mlbb", "pin", "1h", now=1000)
    assert activity.take_changes(state, now=1000 + activity.CHANGE_TTL_MS + 1) == []


def test_bad_change_is_refused():
    with pytest.raises(ValueError):
        activity.queue_change(activity.empty_state(), "mlbb", "pin", "2h", now=0)


def test_offline_after_45_seconds():
    state = activity.empty_state()
    state["list"] = activity.clean_list({"rows": ROWS}, now=0)
    assert activity.is_online(state, now=44_000)
    assert not activity.is_online(state, now=45_000)


def test_offline_change_queues_nothing(env, monkeypatch):
    c, files = env
    c.post("/activity/sync", json={"rows": ROWS}, headers=H)
    monkeypatch.setattr(activity, "_now", lambda: 10**13)  # far later: the PC is off
    out = activity._run(files.state, files.mystar, "mlbb", choice("off"), None, None)
    assert "offline" in out and "Mobile Legends" in out
    assert activity.load(files.state)["queue"] == []


def test_list_with_no_options_says_offline_when_offline(env):
    _, files = env
    assert "has not sent its list" in activity._run(files.state, files.mystar, None, None, None, None)


def test_mystar_power_goes_straight_to_the_mystar_state(env, monkeypatch):
    c, files = env
    c.post("/activity/sync", json={"rows": ROWS}, headers=H)
    monkeypatch.setattr(activity, "_now", lambda: 10**13)  # offline still works for My Star
    out = activity._run(files.state, files.mystar, "My Star", choice("on"), None, None)
    assert "My Star **on**" in out
    assert mystar.load(files.mystar)["on"] is True
    assert activity.load(files.state)["queue"] == []


def test_unknown_source(env):
    c, files = env
    c.post("/activity/sync", json={"rows": ROWS}, headers=H)
    assert "don't know" in activity._run(files.state, files.mystar, "Spotify", choice("on"), None, None)


def test_clean_list_limits_fields():
    lst = activity.clean_list({"rows": [{"id": "x" * 100, "status": "weird", "pinnedUntil": True}, "junk"]}, now=5)
    assert lst["rows"] == [{"id": "x" * 64, "name": "x" * 64, "status": "offline", "enabled": True, "pinned_until": None}]


def test_window_open_queues_an_app_change(env):
    c, files = env
    c.post("/activity/sync", json={"rows": ROWS}, headers=H)
    out = activity._run(files.state, files.mystar, None, None, None, None, choice("open"))
    assert "opens on your PC" in out
    changes = c.post("/activity/sync", json={"rows": ROWS}, headers=H).get_json()["changes"]
    assert [(ch["source"], ch["action"], ch["value"]) for ch in changes] == [("_app", "window", "open")]


def test_window_close_when_offline_queues_nothing(env, monkeypatch):
    c, files = env
    c.post("/activity/sync", json={"rows": ROWS}, headers=H)
    monkeypatch.setattr(activity, "_now", lambda: 10**13)
    out = activity._run(files.state, files.mystar, None, None, None, None, choice("close"))
    assert "offline" in out
    assert activity.load(files.state)["queue"] == []


def test_window_with_a_row_change_does_both(env):
    c, files = env
    c.post("/activity/sync", json={"rows": ROWS}, headers=H)
    out = activity._run(files.state, files.mystar, "mlbb", choice("off"), None, None, choice("open"))
    assert "opens on your PC" in out and "power **off**" in out
    assert [ch["action"] for ch in activity.load(files.state)["queue"]] == ["window", "power"]
