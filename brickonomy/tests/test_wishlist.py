"""The wishlist shared with the phone, against a stand-in for GitHub."""
import base64
import json
import sqlite3

import pytest
from starlette.testclient import TestClient

from brickonomy import db as dbq
from brickonomy import lockbox, share, wishlist

from .test_export import seeded_db  # noqa: F401
from .test_share import HERE, PASSWORD, link_key, online, site  # noqa: F401

TOKEN = "github_pat_test"
REPO = "rshiri/bricko-list"      # as spelled in the site address; GitHub ignores case


class Answer:
    def __init__(self, code, body=None):
        self.status_code, self.body, self.ok = code, body, code < 300

    def json(self):
        return self.body


class Hub:
    """One private repository with one file."""
    def __init__(self):
        self.file, self.n, self.private, self.before_put = None, 0, True, None
        self.tokens = {TOKEN}

    def request(self, method, url, headers, json=None, timeout=None):
        if headers["Authorization"] != f"Bearer {TOKEN}":
            return Answer(401)
        if url == f"{wishlist.API}/repos/{REPO}":
            return Answer(200, {"private": self.private})
        assert url == f"{wishlist.API}/repos/{REPO}/contents/list.json"
        if method == "GET":
            return Answer(200, {"content": self.file, "sha": str(self.n)}) if self.file else Answer(404)
        if self.before_put:
            act, self.before_put = self.before_put, None
            act()
        if json.get("sha") != (str(self.n) if self.file else None):
            return Answer(409)
        self.file, self.n = json["content"], self.n + 1
        return Answer(200, {})

    def _key(self):
        return base64.b64decode(share.state()["list_key"])

    def items(self):
        return lockbox.unseal(json.loads(base64.b64decode(self.file)), self._key())["items"]

    def phone(self, edit):
        items = self.items()
        edit(items)
        self.file = lockbox.b64(json.dumps(lockbox.seal({"items": items}, self._key())).encode())
        self.n += 1


@pytest.fixture()
def hub(site, monkeypatch):  # noqa: F811
    h = Hub()
    monkeypatch.setattr(wishlist.requests, "request", h.request)
    share.set_password(PASSWORD)
    wishlist.connect(TOKEN)
    return h


def wanted(conn):
    return {r["item_id"]: r["wanted"] for r in conn.execute(
        "SELECT item_id, wanted FROM portfolio WHERE wanted > 0")}


def test_the_first_sync_sends_what_is_here(site, hub):  # noqa: F811
    assert wishlist.sync(site[0]) is False
    assert {i: e["qty"] for i, e in hub.items().items()} == {"75192": 1}
    assert b"75192" not in base64.b64decode(hub.file)


def test_changes_travel_both_ways(site, hub):  # noqa: F811
    conn = site[0]
    wishlist.sync(conn)

    def edit(items):
        del items["75192"]
        items["76999"] = {"name": "Not out yet", "type": "S", "qty": 2, "note": "in March"}
    hub.phone(edit)
    assert wishlist.sync(conn) is True
    assert wanted(conn) == {"76999": 2}
    assert dbq.get_item(conn, "76999")["name"] == "Not out yet"

    dbq.update_holding(conn, "76999", wanted=0)
    dbq.add_wanted(conn, "75192")
    wishlist.sync(conn)
    assert set(hub.items()) == {"75192"}
    before = hub.n
    assert wishlist.sync(conn) is False and hub.n == before


def test_a_change_on_both_sides_keeps_the_item(site, hub):  # noqa: F811
    conn = site[0]
    wishlist.sync(conn)
    hub.phone(lambda items: items.pop("75192"))
    dbq.update_holding(conn, "75192", wanted=3)
    wishlist.sync(conn)
    assert wanted(conn) == {"75192": 3} and hub.items()["75192"]["qty"] == 3


def test_a_save_from_the_phone_in_the_middle_is_not_lost(site, hub):  # noqa: F811
    conn = site[0]
    wishlist.sync(conn)
    dbq.update_holding(conn, "75192", wanted=2)
    hub.before_put = lambda: hub.phone(lambda i: i.update({"10283": {"name": "Shuttle", "qty": 1}}))
    wishlist.sync(conn)
    assert wanted(conn) == {"75192": 2, "10283": 1}
    assert set(hub.items()) == {"75192", "10283"}


def test_wanting_a_second_copy_leaves_the_owned_one_alone(site, hub):  # noqa: F811
    conn = site[0]
    wishlist.sync(conn)
    hub.phone(lambda items: items.update({"sw0879": {"name": "x", "qty": 1}}))
    wishlist.sync(conn)
    row = dbq.get_holding(conn, "sw0879")
    assert (row["owned"], row["wanted"], row["purchase_price"], row["notes"]) == \
        (2, 1, 25.0, "top secret drawer")


def test_odd_entries_do_no_harm(site, hub):  # noqa: F811
    conn = site[0]
    hub.phone(lambda items: items.update({
        "../x": {"qty": 1}, "11111": {"name": "  a\n b ", "qty": "many", "year": "soon"},
        "22222": {"qty": 10**9}}))
    wishlist.sync(conn)
    assert wanted(conn) == {"75192": 1, "11111": 1, "22222": 99}
    assert dbq.get_item(conn, "11111")["name"] == "a b"


def test_only_the_password_gives_the_key_for_the_list(site, hub):  # noqa: F811
    conn, git_hub, _ = site
    share.start_guest()
    share.publish(conn)
    data = online(git_hub)
    full = lockbox.unseal(data["owner"], base64.b64decode(share.state()["key"]))
    assert full["list"] == {"repo": REPO, "token": TOKEN, "key": share.state()["list_key"]}
    guest = json.dumps(lockbox.unseal(data["guest"], link_key()))
    assert TOKEN not in guest and share.state()["list_key"] not in guest and "list" not in json.loads(guest)
    wishlist.disconnect()
    assert wishlist.access() is None and wishlist.sync(conn) is False


@pytest.mark.parametrize("token,private,says", [
    ("ghp_everything", True, "fine-grained"), ("github_pat_old", True, "no longer works"),
    (TOKEN, False, "public")])
def test_an_unsuitable_key_is_refused(site, monkeypatch, token, private, says):  # noqa: F811
    h = Hub()
    h.private = private
    monkeypatch.setattr(wishlist.requests, "request", h.request)
    share.set_password(PASSWORD)
    with pytest.raises(share.ShareError, match=says):
        wishlist.connect(token)
    assert not wishlist.connected()


def test_the_public_copy_says_nothing_about_the_wishlist(site, hub, tmp_path):  # noqa: F811
    from brickonomy.publicdb import write_public_copy
    conn = site[0]
    hub.phone(lambda items: items.update({"76999": {"name": "Not out yet", "qty": 1, "note": "gift idea"}}))
    wishlist.sync(conn)
    src = conn.execute("PRAGMA database_list").fetchone()[2]
    write_public_copy(src, tmp_path / "public.db")
    raw = (tmp_path / "public.db").read_bytes()
    assert b"76999" not in raw and b"gift idea" not in raw
    names = {r[0] for r in sqlite3.connect(tmp_path / "public.db").execute("SELECT name FROM sqlite_master")}
    assert "wish_sync" not in names


def test_the_page_syncs_and_refuses_other_sites(site, hub, monkeypatch):  # noqa: F811
    from brickonomy.web import app as app_mod
    path = site[0].execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(app_mod, "get_conn", lambda: dbq.connect(db_path=path))
    client = TestClient(app_mod.app)
    assert client.post("/api/portfolio/wishlist/sync").status_code == 403
    assert client.post("/api/portfolio/wishlist/sync", headers=HERE).json() == {"changed": False}
    hub.phone(lambda items: items["75192"].update(note="<b>sale</b>"))
    assert client.post("/api/portfolio/wishlist/sync", headers=HERE).json() == {"changed": True}
    page = client.get("/portfolio").text
    assert "&lt;b&gt;sale&lt;/b&gt;" in page and TOKEN not in page
