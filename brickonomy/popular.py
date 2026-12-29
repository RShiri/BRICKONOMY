"""Price a short public list of popular sets through the Brick Owl API.

  python -m brickonomy.popular --list
  python -m brickonomy.popular            # needs BRICKOWL_API_KEY

Kept apart from brickonomy.refresh on purpose. That one starts with what is
owned, so its results cannot be published; this one reads a fixed list that
anyone can see (popular_sets.json) and never looks at the portfolio.

It also asks for the data the way the site offers it: the documented API, one
or two requests a set, with a User-Agent of its own. The terms ask that prices
shown from it link back to Brick Owl, which the page footer and the set pages
do. https://www.brickowl.com/api_docs
"""
import argparse
import json
import os
import time
from pathlib import Path

import requests

from . import db as dbq
from .analytics.valuation import store_blended

API = "https://api.brickowl.com/v1"
KEY_ENV = "BRICKOWL_API_KEY"
USER_AGENT = "Brickonomy/1.0 (+https://github.com/RShiri/BRICKONOMY)"
LIST_PATH = Path(__file__).resolve().parent / "popular_sets.json"
SOURCE = "brickowl"
PAUSE_SECONDS = 0.5             # 120 a minute, against a limit of 600


class ApiError(Exception):
    """One request failed; the next set may still work."""


class KeyRejected(ApiError):
    """The key is missing or refused, so no request will work."""


def popular_sets(path=LIST_PATH):
    """{set number: name}, in list order."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {**data["bestsellers"], **data["most_owned"]}


class BrickOwlApi:
    def __init__(self, key, session=None, sleep=time.sleep):
        if not key:
            raise KeyRejected(f"{KEY_ENV} is not set")
        self.http = session or requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {key}",
                                  "User-Agent": USER_AGENT})
        self.sleep = sleep

    def get(self, method, **params):
        for attempt in (1, 2):
            self.sleep(PAUSE_SECONDS)
            try:
                r = self.http.get(f"{API}/{method}", params=params, timeout=30)
            except requests.RequestException as exc:
                raise ApiError(f"{method}: {type(exc).__name__}") from exc
            if r.status_code == 429 and attempt == 1:
                try:
                    wait = int(r.headers.get("Retry-After", 60))
                except ValueError:
                    wait = 60
                self.sleep(min(max(wait, 1), 300))
                continue
            break
        if r.status_code in (401, 403):
            raise KeyRejected(f"{method}: key refused (HTTP {r.status_code})")
        if r.status_code != 200:
            raise ApiError(f"{method}: HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as exc:
            raise ApiError(f"{method}: not JSON") from exc

    def set_boid(self, set_id):
        """Brick Owl's id for a set. Two candidates are not an answer: a price
        filed under the wrong item is worse than none."""
        for ref in (f"{set_id}-1", set_id):
            found = self.get("catalog/id_lookup", id=ref, type="Set",
                             id_type="set_number")
            boids = found.get("boids") if isinstance(found, dict) else None
            if boids:
                if len(boids) > 1:
                    raise ApiError(f"{set_id}: {len(boids)} possible items")
                return str(boids[0])
        raise ApiError(f"{set_id}: not in Brick Owl's catalog")

    def price_history(self, boid):
        found = self.get("catalog/price_history", boid=boid)
        if not isinstance(found, dict):
            raise ApiError("catalog/price_history: unexpected answer")
        return found


def _num(history, key):
    """A positive number, or None. The API writes "0.00" for "no data"."""
    try:
        value = float(history.get(key) or 0)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def store_history(conn, set_id, history):
    """Write one set's prices (GBP). Returns the conditions that had any."""
    stored = []
    for condition in ("new", "used"):
        def pick(name):
            return _num(history, f"{name}_{condition}")

        # Weighted by quantity where given, as the BrickLink averages are.
        sold = pick("6months_qty_average") or pick("6months_average")
        asked = pick("current_qty_average") or pick("current_average")
        if sold:
            dbq.insert_snapshot(conn, set_id, SOURCE, condition, "sold", "GBP",
                                price_min=pick("6months_min"), price_avg=sold,
                                price_max=pick("6months_max"), confidence="LOW")
        if asked:
            dbq.insert_snapshot(conn, set_id, SOURCE, condition, "stock", "GBP",
                                price_min=pick("current_min"), price_avg=asked,
                                price_max=pick("current_max"), confidence="LOW",
                                listing_count=int(pick("current_total_lots") or 0) or None,
                                total_qty=int(pick("current_total_amount") or 0) or None)
        if sold or asked:
            # LOW because the API does not say how many sales are behind it.
            dbq.insert_snapshot(conn, set_id, SOURCE, condition, "market", "GBP",
                                market_price=sold or asked, confidence="LOW")
            stored.append(condition)
    conn.commit()
    return stored


def scan(conn, api, sets=None, log=print):
    """Price every set in the list. Returns (priced, problems)."""
    sets = sets or popular_sets()
    priced, problems = [], []
    for n, (set_id, name) in enumerate(sets.items(), 1):
        row = dbq.get_item(conn, set_id)
        if row is None:
            dbq.upsert_item(conn, set_id, item_type="S", name=name)
            row = dbq.get_item(conn, set_id)
        try:
            boid = row["brickowl_boid"]
            if not boid:
                boid = api.set_boid(set_id)
                dbq.upsert_item(conn, set_id, brickowl_boid=boid)
            stored = store_history(conn, set_id, api.price_history(boid))
        except KeyRejected:
            raise
        except ApiError as exc:
            problems.append((set_id, str(exc)))
            log(f"[{n}/{len(sets)}] {set_id} ✘ {exc}")
            continue
        if not stored:
            problems.append((set_id, "no prices"))
            log(f"[{n}/{len(sets)}] {set_id} ○ no prices")
            continue
        store_blended(conn, set_id, current_only=True)
        priced.append(set_id)
        log(f"[{n}/{len(sets)}] {set_id} ✔ {', '.join(stored)}")
    return priced, problems


def main():
    ap = argparse.ArgumentParser(
        description="Price a public list of popular sets through the Brick Owl API")
    ap.add_argument("--list", action="store_true", help="print the list and stop")
    args = ap.parse_args()

    if args.list:
        for set_id, name in popular_sets().items():
            print(f"{set_id:7} {name}")
        return
    conn = dbq.connect()
    try:
        api = BrickOwlApi(os.environ.get(KEY_ENV, "").strip())
        priced, problems = scan(conn, api)
    except KeyRejected as exc:
        raise SystemExit(f"{exc}. Create a key at https://www.brickowl.com/user/api_keys")
    finally:
        conn.close()
    print(f"\nPriced {len(priced)} sets; {len(problems)} without a price.")
    # A handful of gaps is normal; mostly gaps means something changed, and
    # the workflow must not publish that.
    if len(priced) * 2 < len(priced) + len(problems):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
