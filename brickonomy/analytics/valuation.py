"""Valuation: the one official number per item, plus the source comparison.

The headline value rests on BrickLink alone, from two things: the average of
its last-6-months *sold* listings, and what sellers ask for the whole item now.
Sales lead, because they are completed transactions; listings show where the
price stands today and matter more when little has sold (see ASK_SHARES).
Everything downstream (portfolio totals, growth, forecasts, deals, minifig
values) reads that one number through `current_value`.

The other sources are still scraped, still shown side by side on an item page,
and still power the "cheapest right now" panel — they just do not move the
valuation:

  eBay     asking prices are aspirational, routinely 2-3x what the same set
           sells for on BrickLink, and the gap does not close.
  BrickOwl a thin market; a handful of optimistic stores set the average.
           Its own six-month sales average does stand in where BrickLink has
           no figure at all, labelled as such and never above LOW confidence.

`blend()` remains the source-comparison view and marks which sources are
excluded from the value. Headline rows are persisted under source='blended'
so the existing history/chart/delta queries keep reading one series.
"""
from datetime import datetime, timedelta

from .. import db as dbq
from ..currency import convert
from .listings import going_rate

CONFIDENCE_WEIGHT = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
BLEND_CURRENCY = "ILS"          # blended snapshots are stored in this currency
MAX_SOURCE_AGE_DAYS = 14        # ignore sources with no recent scan

SOURCES = ("bricklink", "ebay", "brickowl")

# Where the official number comes from. Each case is labelled so the UI can say
# which one was used.
HEADLINE_SOURCE = "bricklink"
SOLD_BASIS = "BrickLink 6-month sold average"
MIXED_BASIS = "BrickLink 6-month sold average and current listings"
ASKS_BASIS = "BrickLink current listings (no sold history)"
SUMMARY_BASIS = (
    ("market", "market_price", "BrickLink market price (no sold history)"),
    ("stock", "price_avg", "BrickLink current asking average (never sold)"),
)

# (sales at least, share of the value current listings carry). Listings run
# about 14% above sales over the owner's collection (December 2026), so they
# never outweigh sales; they count for more as sales get fewer.
ASK_SHARES = ((10, 0.30), (3, 0.40), (0, 0.50))

# Written only by brickonomy.popular, from the Brick Owl API: the page scraper
# sees asks and stores no 'sold' rows.
BRICKOWL_BASIS = "Brick Owl 6-month sold average (no BrickLink figure)"

# Any value not backed by completed sales needs more than one seller behind
# it. A lone ask is one person's opinion, not a market: set 65572 had no sold
# history at all and a single ₪45,061 listing. PriceAnalyzer turned that ask
# into a "market price", which became the headline value and put a 0-part
# co-pack at the top of every list sorted by price.
MIN_ASKS_FOR_FALLBACK = 2


def latest_per_source(conn, item_id, condition):
    """{source: snapshot_row} of the freshest market snapshot per source."""
    out = {}
    for source in SOURCES:
        row = dbq.latest_snapshot(conn, item_id, source, condition, kind="market")
        if row and row["market_price"]:
            out[source] = row
    return out


def blend(conn, item_id, condition, max_age_days=MAX_SOURCE_AGE_DAYS):
    """Confidence-weighted blended market price in BLEND_CURRENCY.

    Returns (value, confidence, per_source) or (None, None, per_source);
    per_source: {source: {'price', 'native', 'currency', 'confidence', 'scraped_at'}}.
    """
    cutoff = datetime.now() - timedelta(days=max_age_days)
    per_source = {}
    weighted_sum, weight_total = 0.0, 0
    best_confidence = "LOW"

    for source, row in latest_per_source(conn, item_id, condition).items():
        try:
            age_ok = datetime.fromisoformat(row["scraped_at"]) >= cutoff
        except (TypeError, ValueError):
            age_ok = True
        converted = convert(conn, row["market_price"], row["currency"], BLEND_CURRENCY)
        per_source[source] = {
            "price": converted,
            "native": row["market_price"],
            "currency": row["currency"],
            "confidence": row["confidence"],
            "scraped_at": row["scraped_at"],
            "stale": not age_ok,
            # Shown struck-through in the comparison table: scraped and
            # displayed for reference, but it does not move the valuation.
            "excluded": source != HEADLINE_SOURCE,
        }
        if not age_ok or not converted or converted <= 0:
            continue
        w = CONFIDENCE_WEIGHT.get(row["confidence"], 1)
        weighted_sum += converted * w
        weight_total += w
        if CONFIDENCE_WEIGHT.get(row["confidence"], 1) > CONFIDENCE_WEIGHT.get(best_confidence, 1):
            best_confidence = row["confidence"]

    if weight_total == 0:
        return None, None, per_source
    return weighted_sum / weight_total, best_confidence, per_source


def ask_share(sales):
    """How much of the value current listings carry beside `sales` sales."""
    return next(share for at_least, share in ASK_SHARES if sales >= at_least)


FROM_SCANS = object()


def value_breakdown(conn, item_id, condition, as_of=None,
                    max_age_days=MAX_SOURCE_AGE_DAYS, sold=FROM_SCANS):
    """The official value in BLEND_CURRENCY and what it was made from.

    {value, confidence, basis, as_of, source, sold, asks, ask_share}, or None
    when no source has a usable figure. `sold` and `asks` are {price, count,
    as_of} or None. `as_of` values the item as it stood then. Pass `sold`, or
    None for no sales, to use sales looked up elsewhere instead of scanned ones.
    """
    now = datetime.fromisoformat(as_of) if as_of else datetime.now()
    cutoff = now - timedelta(days=max_age_days)

    def fresh(ts):
        try:
            return datetime.fromisoformat(ts) >= cutoff
        except (TypeError, ValueError):
            return True

    def latest(source, kind):
        return dbq.latest_snapshot(conn, item_id, source, condition,
                                   kind=kind, as_of=as_of)

    def result(value, confidence, basis, ts, source=HEADLINE_SOURCE,
               sold=None, asks=None, share=0.0):
        return {"value": round(value, 2), "confidence": confidence,
                "basis": basis, "as_of": ts, "source": source,
                "sold": sold, "asks": asks, "ask_share": share}

    row = None
    if sold is FROM_SCANS:
        row, sold = latest(HEADLINE_SOURCE, "sold"), None
    if row and row["price_avg"] and row["price_avg"] > 0:
        price = convert(conn, row["price_avg"], row["currency"], BLEND_CURRENCY)
        if price and price > 0:
            sold = {"price": price, "as_of": row["scraped_at"],
                    "count": row["total_qty"] or row["listing_count"] or 0}
    asks = going_rate(conn, item_id, condition,
                      value_ils=sold["price"] if sold else None, as_of=as_of)

    if sold:
        # Few sales are thin evidence, and a stale scrape is weaker than a
        # fresh one. Listings do not raise it: asking is not selling.
        count = sold["count"]
        confidence = ("LOW" if not fresh(sold["as_of"]) or count < 3
                      else "MEDIUM" if count < 10 else "HIGH")
        if not asks:
            return result(sold["price"], confidence, SOLD_BASIS, sold["as_of"],
                          sold=sold)
        share = ask_share(count)
        return result(sold["price"] * (1 - share) + asks["price"] * share,
                      confidence, MIXED_BASIS, sold["as_of"],
                      sold=sold, asks=asks, share=share)
    if asks:
        return result(asks["price"], "LOW", ASKS_BASIS, asks["as_of"],
                      asks=asks, share=1.0)

    # Scans that kept no listing-by-listing detail.
    for kind, column, label in SUMMARY_BASIS:
        row = latest(HEADLINE_SOURCE, kind)
        if not row or not row[column] or row[column] <= 0:
            continue
        stock = latest(HEADLINE_SOURCE, "stock")
        if not stock or stock["raw_json"] or \
                (stock["listing_count"] or 0) < MIN_ASKS_FOR_FALLBACK:
            continue    # one ask is not a price
        value = convert(conn, row[column], row["currency"], BLEND_CURRENCY)
        if value and value > 0:
            confidence = (row["confidence"] or "LOW") if fresh(row["scraped_at"]) else "LOW"
            return result(value, confidence, label, row["scraped_at"])

    row = latest("brickowl", "sold")
    if row and row["price_avg"] and row["price_avg"] > 0:
        value = convert(conn, row["price_avg"], row["currency"], BLEND_CURRENCY)
        if value and value > 0:
            return result(value, "LOW", BRICKOWL_BASIS, row["scraped_at"],
                          source="brickowl")
    return None


def headline_value(conn, item_id, condition, max_age_days=MAX_SOURCE_AGE_DAYS):
    """(value, confidence, basis_label, scraped_at), all None without a value."""
    d = value_breakdown(conn, item_id, condition, max_age_days=max_age_days)
    return ((d["value"], d["confidence"], d["basis"], d["as_of"]) if d
            else (None, None, None, None))


def store_blended(conn, item_id, current_only=False):
    """Persist the headline value for both conditions under source='blended'.
    Returns {condition: value}.

    current_only skips a value resting on an old scan. Storing it again would
    date an old price to today, which matters to a run that did not refresh
    the source the value comes from."""
    out = {}
    cutoff = (datetime.now() - timedelta(days=MAX_SOURCE_AGE_DAYS)).isoformat()
    for condition in ("new", "used"):
        value, confidence, _, as_of = headline_value(conn, item_id, condition)
        if current_only and (as_of or "") < cutoff:
            continue
        if value and value > 0:
            dbq.insert_snapshot(
                conn, item_id, "blended", condition, "market", BLEND_CURRENCY,
                market_price=round(value, 2), confidence=confidence,
            )
            out[condition] = round(value, 2)
    conn.commit()
    return out


def current_value(conn, item_id, condition="new"):
    """The official value: latest stored headline row, else computed live.

    Kept to three return values because every caller on the site unpacks it
    that way; `value_breakdown` is the richer view for an item page.
    """
    row = dbq.latest_snapshot(conn, item_id, "blended", condition, kind="market")
    if row and row["market_price"]:
        return row["market_price"], row["confidence"], row["scraped_at"]
    value, confidence, _, ts = headline_value(conn, item_id, condition)
    return value, confidence, ts
