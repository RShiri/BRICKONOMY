"""What gets committed or published must not say what is owned."""
import sqlite3
from contextlib import closing

import pytest

from brickonomy import lockbox
from brickonomy.config import get_config
from brickonomy.export import export
from brickonomy.publicdb import PUBLIC_DB, write_public_copy
from brickonomy.tests.test_export import seeded_db  # noqa: F401


@pytest.fixture()
def hidden(monkeypatch):
    monkeypatch.delenv(lockbox.ENV_VAR, raising=False)
    monkeypatch.delenv(lockbox.PUBLIC_ENV_VAR, raising=False)
    monkeypatch.setattr(get_config(), "portfolio_public", False)


def test_the_copy_keeps_prices_and_drops_the_portfolio(seeded_db, tmp_path):
    with closing(sqlite3.connect(seeded_db)) as c:
        c.execute("UPDATE portfolio SET purchase_currency='MARKER_XYZ'")
        c.commit()
    dest = tmp_path / "data" / "public.db"
    assert write_public_copy(seeded_db, dest) == 1
    with closing(sqlite3.connect(dest)) as c:
        assert c.execute("SELECT COUNT(*) FROM portfolio").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM price_snapshots").fetchone()[0] == 2
    assert b"MARKER_XYZ" not in dest.read_bytes(), "deleted rows left in free pages"
    with closing(sqlite3.connect(seeded_db)) as c:
        assert c.execute("SELECT COUNT(*) FROM portfolio").fetchone()[0] == 1


def test_the_copy_hides_what_the_nightly_scan_covers(seeded_db, tmp_path):
    """Owned sets are scanned every night, so timing must not single them out."""
    with closing(sqlite3.connect(seeded_db)) as c:
        c.execute("DELETE FROM price_snapshots")
        owned = c.execute("SELECT item_id FROM portfolio").fetchone()[0]
        def scan(item, at):
            c.execute("""INSERT INTO price_snapshots (item_id, source, condition, kind,
                         currency, market_price, scraped_at)
                         VALUES (?, 'blended', 'new', 'market', 'ILS', 5, ?)""", (item, at))
        for day in range(1, 9):
            scan(owned, f"2026-08-{day:02}T01:00:00")
        scan("A1", "2026-08-05T03:00:00")
        scan("A2", "2026-08-06T03:00:00")
        scan(owned, "2026-09-02T01:00:00")
        c.commit()
    dest = tmp_path / "public.db"
    write_public_copy(seeded_db, dest)
    with closing(sqlite3.connect(dest)) as c:
        rows = c.execute("SELECT item_id, scraped_at FROM price_snapshots ORDER BY id").fetchall()
    assert rows == sorted((i, "2026-08-01T00:00:00") for i in (owned, "A1", "A2"))


def test_the_committed_database_has_no_portfolio():
    if not PUBLIC_DB.exists():
        pytest.skip("no committed database")
    with closing(sqlite3.connect(f"{PUBLIC_DB.as_uri()}?mode=ro", uri=True)) as c:
        assert c.execute("SELECT COUNT(*) FROM portfolio").fetchone()[0] == 0


def test_the_landing_page_says_nothing_about_the_collection(
        seeded_db, hidden, tmp_path):
    out = tmp_path / "site"
    old = out / "api" / "portfolio" / "history.json"
    old.parent.mkdir(parents=True)
    old.write_text("[]")
    export(str(out), "ILS", quiet=True)
    text = (out / "index.html").read_text(encoding="utf-8")
    for giveaway in ("Portfolio value", "sets owned", "Gain vs paid", "Top gainers"):
        assert giveaway not in text
    assert "Best deals right now" in text
    assert not old.exists(), "a history published earlier must be taken down"


def test_the_live_app_still_shows_the_collection(seeded_db, hidden):
    from starlette.testclient import TestClient
    from brickonomy.web import app as webapp
    assert "Portfolio value" in TestClient(webapp.app).get("/").text
