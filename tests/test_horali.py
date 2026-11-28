import pytest
from flask import Flask

import horali

FRIEND = 111
STRANGER = 222


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(horali, "KEY", "k3y")
    monkeypatch.setattr(horali, "USERS", {FRIEND})
    monkeypatch.setattr(horali, "DEFAULT_STATUS", "Default line")
    calls = []

    def fake_fetch():
        calls.append(1)
        return {"username": "horali_u", "global_name": "Horali G", "avatar": "a_abc"}

    state_file = str(tmp_path / "horali_state.json")
    app = Flask(__name__)
    horali.register_web(app, state_file, "tok", horali.ProfileCache("tok", fake_fetch))
    return app.test_client(), state_file, calls


def test_get_needs_the_key_and_an_allowed_user(env):
    c, _, _ = env
    assert c.get(f"/horali/{FRIEND}").status_code == 404
    assert c.get(f"/horali/{FRIEND}", headers={"X-Horali-Key": "bad"}).status_code == 404
    assert c.get(f"/horali/{STRANGER}", headers={"X-Horali-Key": "k3y"}).status_code == 404
    res = c.get(f"/horali/{FRIEND}", headers={"X-Horali-Key": "k3y"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["on"] is False and data["rev"] == 0 and data["status"] == "Default line"
    assert data["profile"] == {
        "displayName": "Horali G", "username": "horali_u",
        "avatar": f"https://cdn.discordapp.com/avatars/{horali.HORALI_ID}/a_abc.gif?size=512",
    }


def test_no_key_means_no_web_link(env, monkeypatch):
    c, _, _ = env
    monkeypatch.setattr(horali, "KEY", "")
    assert c.get(f"/horali/{FRIEND}", headers={"X-Horali-Key": ""}).status_code == 404


def test_profile_is_cached(env):
    c, _, calls = env
    h = {"X-Horali-Key": "k3y"}
    c.get(f"/horali/{FRIEND}", headers=h)
    c.get(f"/horali/{FRIEND}", headers=h)
    assert len(calls) == 1


def test_profile_error_keeps_the_fallback():
    def boom():
        raise OSError("down")

    p = horali.ProfileCache("tok", boom).get()
    assert p["displayName"] == "Horali" and p["avatar"].startswith("https://cdn.discordapp.com/embed/avatars/")


def test_command_refuses_strangers(env):
    _, state_file, _ = env
    assert horali.run(state_file, STRANGER, "on", None, None) == "Sorry, i only serve rara"
    assert horali.load(state_file, STRANGER)["on"] is False


def test_command_power_status_and_reset(env):
    c, state_file, _ = env
    h = {"X-Horali-Key": "k3y"}
    assert "card **on**" in horali.run(state_file, FRIEND, "on", None, None)
    assert "card **on**" in horali.run(state_file, FRIEND, "on", "Hello there", None)
    data = c.get(f"/horali/{FRIEND}", headers=h).get_json()
    assert data["on"] is True and data["rev"] == 2 and data["status"] == "Hello there"
    assert "is **on**" in horali.run(state_file, FRIEND, None, None, None)
    horali.run(state_file, FRIEND, "off", None, True)
    data = c.get(f"/horali/{FRIEND}", headers=h).get_json()
    assert data["on"] is False and data["rev"] == 2 and data["status"] == "Default line"


def test_state_is_per_user(env, monkeypatch):
    _, state_file, _ = env
    monkeypatch.setattr(horali, "USERS", {FRIEND, STRANGER})
    horali.run(state_file, FRIEND, "on", None, None)
    assert horali.load(state_file, FRIEND)["on"] is True
    assert horali.load(state_file, STRANGER)["on"] is False


def test_avatar_url_rules():
    assert horali.avatar_url(5, "abc").endswith("/abc.png?size=512")
    assert horali.avatar_url(5, "a_x").endswith("/a_x.gif?size=512")
