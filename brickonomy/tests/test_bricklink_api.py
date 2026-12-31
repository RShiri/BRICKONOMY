"""Live BrickLink prices: signed right, shown at home, kept nowhere."""

import pytest
from starlette.testclient import TestClient

from brickonomy import bricklink_api as bl
from brickonomy.config import get_config
from brickonomy.export import export
from brickonomy.tests.test_export import seeded_db  # noqa: F401

KEYS = {"consumer_key": "CKEY-MARK", "consumer_secret": "CSEC-MARK",
        "token": "TOK-MARK", "token_secret": "TSEC-MARK"}
DATA = {"item": {"no": "75192-1", "type": "SET"}, "new_or_used": "N",
        "currency_code": "ILS", "min_price": "2000.0000", "max_price": "3000.0000",
        "avg_price": "2500.0000", "qty_avg_price": "2468.1357",
        "unit_quantity": 12, "total_quantity": 14, "price_detail": []}


class Reply:
    status_code = 200

    def __init__(self, data, code=200):
        self.body = {"meta": {"code": code, "message": "", "description": ""}, "data": data}

    def json(self):
        return self.body


@pytest.fixture()
def calls(tmp_path, monkeypatch):
    monkeypatch.setenv(bl.PATH_ENV, str(tmp_path / "home" / "keys.json"))
    monkeypatch.setattr(get_config(), "auto_scan_on_view_days", 0)
    bl._memory.clear()
    made = []

    def get(url, params=None, headers=None, timeout=None):
        made.append((url, params, headers))
        return Reply(DATA)
    monkeypatch.setattr(bl.requests, "get", get)
    yield made
    bl._memory.clear()


@pytest.fixture()
def client(seeded_db, calls):
    from brickonomy.web.app import app
    return TestClient(app)


def test_the_signature_matches_a_published_example():
    """The worked example from the OAuth 1.0 specification, appendix A.5."""
    header = bl.auth_header(
        "http://photos.example.net/photos", {"file": "vacation.jpg", "size": "original"},
        {"consumer_key": "dpf43f3p2l4k3l03", "consumer_secret": "kd94hf93k423kf44",
         "token": "nnch734d00sl2jdk", "token_secret": "pfkkdhi9sl3r4s00"},
        nonce="kllo9940pd9333jh", timestamp=1191242096)
    assert 'oauth_signature="tR3%2BTy81lMeYAr%2FFid0kMTYa%2FWM%3D"' in header


def test_without_codes_nothing_shows_and_nothing_is_asked(client, calls):
    assert "liveBl" not in client.get("/sets/75192").text
    assert client.get("/api/live/75192").status_code == 404
    assert calls == []


def test_an_open_page_shows_sales_and_stores_none(client, calls, seeded_db):
    bl.save_keys(KEYS)
    page = client.get("/sets/75192").text
    assert 'id="liveBl"' in page and "not endorsed or certified" in page
    assert not any(v in page for v in KEYS.values())
    before = seeded_db.read_bytes()
    r = client.get("/api/live/75192")
    assert r.json()["new"]["average"] == 2468.14 and r.json()["new"]["sales"] == 12
    assert r.headers["cache-control"] == "no-store"
    assert [c[1]["new_or_used"] for c in calls] == ["N", "U"]
    assert calls[0][0].endswith("/items/SET/75192-1/price")
    client.get("/api/live/75192")
    assert len(calls) == 2, "asked again within the hour"
    assert seeded_db.read_bytes() == before


def test_the_live_value_combines_live_sales_with_the_last_listings(client, seeded_db):
    from brickonomy import db as dbq
    bl.save_keys(KEYS)
    c = dbq.connect(db_path=str(seeded_db))
    dbq.insert_snapshot(c, "75192", "bricklink", "new", "offers", "ILS",
                        listing_count=2, raw=[{"price": 3000, "qty": 1}] * 2)
    c.commit()
    c.close()
    got = client.get("/api/live/75192?condition=new").json()
    assert got["values"]["new"] == {"value": pytest.approx(2468.14 * .7 + 900, abs=.01),
                                    "listings": 2, "currency": "ILS"}
    assert "used" not in got


def test_no_live_sales_leaves_the_listings_alone(client, monkeypatch):
    """The scanned sales are older than the answer that nothing sold."""
    bl.save_keys(KEYS)
    monkeypatch.setattr(bl.requests, "get", lambda *a, **k: Reply({"qty_avg_price": "0"}))
    got = client.get("/api/live/75192?condition=new").json()
    assert got["new"] is None and got["values"]["new"] is None


def test_the_collection_page_offers_the_lookup_only_with_codes(client, calls):
    assert "liveAll" not in client.get("/portfolio").text
    bl.save_keys(KEYS)
    assert 'id="liveAll"' in client.get("/portfolio").text
    assert calls == [], "looked up before being asked to"


def test_answers_are_forgotten_after_an_hour(calls, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(bl.time, "monotonic", lambda: clock[0])
    bl.sold("75192", "S", "new", "ILS", KEYS)
    clock[0] += bl.KEEP_SECONDS + 1
    bl.sold("sw0879", "M", "new", "ILS", KEYS)
    assert len(bl._memory) == 1
    assert calls[-1][0].endswith("/items/MINIFIG/sw0879/price")


def test_a_refusal_is_explained_without_the_codes(client, monkeypatch):
    bl.save_keys(KEYS)
    monkeypatch.setattr(bl.requests, "get", lambda *a, **k: Reply({}, 401))
    r = client.get("/api/live/75192")
    assert r.status_code == 502 and "internet address changed" in r.json()["error"]
    assert not any(v in r.text for v in KEYS.values())


def test_the_published_site_has_none_of_it(client, calls, tmp_path):
    """Even on the computer where the codes are saved and prices were looked up."""
    bl.save_keys(KEYS)
    client.get("/api/live/75192")
    calls.clear()
    out = tmp_path / "site"
    export(str(out), "ILS", quiet=True)
    assert calls == []
    for f in out.rglob("*"):
        if f.suffix in (".html", ".json"):
            text = f.read_text(encoding="utf-8")
            assert "liveBl" not in text and "liveAll" not in text and "2468.14" not in text, f
            assert not any(v in text for v in KEYS.values()), f


def test_the_codes_stay_out_of_the_repository(monkeypatch):
    from brickonomy.compat import REPO_ROOT
    monkeypatch.delenv(bl.PATH_ENV, raising=False)
    assert REPO_ROOT not in bl.keys_path().parents
