"""Changes made on the phone, against a stand-in for GitHub."""
import base64
import json
import sqlite3

import pytest
from starlette.testclient import TestClient

from brickonomy import db as dbq
from brickonomy import lockbox, phonesync, share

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
        self.file, self.n, self.private, self.before_put = None, 0, False, None
        self.open, self.puts = None, 0
        self.tokens = {TOKEN}

    def request(self, method, url, headers, json=None, timeout=None):
        if headers["Authorization"] != f"Bearer {TOKEN}":
            return Answer(401)
        if url == f"{phonesync.API}/repos/{REPO}":
            return Answer(200, {"private": self.private})
        if url.endswith("/contents/open.json"):
            if method == "GET":
                return Answer(200, {"content": self.open, "sha": "o"}) if self.open else Answer(404)
            self.open, self.puts = json["content"], self.puts + 1
            return Answer(200, {})
        assert url == f"{phonesync.API}/repos/{REPO}/contents/list.json"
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

    def doc(self):
        return lockbox.unseal(json.loads(base64.b64decode(self.file)), self._key())

    def items(self):
        return self.doc()["items"]

    def own(self):
        return self.doc()["own"]

    def phone(self, edit, kind="items"):
        doc = self.doc()
        edit(doc.setdefault(kind, {}))
        self.file = lockbox.b64(json.dumps(lockbox.seal(doc, self._key())).encode())
        self.n += 1


@pytest.fixture()
def hub(site, tmp_path, monkeypatch):  # noqa: F811
    h = Hub()
    monkeypatch.setattr(phonesync.requests, "request", h.request)
    monkeypatch.setattr(phonesync, "LOG_FILE", tmp_path / "logs" / "changes.jsonl")
    share.set_password(PASSWORD)
    phonesync.connect(TOKEN)
    return h


def wanted(conn):
    return {r["item_id"]: r["wanted"] for r in conn.execute(
        "SELECT item_id, wanted FROM portfolio WHERE wanted > 0")}


def test_the_first_sync_sends_what_is_here(site, hub):  # noqa: F811
    assert phonesync.sync(site[0]) is False
    assert {i: e["qty"] for i, e in hub.items().items()} == {"75192": 1}
    assert b"75192" not in base64.b64decode(hub.file)


def test_changes_travel_both_ways(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)

    def edit(items):
        del items["75192"]
        items["76999"] = {"name": "Not out yet", "type": "S", "qty": 2, "note": "in March"}
    hub.phone(edit)
    assert phonesync.sync(conn) is True
    assert wanted(conn) == {"76999": 2}
    assert dbq.get_item(conn, "76999")["name"] == "Not out yet"

    dbq.update_holding(conn, "76999", wanted=0)
    dbq.add_wanted(conn, "75192")
    phonesync.sync(conn)
    assert set(hub.items()) == {"75192"}
    before = hub.n
    assert phonesync.sync(conn) is False and hub.n == before


def test_a_change_on_both_sides_keeps_the_item(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)
    hub.phone(lambda items: items.pop("75192"))
    dbq.update_holding(conn, "75192", wanted=3)
    phonesync.sync(conn)
    assert wanted(conn) == {"75192": 3} and hub.items()["75192"]["qty"] == 3


def test_a_save_from_the_phone_in_the_middle_is_not_lost(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)
    dbq.update_holding(conn, "75192", wanted=2)
    hub.before_put = lambda: hub.phone(lambda i: i.update({"10283": {"name": "Shuttle", "qty": 1}}))
    phonesync.sync(conn)
    assert wanted(conn) == {"75192": 2, "10283": 1}
    assert set(hub.items()) == {"75192", "10283"}


def test_wanting_a_second_copy_leaves_the_owned_one_alone(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)
    hub.phone(lambda items: items.update({"sw0879": {"name": "x", "qty": 1}}))
    phonesync.sync(conn)
    row = dbq.get_holding(conn, "sw0879")
    assert (row["owned"], row["wanted"], row["purchase_price"], row["notes"]) == \
        (2, 1, 25.0, "top secret drawer")


def test_odd_entries_do_no_harm(site, hub):  # noqa: F811
    conn = site[0]
    hub.phone(lambda items: items.update({
        "../x": {"qty": 1}, "11111": {"name": "  a\n b ", "qty": "many", "year": "soon"},
        "22222": {"qty": 10**9}}))
    phonesync.sync(conn)
    assert wanted(conn) == {"75192": 1, "11111": 1, "22222": 999}
    assert dbq.get_item(conn, "11111")["name"] == "a b"


def test_only_the_password_gives_the_key_for_the_list(site, hub):  # noqa: F811
    conn, git_hub, _ = site
    share.start_guest()
    share.publish(conn)
    data = online(git_hub)
    full = lockbox.unseal(data["owner"], base64.b64decode(share.state()["key"]))
    assert full["list"] == {"repo": REPO, "token": TOKEN, "key": share.state()["list_key"],
                            "open": False}
    guest = json.dumps(lockbox.unseal(data["guest"], link_key()))
    assert TOKEN not in guest and share.state()["list_key"] not in guest and "list" not in json.loads(guest)
    phonesync.disconnect()
    assert phonesync.access() is None and phonesync.sync(conn) is False


@pytest.mark.parametrize("token,says", [
    ("ghp_everything", "fine-grained"), ("github_pat_old", "no longer works")])
def test_an_unsuitable_key_is_refused(site, monkeypatch, token, says):  # noqa: F811
    h = Hub()
    monkeypatch.setattr(phonesync.requests, "request", h.request)
    share.set_password(PASSWORD)
    with pytest.raises(share.ShareError, match=says):
        phonesync.connect(token)
    assert not phonesync.connected()


def test_the_public_copy_says_nothing_about_the_wishlist(site, hub, tmp_path):  # noqa: F811
    from brickonomy.publicdb import write_public_copy
    conn = site[0]
    hub.phone(lambda items: items.update({"76999": {"name": "Not out yet", "qty": 1, "note": "gift idea"}}))
    phonesync.sync(conn)
    src = conn.execute("PRAGMA database_list").fetchone()[2]
    write_public_copy(src, tmp_path / "public.db")
    raw = (tmp_path / "public.db").read_bytes()
    assert b"76999" not in raw and b"gift idea" not in raw
    names = {r[0] for r in sqlite3.connect(tmp_path / "public.db").execute("SELECT name FROM sqlite_master")}
    assert "phone_sync" not in names


def test_the_page_syncs_and_refuses_other_sites(site, hub, monkeypatch):  # noqa: F811
    from brickonomy.web import app as app_mod
    path = site[0].execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(app_mod, "get_conn", lambda: dbq.connect(db_path=path))
    client = TestClient(app_mod.app)
    assert client.post("/api/portfolio/phone/sync").status_code == 403
    assert client.post("/api/portfolio/phone/sync", headers=HERE).json() == {"changed": False}
    hub.phone(lambda items: items["75192"].update(note="<b>sale</b>"))
    assert client.post("/api/portfolio/phone/sync", headers=HERE).json() == {"changed": True}
    page = client.get("/portfolio").text
    assert "&lt;b&gt;sale&lt;/b&gt;" in page and TOKEN not in page


FIG = {"owned": 2, "purchase_price": 25.0, "purchase_currency": "ILS",
       "purchase_date": "2026-05-01", "notes": "top secret drawer"}


def held(conn, iid="sw0879"):
    row = dbq.get_holding(conn, iid)
    return row and {k: row[k] for k in FIG}


def test_the_collection_reaches_the_phone_and_is_left_as_it_was(site, hub):  # noqa: F811
    conn = site[0]
    before = held(conn)
    assert phonesync.sync(conn) is False
    fig = hub.own()["sw0879"]
    assert (fig["qty"], fig["paid"], fig["ccy"], fig["date"], fig["note"]) == \
        (2, 25.0, "ILS", "2026-05-01", "top secret drawer")
    assert held(conn) == before == FIG


def test_editing_an_owned_item_on_the_phone(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)
    # Something else about it is changed here at the same time.
    dbq.update_holding(conn, "sw0879", notes="shelf")
    hub.phone(lambda own: own["sw0879"].update(paid=0, ccy="USD", condition="used"), "own")
    assert phonesync.sync(conn) is True
    assert held(conn) == {**FIG, "purchase_price": 0, "purchase_currency": "USD", "notes": "shelf"}
    assert hub.own()["sw0879"]["note"] == "shelf" and hub.own()["sw0879"]["paid"] == 0
    log = json.loads(phonesync.LOG_FILE.read_text().splitlines()[0])
    assert log["item"] == "sw0879" and log["before"]["purchase_price"] == 25.0


def test_adding_and_removing_owned_items_on_the_phone(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)

    def edit(own):
        del own["sw0879"]
        own["10283"] = {"name": "Shuttle", "qty": 1, "condition": "new", "paid": None, "date": None, "note": None}
    hub.phone(edit, "own")
    phonesync.sync(conn)
    assert held(conn) is None
    row = dbq.get_holding(conn, "10283")
    assert (row["owned"], row["wanted"], row["purchase_price"]) == (1, 0, None)


def test_a_lost_file_removes_nothing_here(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)
    hub.file = None
    assert phonesync.sync(conn) is False
    assert held(conn) == FIG and wanted(conn) == {"75192": 1}
    assert "sw0879" in hub.own() and "75192" in hub.items()


def test_long_notes_and_old_dates_are_not_rewritten(site, hub):  # noqa: F811
    conn = site[0]
    long = "two\nlines " + "x" * 400
    dbq.update_holding(conn, "sw0879", notes=long, purchase_date="06/28/2025")
    phonesync.sync(conn)
    assert hub.own()["sw0879"]["date"] == "2025-06-28"
    hub.phone(lambda own: own["sw0879"].update(qty=5), "own")
    phonesync.sync(conn)
    assert held(conn) == {**FIG, "owned": 5, "notes": long, "purchase_date": "06/28/2025"}


def test_bad_prices_are_unknown_prices(site, hub):  # noqa: F811
    conn = site[0]
    phonesync.sync(conn)
    hub.phone(lambda own: own["sw0879"].update(paid="lots"), "own")
    phonesync.sync(conn)
    assert held(conn)["purchase_price"] is None


def test_open_to_everyone_still_hides_what_was_paid(site, hub):  # noqa: F811
    conn, git_hub, _ = site
    share.publish(conn)
    assert online(git_hub)["open"] is None
    share.set_open(True)
    share.publish(conn)
    data = online(git_hub)
    assert data["open"].pop("at")
    assert data["open"] == share.payloads(conn)[1]
    text = json.dumps(data["open"])
    for private in ("paid", "secret", "raw", "wanted", "list", TOKEN, "2026-05-01"):
        assert private not in text
    share.remove()
    share.publish(conn)
    assert not online(git_hub).get("open")


def test_visitors_see_edits_without_publishing(site, hub):  # noqa: F811
    conn, git_hub, _ = site
    phonesync.sync(conn)
    phonesync.show_open(conn)
    assert hub.puts == 0                           # closed: nothing is written
    share.set_open(True)
    phonesync.show_open(conn)
    seen = json.loads(base64.b64decode(hub.open))
    assert {k: seen[k] for k in ("items", "in_sets")} == \
        {k: share.payloads(conn)[1][k] for k in ("items", "in_sets")}
    for private in ("paid", "secret", "2026-05-01", "wanted", TOKEN):
        assert private not in json.dumps(seen)
    phonesync.show_open(conn)
    assert hub.puts == 1                           # nothing new to say

    hub.phone(lambda own: own["sw0879"].update(qty=7), "own")
    phonesync.sync(conn)
    phonesync.show_open(conn)
    seen = json.loads(base64.b64decode(hub.open))
    assert next(i for i in seen["items"] if i["id"] == "sw0879")["qty"] == 7
    share.publish(conn)
    assert online(git_hub)["live"] == f"https://raw.githubusercontent.com/{REPO}/HEAD/open.json"

    share.set_open(False)
    phonesync.show_open(conn)
    assert json.loads(base64.b64decode(hub.open)) is None and phonesync.live_url() is None


def test_a_private_repository_shows_visitors_nothing(site, hub):  # noqa: F811
    conn = site[0]
    share.set_open(True)
    hub.private = True
    phonesync.show_open(conn)
    assert hub.open is None and phonesync.live_url() is None
