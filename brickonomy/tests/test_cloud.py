"""The online portfolio: what leaves this computer, and who may ask — offline."""
import base64
import json

import pytest
from starlette.testclient import TestClient

from brickonomy import cloud
from brickonomy import db as dbq
from brickonomy.config import Config, get_config

from .test_export import seeded_db  # noqa: F401


class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body
        self.ok = status < 400

    def json(self):
        return self._body


@pytest.fixture()
def linked(seeded_db, tmp_path, monkeypatch):  # noqa: F811
    """A configured app with a recorded stand-in for Supabase."""
    monkeypatch.setattr(get_config(), "supabase_url", "https://x.supabase.co")
    monkeypatch.setattr(get_config(), "supabase_key", "sb_publishable_abc")
    monkeypatch.setattr(get_config(), "auto_scan_on_view_days", 0)
    monkeypatch.setattr(cloud, "SESSION_FILE", tmp_path / "cloud_session.json")
    conn = dbq.connect(db_path=str(seeded_db))
    dbq.add_holding(conn, "sw0879", qty=2, paid=25.0, currency="ILS",
                    date="2026-05-01", notes="top secret drawer")
    dbq.add_wanted(conn, "75192")
    calls = []

    def request(method, url, **kw):
        calls.append((method, url, kw))
        if "grant_type=password" in url and kw["json"]["password"] != "right":
            return Reply(400, {})
        if "/auth/" in url:
            return Reply(200, {"access_token": "acc", "refresh_token": f"r{len(calls)}"})
        return Reply(201)
    monkeypatch.setattr(cloud.requests, "request", request)
    yield conn, calls
    conn.close()


def test_guests_are_never_sent_costs_dates_notes_or_wishes(linked):
    full, shared = cloud.payloads(linked[0])
    fig = next(i for i in full["items"] if i["id"] == "sw0879")
    assert (fig["paid"], fig["date"], fig["notes"]) == (25.0, "2026-05-01", "top secret drawer")
    assert full["wanted"]
    assert set(shared) == {"currency", "as_of", "items"}
    for item in shared["items"]:
        assert set(item) == {"id", "type", "name", "theme", "year", "qty",
                             "condition", "value"}


def test_signing_in_keeps_a_token_and_not_the_password(linked):
    cloud.sign_in("a@b.c", "right")
    cloud.push(linked[0])
    saved = cloud.SESSION_FILE.read_text()
    assert "right" not in saved
    # Each refresh token works once, so the newest has to be the one kept.
    assert cloud.session()["refresh_token"] == "r2"
    assert linked[1][-1][2]["headers"]["Authorization"] == "Bearer acc"


def test_a_wrong_password_saves_nothing(linked):
    with pytest.raises(cloud.CloudError):
        cloud.sign_in("a@b.c", "wrong")
    assert cloud.session() is None


def test_another_site_cannot_drive_the_forms(linked):
    from brickonomy.web.app import app
    client = TestClient(app)
    form = {"email": "evil@x.y", "password": "right"}
    for headers in ({}, {"origin": "https://evil.example"}, {"origin": "null"}):
        assert client.post("/portfolio/online/connect", data=form, headers=headers,
                           follow_redirects=False).status_code == 403
    assert linked[1] == [] and cloud.session() is None
    r = client.post("/portfolio/online/connect", data=form,
                    headers={"origin": "http://testserver"}, follow_redirects=False)
    assert r.status_code == 303 and cloud.session()


def _jwt(role):
    body = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode()
    return f"h.{body.rstrip('=')}.s"


@pytest.mark.parametrize("key", ["sb_secret_abc", _jwt("service_role")])
def test_a_secret_key_is_refused(key):
    with pytest.raises(ValueError):
        Config(supabase_key=key).validate()


def test_public_keys_are_accepted():
    for key in ("", "sb_publishable_abc", _jwt("anon")):
        Config(supabase_key=key).validate()


def test_the_published_page_holds_no_collection(linked, tmp_path, monkeypatch):
    from brickonomy import lockbox
    from brickonomy.export import export
    monkeypatch.delenv(lockbox.ENV_VAR, raising=False)
    monkeypatch.delenv(lockbox.PUBLIC_ENV_VAR, raising=False)
    monkeypatch.setattr(get_config(), "portfolio_public", False)
    cloud.sign_in("owner@mail.example", "right")
    export(str(tmp_path / "site"), "ILS", quiet=True)
    page = (tmp_path / "site" / "portfolio.html").read_text(encoding="utf-8")
    assert "https://x.supabase.co" in page and "static/online.js" in page
    for private in ("Falcon", "Han Solo", "secret drawer", "owner@mail.example"):
        assert private not in page
