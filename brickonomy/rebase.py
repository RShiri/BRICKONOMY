"""Recompute the stored headline series with the current valuation rule.

  python -m brickonomy.rebase --dry-run    # report only, touch nothing
  python -m brickonomy.rebase              # back up, then rewrite

Run it once after the rule in analytics.valuation changes. Without it the
history keeps the old rule up to that day, and the change of rule shows up in
charts and growth as if the market had moved.

Nothing is scraped: each stored value is worked out again from the scans that
existed on its date. The database is copied to a timestamped backup first.
"""
import argparse
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from . import db as dbq
from .analytics.valuation import value_breakdown
from .config import get_config

# A value used to be stored moments before the listings of the same scan.
SAME_SCAN = timedelta(minutes=10)


def rebuild(conn, dry_run=False, log=print):
    """Revalue every blended row in place, keeping its date."""
    rows = conn.execute(
        """SELECT id, item_id, condition, market_price, confidence, scraped_at
           FROM price_snapshots WHERE source='blended' AND kind='market'
           ORDER BY item_id, condition, scraped_at""").fetchall()
    changes, unpriced = [], 0
    for row in rows:
        as_of = (datetime.fromisoformat(row["scraped_at"]) + SAME_SCAN).isoformat()
        d = value_breakdown(conn, row["item_id"], row["condition"], as_of=as_of)
        if not d:
            unpriced += 1       # the scans behind it are gone; leave it be
        elif (d["value"], d["confidence"]) != (row["market_price"], row["confidence"]):
            changes.append((d["value"], d["confidence"], row["id"]))

    log(f"  headline rows:      {len(rows):,}")
    log(f"  revalued:           {len(changes):,}")
    if unpriced:
        log(f"  left as they were:  {unpriced:,} (no scan left to value them from)")
    if dry_run:
        log("  dry run — nothing written")
        return {"written": 0, "changed": len(changes)}
    conn.executemany(
        "UPDATE price_snapshots SET market_price=?, confidence=? WHERE id=?", changes)
    conn.commit()
    return {"written": len(changes), "changed": len(changes)}


def backup(path, log=print):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = Path(f"{path}.{stamp}.bak")
    shutil.copy2(path, dest)
    log(f"✔ backed up to {dest.name}")
    return dest


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change and write nothing")
    ap.add_argument("--no-backup", action="store_true",
                    help="skip the timestamped database copy")
    args = ap.parse_args()

    path = get_config().db_path
    print(f"Rebasing headline values in {path}")
    if not args.dry_run and not args.no_backup:
        backup(path)

    conn = dbq.connect()
    try:
        rebuild(conn, dry_run=args.dry_run)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
