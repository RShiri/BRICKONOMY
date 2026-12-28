"""Write the copy of the database that gets committed, without the portfolio.

  python -m brickonomy.publicdb        # brickonomy.db -> data/brickonomy.db

This repository is public, so data/brickonomy.db is too. The portfolio table
says what is owned and what was paid for it; scanned prices are all the other
readers of that file need. VACUUM matters: DELETE alone leaves the old rows
readable in the file's free pages.
"""
import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .compat import REPO_ROOT
from .config import get_config

PUBLIC_DB = REPO_ROOT / "data" / "brickonomy.db"


def write_public_copy(src, dest) -> int:
    """Copy `src` to `dest` minus the portfolio. Returns rows left out.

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
