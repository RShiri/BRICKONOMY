"""Write the copy of the database that gets committed, without the portfolio.

  python -m brickonomy.publicdb        # brickonomy.db -> data/brickonomy.db

This repository is public, so data/brickonomy.db is too. The portfolio table
says what is owned and what was paid for it; scanned prices are all the other
readers of that file need. VACUUM matters: DELETE alone leaves the old rows
readable in the file's free pages.

The scan times give the collection away too: the nightly scan starts with what
is owned, so owned sets have the most scan days and the newest prices. The copy
therefore keeps one price an item a month, dated to the month alone, and leaves
out months in which mostly the collection was scanned, except for other items'
only prices.

The popular sets (brickonomy.popular) are priced by a scheduled job straight
into the committed copy, not on the owner's machine. The list is public and has
nothing to do with the collection, so their prices are carried over from the
copy being replaced.
"""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .compat import REPO_ROOT
from .config import get_config
from .popular import popular_sets

PUBLIC_DB = REPO_ROOT / "data" / "brickonomy.db"


def hide_scan_pattern(conn) -> None:
    """Take out what the timing of scans says about the collection.

    Call it while the portfolio is still there: it decides which months go.
    """
    conn.execute("""CREATE TEMP TABLE held AS
        SELECT item_id FROM portfolio WHERE owned > 0 OR wanted > 0
        UNION
        SELECT m.fig_id FROM set_minifigs m JOIN portfolio p
            ON p.item_id = m.set_id WHERE p.owned > 0 OR p.wanted > 0""")
    # Only once there are other months to show; a small new database is all
    # collection, and would publish nothing.
    months = conn.execute("""
        SELECT substr(scraped_at, 1, 7) month, COUNT(DISTINCT item_id) items,
               COUNT(DISTINCT CASE WHEN item_id IN (SELECT item_id FROM held)
                                   THEN item_id END) held
        FROM price_snapshots GROUP BY month""").fetchall()
    telling = [m for m, items, held in months if held * 2 > items]
    if len(telling) < len(months):
        # An item outside the collection keeps its price if it has no other.
        marks = ", ".join("?" * len(telling))
        conn.execute(f"""DELETE FROM price_snapshots
            WHERE substr(scraped_at, 1, 7) IN ({marks})
              AND (item_id IN (SELECT item_id FROM held) OR item_id IN (
                   SELECT item_id FROM price_snapshots
                   WHERE substr(scraped_at, 1, 7) NOT IN ({marks})))""", telling * 2)
    conn.execute("""DELETE FROM price_snapshots WHERE id NOT IN (
        SELECT id FROM (SELECT id, ROW_NUMBER() OVER (
            PARTITION BY item_id, source, condition, kind, substr(scraped_at, 1, 7)
            ORDER BY scraped_at DESC, id DESC) n FROM price_snapshots) WHERE n = 1)""")
    # Row ids follow the order of scanning, so they are dealt out again.
    cols = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(price_snapshots)")
                     if r[1] != "id")
    conn.execute(f"""CREATE TEMP TABLE kept AS SELECT {cols} FROM price_snapshots
                     ORDER BY substr(scraped_at, 1, 7), item_id, source, condition, kind""")
    conn.execute("DELETE FROM price_snapshots")
    conn.execute(f"INSERT INTO price_snapshots ({cols}) SELECT {cols} FROM kept ORDER BY rowid")
    for table, col in (("price_snapshots", "scraped_at"), ("part_out", "scraped_at"),
                       ("set_parts", "updated_at"), ("set_minifigs", "updated_at"),
                       ("items", "created_at"), ("items", "updated_at")):
        conn.execute(f"""UPDATE {table} SET {col} = substr({col}, 1, 7) || '-01T00:00:00'
                         WHERE {col} IS NOT NULL""")
    # Freshly fetched parts and figures of an owned set would say it as well.
    newest = conn.execute("SELECT MAX(scraped_at) FROM price_snapshots").fetchone()[0]
    if newest:
        for table, col in (("part_out", "scraped_at"), ("set_parts", "updated_at"),
                           ("set_minifigs", "updated_at"), ("items", "created_at"),
                           ("items", "updated_at")):
            conn.execute(f"UPDATE {table} SET {col} = MIN({col}, ?)", (newest,))
    conn.execute("DROP TABLE held")
    conn.execute("DROP TABLE kept")


def keep_popular_prices(conn, old) -> int:
    """Carry the popular sets' Brick Owl prices over from the copy at `old`.

    Only what that copy already published, and only months it has and the new
    one lacks, so nothing here says anything new about what is owned.
    """
    ids = list(popular_sets())
    marks = ", ".join("?" * len(ids))
    with closing(sqlite3.connect(f"{Path(old).resolve().as_uri()}?mode=ro",
                                 uri=True)) as was:
        cols = [r[1] for r in was.execute("PRAGMA table_info(price_snapshots)")
                if r[1] != "id"]
        rows = was.execute(f"""SELECT {', '.join(cols)} FROM price_snapshots s
            WHERE item_id IN ({marks}) AND source IN ('brickowl', 'blended')
              AND EXISTS (SELECT 1 FROM price_snapshots a
                          WHERE a.item_id = s.item_id AND a.source = 'brickowl'
                            AND a.kind = 'sold'
                            AND substr(a.scraped_at, 1, 7) = substr(s.scraped_at, 1, 7))
            ORDER BY id""", ids).fetchall()
        # A set newer than this machine's catalog needs its name as well.
        have = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
        icols = [r[1] for r in was.execute("PRAGMA table_info(items)") if r[1] in have]
        items = was.execute(f"SELECT {', '.join(icols)} FROM items "
                            f"WHERE item_id IN ({marks})", ids).fetchall() if rows else []
    conn.executemany(f"INSERT OR IGNORE INTO items ({', '.join(icols)}) "
                     f"VALUES ({', '.join('?' * len(icols))})", items)
    at = {c: cols.index(c) for c in ("item_id", "source", "condition", "kind", "scraped_at")}
    kept = 0
    for row in rows:
        same = [row[at[c]] for c in ("item_id", "source", "condition", "kind")]
        if conn.execute("""SELECT 1 FROM price_snapshots WHERE item_id=? AND source=?
                AND condition=? AND kind=? AND substr(scraped_at, 1, 7)=?""",
                        same + [row[at["scraped_at"]][:7]]).fetchone():
            continue
        conn.execute(f"INSERT INTO price_snapshots ({', '.join(cols)}) "
                     f"VALUES ({', '.join('?' * len(cols))})", row)
        kept += 1
    return kept


def write_public_copy(src, dest, previous=None) -> int:
    """Copy `src` to `dest` minus the portfolio. Returns rows left out.

    The popular sets' prices come along from `previous`, the last public copy;
    by default that is the one at `dest`.

    `src` is only read. `dest` is replaced once the copy is clean, so an
    interrupted run never leaves the portfolio where git would pick it up.
    """
    src, dest = Path(src), Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro",
                                     uri=True)) as a, \
                closing(sqlite3.connect(tmp)) as b:
            a.backup(b)
            b.execute("PRAGMA journal_mode=DELETE")
            hide_scan_pattern(b)
            # The wishlist, and items that are only here because of it.
            if b.execute("SELECT 1 FROM sqlite_master WHERE name = 'phone_sync'").fetchone():
                for table in ("price_snapshots", "items"):
                    b.execute(f"""DELETE FROM {table} WHERE item_id IN
                                  (SELECT item_id FROM phone_sync WHERE custom = 1)""")
                b.execute("DROP TABLE phone_sync")
            if Path(previous or dest).exists():
                keep_popular_prices(b, previous or dest)
            removed = b.execute("DELETE FROM portfolio").rowcount
            b.commit()
            b.execute("VACUUM")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return removed


def main():
    ap = argparse.ArgumentParser(
        description="Write the committed database copy, without the portfolio")
    ap.add_argument("--src", default=get_config().db_path)
    ap.add_argument("--out", default=str(PUBLIC_DB))
    args = ap.parse_args()
    removed = write_public_copy(args.src, args.out)
    print(f"[publicdb] wrote {args.out} — {removed} portfolio rows left out")


if __name__ == "__main__":
    main()
