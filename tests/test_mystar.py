import json

import pytest
from flask import Flask

import mystar


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(mystar, "SECRET", "s3cret")
    state_file = str(tmp_path / "mystar_state.json")
    app = Flask(__name__)
    mystar.register_web(app, state_file)
    return app.test_client(), state_file


def test_get_needs_the_key(client):
    c, _ = client
    assert c.get("/mystar").status_code == 404
    assert c.get("/mystar", headers={"X-Mystar-Key": "wrong"}).status_code == 404
    res = c.get("/mystar", headers={"X-Mystar-Key": "s3cret"})
    assert res.status_code == 200
    assert res.get_json() == {"on": False, "rev": 0, "status": "", "at": 0}


def test_set_call_turns_the_card_on_and_off(client):
    c, state_file = client
    h = {"X-Mystar-Key": "s3cret"}
    on = c.post("/mystar", json={"on": True}, headers=h).get_json()
    assert on["on"] is True and on["rev"] == 1 and on["at"] > 0
    off = c.post("/mystar", json={"on": False}, headers=h).get_json()
    assert off["on"] is False and off["rev"] == 1 and off["at"] >= on["at"]
    with open(state_file, encoding="utf-8") as f:
        assert json.load(f)["on"] is False


def test_set_call_refuses_a_bad_key_or_body(client):
    c, state_file = client
    assert c.post("/mystar", json={"on": True}, headers={"X-Mystar-Key": "x"}).status_code == 404
    assert c.post("/mystar", json={"on": "yes"}, headers={"X-Mystar-Key": "s3cret"}).status_code == 400
    assert c.post("/mystar", data="on", headers={"X-Mystar-Key": "s3cret"}).status_code == 400
    assert mystar.load(state_file)["on"] is False


def test_no_secret_means_no_web_link(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(mystar, "SECRET", "")
    assert c.post("/mystar", json={"on": True}, headers={"X-Mystar-Key": ""}).status_code == 404
