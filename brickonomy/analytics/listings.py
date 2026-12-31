"""The live offers behind a price — and which of them to believe.

Every page that says "you could buy this today" goes through here: the deals
finder, the part-out leaderboard and the set page's cheapest-price panel. It
lives in analytics rather than the web layer because the web layer is a view
over this, not the other way round.
"""
import json
import statistics
import re
from datetime import datetime, timedelta

# A live ask below this fraction of the item's value is a mismatched listing,
# not a bargain. BrickOwl matches some set numbers against parts that share the
# number — 11211 is both a set and a very common brick — which produced
# three-agora "sets" worth ₪1,000 topping every ranked list at margins in the
# millions of percent. Real discounts in this data run 10–60%; 2% is far below
# anything a seller would actually accept.
IMPLAUSIBLE_ASK_RATIO = 0.02

# The ratio floor only catches mismatches cheap *relative to the set*. It misses
# a sticker sheet for a ₪49 polybag, so the description gets a look too. These
# are the giveaways actually observed in the data:
#
#   "New LEGO Sticker Sheet for Set 5002145"     — an accessory, not the set
#   "New Black Wheel Rim Ø14.6 x 9.9"            — a single part; its price was
#                                                  even parsed out of the "14.6"
#                                                  in the dimensions
#
# PriceAnalyzer.BLACKLIST already rejects *incomplete sets* ("no minifigs",
# "build only"); this is the different question of whether the listing is a set
# at all. A heuristic, and a stopgap: the real fix is the BrickOwl scraper
# pinning its lookups to the Set item type, which is filed separately.
COMPONENT_MARKERS = (
    "sticker sheet", "sticker set", "instruction manual", "instructions for",
    "wheel rim", "minifigure head", "minifigure torso", "minifigure legs",
    "baseplate only", "replacement part", "single part", "spare part",
    # Nouns that are the *subject* of the listing rather than something a set
    # contains. "Statuette" caught the 90398pb trophies; "helmet" caught a
    # Green Goblin helmet listed under set 4851.
    "statuette", "helmet", "torso", "headgear", "keychain", "key chain",
    "magnet", "poster", "box only", "empty box", "manual only",
    "instructions only", "figure only", "minifig only",
    # "X from set N" is only ever said of a piece taken out of one. A whole
    # set is never "from" a set. This caught a Nick Fury figure listed under
    # 76354 that carried no catalogue id to give it away.
    "minifigure from set", "minifig from set", "figure from set",
    "minifigure from lego set", "from set no", "taken from set",
)
# Part names in these catalogues carry dimensions; set names never do.
DIMENSION_MARKERS = ("ø", " x 1.", " x 2.", " x 9.9")

# A minifigure's own catalogue id — sh1131, spd006, cty1837, col334. A listing
# for a *set* that quotes one of these is selling the figure, not the set:
# "LEGO - Minifigs - Super Heroes - sh1131 - Phil Coulson (76354)" was priced
# as though it were the whole Helicarrier.
MINIFIG_ID_IN_TEXT = re.compile(r"\b(?:sh|sw|cty|col|spd|hp|njo|tlm)\d{3,4}[a-z]?\b")


INSTRUCTIONS_ONLY = re.compile(
    r"instructions?\s*/|[-–]\s*instructions?\b|instructions?\s*only|"
    r"^\s*lego\s*®?\s*instructions?|instruction\s+book|manual\s*only|"
    r"booklet\s*only", re.I)
CLAIMS_WHOLE = re.compile(r"\bcomplete\b|\ball\s+minifig", re.I)


def looks_like_a_component(description, item_type="S"):
    """True when the listing describes a part or figure, not the item priced.

    Only meaningful for sources whose listings are free text — eBay searches
    anything, and BrickOwl matches numbers across item types. BrickLink pins
    its request to the item's own page, so its listings are that item; whether
    each one is the *whole* item is a separate question its offers endpoint
    answers with a completeness code, not something to be read out of prose.
    """
    text = (description or "").lower()
    if not text:
        return False               # no description is not evidence either way
    if any(m in text for m in COMPONENT_MARKERS):
        return True
    if any(m in text for m in DIMENSION_MARKERS):
        return True
    # A listing whose subject is the instruction booklet. "Complete with
    # instructions" is a whole set and must survive, so the giveaway is the
    # word appearing as the thing being sold — eBay's own category echo,
    # "76049 - Avengers Avenger - Instructions / Instruction" — with no claim
    # of completeness anywhere. Measured over all 16,739 described listings:
    # 11 rejected, every one an instruction sale, and the 5 that say
    # "complete" all kept.
    if INSTRUCTIONS_ONLY.search(text) and not CLAIMS_WHOLE.search(text):
        return True
    # Only when pricing a set: on a minifig's own page such an id is correct.
    return item_type == "S" and bool(MINIFIG_ID_IN_TEXT.search(text))


# A cheapest ask that no other seller comes near. BrickLink's price guide for
# set 76060 carried 60 asks with a median of ₪150, and the lowest was ₪33.63 —
# 22% of the median, and 41% below the next one up at ₪57.43. Nobody sells a
# ₪150 set for ₪33; it is a mis-filed part, a wrong currency, or a listing for
# something other than the set. That one row put 76060 top of the part-out
# leaderboard at a 424% margin.
#
# The test is isolation rather than cheapness. Where two sellers independently
# sit at ₪12 against a ₪67 median, that is a market — thin, but real, and
# exactly the bargain this app exists to surface. Where one sits alone at ₪26
# with the next at ₪96, it is an error. Same principle as the rule that a
# value not backed by completed sales needs more than one seller behind it.
LONE_ASK_VS_MEDIAN = 0.5        # must also be under half the median
LONE_ASK_VS_NEXT = 0.6          # ...and under 60% of the next cheapest
LISTING_GONE_DAYS = 14          # not seen for this long means no longer listed
LONE_ASK_MIN_SAMPLE = 5         # below this there is no median worth trusting


def drop_lone_lowball(listings):
    """`listings` sorted by price, minus any isolated cheapest asks.

    Applied repeatedly: two bad rows in a row are rare but not impossible, and
    dropping only the first would leave the second as the new "cheapest".
    Never empties the list — the last survivor stands whatever it looks like.
    """
    prices = sorted(l["price"] for l in listings)
    if len(prices) < LONE_ASK_MIN_SAMPLE:
        return listings
    cut = 0
    while len(prices) - cut >= LONE_ASK_MIN_SAMPLE:
        rest = prices[cut:]
        median = statistics.median(rest)
        if not (rest[0] < median * LONE_ASK_VS_MEDIAN
                and rest[0] < rest[1] * LONE_ASK_VS_NEXT):
            break
        cut += 1
    if not cut:
        return listings
    floor = prices[cut]
    return [l for l in listings if l["price"] >= floor]


SOURCES = ("bricklink", "ebay", "brickowl")

# These quote every seller in the visitor's own currency, so a shekel price
# from them says nothing about where the parcel starts. Reading it as "sold in
# Israel" priced a set in Poland as if it were on a shelf in Tel Aviv: of the
# 160,000 BrickLink offers scanned by September 2026, none was from Israel.
DISPLAY_CURRENCY_SOURCES = ("bricklink", "brickowl")


def is_import(source, currency, country=None):
    """Does this listing have to be shipped into Israel?

    The seller's country decides where it is known. Where it is not, only a
    marketplace that shows sellers' own currencies can suggest a domestic one.
    """
    if country:
        return country.upper() != "IL"
    return source in DISPLAY_CURRENCY_SOURCES or currency != "ILS"


# eBay and BrickOwl match a set number against anything that carries it, and
# plenty of part numbers are set numbers too: four 2x2 plates, part 10247, led
# the offers for the ₪824 Ferris Wheel. Read over every such listing scanned by
# September 2026, all but a handful under this share of the set's value were
# parts, figures or manuals; the genuine cheap ones began at 36%.
TEXT_SOURCE_FLOOR = 0.35
# Up to this share a listing that also names a part or a figure is one.
TEXT_SOURCE_DOUBT = 0.6
NAMES_A_PIECE = re.compile(
    r"\b(?:minifig(?:ure)?s?|slopes?|plates?|wedges?|bricks? modified|tyres?|"
    r"tires?|parts?|pieces|pcs|manual|instructions?)\b", re.I)


def _is_the_set(listing, ratio):
    """Could a free-text listing at `ratio` of the set's value be the set?"""
    if ratio < TEXT_SOURCE_FLOOR:
        return False
    text = listing.get("description") or ""
    return (ratio >= TEXT_SOURCE_DOUBT or bool(CLAIMS_WHOLE.search(text))
            or not NAMES_A_PIECE.search(text))


def can_order(source):
    """Will this marketplace sell to the owner at all?"""
    from ..config import get_config

    return source not in get_config().cannot_order_from


def _clean_listings(conn, item_id, source, condition, item_type, value_ils=None,
                    as_of=None):
    """(snapshot row, listings) for one source: the whole-item listings in the
    latest scan, with pieces of the item and lone mispriced asks removed.

    With `value_ils`, listings too cheap to be the item go as well — before
    the cheapest is picked, so a junk row does not hide the real one behind it.
    """
    from .. import db as dbq
    from ..currency import convert

    # BrickLink's offers carry a completeness code per lot; its price
    # guide does not, and reports a listing for one minifigure's backpack
    # beside one for the whole set. Prefer the offers where a scan has
    # stored them, and fall back to the guide where it has not.
    row = None
    if source == "bricklink":
        row = dbq.latest_snapshot(conn, item_id, source, condition,
                                  kind="offers", as_of=as_of)
    if not row:
        row = dbq.latest_snapshot(conn, item_id, source, condition,
                                  kind="stock", as_of=as_of)
    if not row or not row["raw_json"]:
        return None, []
    try:
        listings = json.loads(row["raw_json"])
    except json.JSONDecodeError:
        return None, []
    clean = [l for l in listings
             if l.get("price", 0) > 0
             # Absent means the source cannot say, which is how every row
             # that predates the offers endpoint reads; only an explicit
             # False is a listing known to be a piece of the item.
             and l.get("complete", True)
             and not looks_like_a_component(l.get("description"), item_type)]
    if value_ils:
        try:
            rate = convert(conn, 1.0, row["currency"], "ILS")
        except ValueError:
            return None, []
        clean = [l for l in clean if plausible(l["price"] * rate, value_ils)]
        if source != "bricklink" and item_type == "S":
            clean = [l for l in clean
                     if _is_the_set(l, l["price"] * rate / value_ils)]
    return row, drop_lone_lowball(clean)


def going_rate(conn, item_id, condition, item_type=None, value_ils=None,
               as_of=None):
    """What BrickLink sellers ask for the whole item right now, in ILS.

    Returns {"price", "count", "as_of"} or None. The price is the median of
    the cheapest half: a buyer takes one of those, while the dear half can sit
    unsold for years. One listing is one seller's opinion, so it takes two.
    """
    from ..currency import convert
    from ..importer import item_type_for

    row, clean = _clean_listings(conn, item_id, "bricklink", condition,
                                 item_type or item_type_for(item_id),
                                 value_ils, as_of)
    if len(clean) < 2:
        return None
    # A scan that finds none in this condition writes no row, which leaves the
    # previous listings looking current. The other condition dates the scan.
    newest = conn.execute(
        """SELECT MAX(scraped_at) FROM price_snapshots
           WHERE item_id=? AND source='bricklink' AND kind IN ('offers', 'stock')
             AND scraped_at <= ?""", (item_id, as_of or "9999-12-31")).fetchone()[0]
    try:
        gone = (datetime.fromisoformat(newest)
                - datetime.fromisoformat(row["scraped_at"])
                > timedelta(days=LISTING_GONE_DAYS))
    except (TypeError, ValueError):
        gone = False
    if gone:
        return None
    prices = sorted(l["price"] for l in clean)
    price = statistics.median(prices[:max(1, len(prices) // 2)])
    try:
        price = convert(conn, price, row["currency"], "ILS")
    except ValueError:
        return None
    return {"price": price, "count": len(prices), "as_of": row["scraped_at"]}


def _offer(conn, source, row, listing, item_type):
    country = listing.get("country") or None
    imported = is_import(source, row["currency"], country)
    try:
        landed, _ = landed_cost(conn, listing["price"], row["currency"], "ILS",
                                imported=imported, item_type=item_type)
    except ValueError:
        landed = None
    return {"source": source, "price": listing["price"],
            "currency": row["currency"], "country": country,
            "imported": imported, "landed_ils": landed,
            "orderable": can_order(source),
            "description": (listing.get("description") or "")[:110],
            "scraped_at": row["scraped_at"]}


def cheapest_stock(conn, item_id, condition="new", item_type=None,
                   value_ils=None):
    """{source: offer} — the cheapest whole-item listing per marketplace, by
    what it costs delivered, from the latest scan's retained raw listings.

    Includes marketplaces that will not sell to the owner, marked
    `orderable: False`; anything recommending a purchase must skip those.
    """
    from ..importer import item_type_for

    item_type = item_type or item_type_for(item_id)
    out = {}
    for source in SOURCES:
        row, clean = _clean_listings(conn, item_id, source, condition,
                                     item_type, value_ils)
        if not clean:
            continue
        # Only a domestic seller can beat the lowest sticker price once
        # delivered, so two candidates cover every case.
        home = [l for l in clean
                if not is_import(source, row["currency"], l.get("country"))]
        picks = [min(group, key=lambda l: l["price"])
                 for group in (clean, home) if group]
        offers = [_offer(conn, source, row, l, item_type) for l in picks]
        out[source] = min(offers, key=lambda o: o["landed_ils"]
                          if o["landed_ils"] is not None else float("inf"))
    return out


def all_offers(conn, item_id, condition="new", value_ils=None, item_type=None,
               per_source=8):
    """Every marketplace's cheapest listings in one list, cheapest delivered
    first, plus how many usable listings each marketplace had.

    `value_ils` screens out listings too cheap to be the item, as
    believable_offers does; without a value there is nothing to screen against.
    """
    from ..importer import item_type_for

    item_type = item_type or item_type_for(item_id)
    offers, counts = [], {}
    for source in SOURCES:
        row, clean = _clean_listings(conn, item_id, source, condition,
                                     item_type, value_ils)
        if not clean:
            continue
        counts[source] = len(clean)
        clean.sort(key=lambda l: l["price"])
        keep = clean[:per_source]
        # Never let the cut hide a seller in Israel: it is the one that can
        # win on delivery while losing on sticker price.
        keep += [l for l in clean[per_source:]
                 if not is_import(source, row["currency"], l.get("country"))]
        offers += [_offer(conn, source, row, l, item_type) for l in keep]
    offers = [o for o in offers if o["landed_ils"] is not None]
    offers.sort(key=lambda o: o["landed_ils"])
    return offers, counts


def plausible(ask, value):
    """Is this ask believable as the same item the value describes?"""
    if not value or value <= 0 or not ask or ask <= 0:
        return False
    return ask >= value * IMPLAUSIBLE_ASK_RATIO


def believable_offers(conn, item_id, value_ils, condition="new",
                      item_type=None):
    """What could actually be bought: cheapest_stock from marketplaces that
    sell to the owner, minus listings too cheap to be the item in question.
    Nothing without a value, which is the yardstick for believing an ask."""
    if not value_ils or value_ils <= 0:
        return {}
    return {s: o for s, o in cheapest_stock(conn, item_id, condition, item_type,
                                            value_ils).items() if o["orderable"]}


def import_vat(conn, price, currency):
    """VAT due on arrival, in `currency`. Nothing up to the exemption, and on
    the full value above it, not just the excess."""
    from ..config import get_config
    from ..currency import convert

    cfg = get_config()
    if convert(conn, price, currency, "USD") <= cfg.import_vat_exempt_usd:
        return 0.0
    return price * cfg.import_vat_pct / 100.0


def shipping_usd(item_type="S"):
    from ..config import get_config

    cfg = get_config()
    return (cfg.import_shipping_fig_usd if item_type == "M"
            else cfg.import_shipping_usd)


def landed_cost(conn, price, currency, to_ccy="ILS", imported=None,
                item_type="S"):
    """(total, import extra): what a listing really costs delivered, in `to_ccy`.

    VAT applies on arrival and something has to pay for shipping. A domestic
    listing is just its price. Pass `imported` from the offer: without it a
    foreign currency is the only sign of an import there is to go on.
    """
    from ..currency import convert

    base = convert(conn, price, currency, to_ccy)
    if imported is None:
        imported = currency != "ILS"
    if not imported:
        return base, 0.0
    vat = convert(conn, import_vat(conn, price, currency), currency, to_ccy)
    shipping = convert(conn, shipping_usd(item_type), "USD", to_ccy)
    return base + vat + shipping, vat + shipping
