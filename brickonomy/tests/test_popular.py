"""Popular sets are priced through the Brick Owl API — offline tests."""
import sqlite3
from contextlib import closing

import pytest

from brickonomy import db as dbq
from brickonomy import popular
from brickonomy.analytics.valuation import current_value, headline_value
from brickonomy.publicdb import write_public_copy
from brickonomy.tests.test_export import seeded_db  # noqa: F401

# Field names from https://www.brickowl.com/api_docs, read 2026-12-29.
HISTORY = {
    "6months_average_new": "95.00", "6months_qty_average_new": "100.00",
    "6months_min_new": "80.000", "6months_max_new": "130.000",
    "6months_average_used": "0.00", "6months_qty_average_used": "0.00",
    "current_average_new": "140.00", "current_min_new": "110.000",
    "current_total_lots_new": "7", "current_total_amount_new": "9",
    "current_average_used": "0.00", "current_total_lots_used": "0",
}


class Reply:
    def __init__(self, body, status=200, headers=None):
        self.body, self.status_code, self.headers = body, status, headers or {}

    def json(self):
        return self.body


class Http:
    """Answers each method from a table; a list is used up one by one."""
    def __init__(self, **answers):
        self.headers, self.calls, self.answers = {}, [], answers

    def get(self, url, params=None, timeout=None):
        method = url.rsplit("/", 1)[1]
        self.calls.append((method, params))
        answer = self.answers[method]
        if isinstance(answer, list):
            answer = answer.pop(0)
        return answer if isinstance(answer, Reply) else Reply(answer)


def api(http):
    return popular.BrickOwlApi("SECRET", session=http, sleep=lambda s: None)


@pytest.fixture()
def conn(seeded_db):
    c = dbq.connect()
    yield c
    c.close()


def test_the_list_is_short_and_well_formed():
    sets = popular.popular_sets()
    assert 30 <= len(sets) <= 60
    assert all(i.isdigit() and n for i, n in sets.items())


def test_a_scan_prices_a_set_it_did_not_know(conn):
    http = Http(id_lookup={"boids": ["976436"]}, price_history=HISTORY)
    assert popular.scan(conn, api(http), {"72306": "PlayStation"},
                        log=lambda *_: None) == (["72306"], [])
    value, confidence, _ = current_value(conn, "72306", "new")
    assert value == pytest.approx(100 / 0.8 * 3.5)       # GBP -> USD -> ILS
    assert confidence == "LOW"
    assert current_value(conn, "72306", "used")[0] is None, "0.00 means no data"
    assert http.headers["Authorization"] == "Bearer SECRET"
    # The id is remembered, so the next run asks once a set.
    http.calls.clear()
    popular.scan(conn, api(http), {"72306": "PlayStation"}, log=lambda *_: None)
    assert [m for m, _ in http.calls] == ["price_history"]


def test_bricklink_still_decides_and_is_not_redated(conn):
    dbq.insert_snapshot(conn, "75192", "bricklink", "new", "sold", "ILS",
                        price_avg=3000, total_qty=20, scraped_at="2026-01-01T00:00:00")
    before = conn.execute("SELECT COUNT(*) FROM price_snapshots WHERE source='blended'"
                          ).fetchone()[0]
    http = Http(id_lookup={"boids": ["1"]}, price_history=HISTORY)
    popular.scan(conn, api(http), {"75192": "Falcon"}, log=lambda *_: None)
    assert headline_value(conn, "75192", "new")[0] == 3000
    assert conn.execute("SELECT COUNT(*) FROM price_snapshots WHERE source='blended'"
                        ).fetchone()[0] == before


def test_the_set_page_credits_the_site_the_value_came_from(conn):
    from fastapi.testclient import TestClient
    from brickonomy.web.app import app

    http = Http(id_lookup={"boids": ["1"]}, price_history=HISTORY)
    popular.scan(conn, api(http), {"72306": "PlayStation"}, log=lambda *_: None)
    html = TestClient(app).get("/sets/72306").text
    assert "80% of the Brick Owl value" in html
    assert "BrickLink value" not in html
    assert "Both prices are from BrickLink" not in html
    assert 'href="https://www.brickowl.com' in html


def test_an_ambiguous_or_missing_set_is_skipped(conn):
    http = Http(id_lookup=[{"boids": ["1", "2"]}, {"boids": []}, {"boids": []}],
                price_history=HISTORY)
    priced, problems = popular.scan(conn, api(http), {"1": "a", "2": "b"},
                                    log=lambda *_: None)
    assert priced == [] and [p[0] for p in problems] == ["1", "2"]


def test_a_refused_key_stops_at_once(conn):
    http = Http(id_lookup=Reply({}, 403))
    with pytest.raises(popular.KeyRejected) as err:
        popular.scan(conn, api(http), {"1": "a", "2": "b"}, log=lambda *_: None)
    assert len(http.calls) == 1 and "SECRET" not in str(err.value)
    with pytest.raises(popular.KeyRejected):
        popular.BrickOwlApi("")


def test_it_waits_when_told_to():
    waits = []
    http = Http(price_history=[Reply({}, 429, {"Retry-After": "7"}), Reply(HISTORY)])
    client = popular.BrickOwlApi("k", session=http, sleep=waits.append)
    assert client.price_history("1") == HISTORY
    assert 7 in waits


def test_a_new_public_copy_keeps_the_popular_prices(seeded_db, tmp_path):
    """The owner's machine never sees these prices, so publishing from it
    must not wipe them. Nothing else is carried over."""
    dest = tmp_path / "public.db"
    write_public_copy(seeded_db, dest)
    with closing(sqlite3.connect(dest)) as c:
        for item, source, kind in (("72306", "brickowl", "sold"),
                                   ("72306", "blended", "market"),
                                   ("72306", "bricklink", "sold"),
                                   ("99999", "brickowl", "sold")):
            c.execute("""INSERT INTO price_snapshots (item_id, source, condition, kind,
                         currency, price_avg, scraped_at) VALUES
                         (?, ?, 'new', ?, 'GBP', 5, '2026-12-01T00:00:00')""",
                      (item, source, kind))
        c.execute("INSERT INTO items (item_id, name) VALUES ('72306', 'PlayStation')")
        c.commit()
    other = tmp_path / "elsewhere.db"       # as the export does
    write_public_copy(seeded_db, other, previous=dest)
    with closing(sqlite3.connect(other)) as c:
        assert c.execute("SELECT name FROM items WHERE item_id='72306'").fetchone()
        assert c.execute("SELECT 1 FROM price_snapshots WHERE item_id='72306'").fetchone()
    for _ in range(2):          # and doing it twice adds nothing
        write_public_copy(seeded_db, dest)
        with closing(sqlite3.connect(dest)) as c:
            got = c.execute("""SELECT item_id, source FROM price_snapshots
                WHERE scraped_at LIKE '2026-12-01%' AND item_id != '75192'
                ORDER BY source""").fetchall()
        assert got == [("72306", "blended"), ("72306", "brickowl")]
