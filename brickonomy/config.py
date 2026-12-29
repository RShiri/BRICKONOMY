"""Central configuration.

Values come from, in increasing priority:
  1. dataclass defaults below
  2. brickonomy/config.json (optional, see config.example.json)
  3. BRICKONOMY_* environment variables
"""
import base64
import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

from .compat import REPO_ROOT

CONFIG_JSON = Path(__file__).resolve().parent / "config.json"

SUPPORTED_CURRENCIES = ("ILS", "USD", "EUR", "GBP")


@dataclass
class Config:
    display_currency: str = "ILS"
    db_path: str = str(REPO_ROOT / "brickonomy.db")
    legacy_db_path: str = str(REPO_ROOT / "bricklink_data.db")
    # The CSV a bare `python -m brickonomy.importer` reads. The file in the
    # repo root is an old BrickEconomy export with no Paid column, so running
    # the importer against it exercised the legacy path and never the current
    # one. Point it at your own export instead.
    portfolio_csv: str = str(REPO_ROOT / "portfolio.csv")
    scrape_ttl_days: float = 3.0
    # Opening a set page queues a scan when its newest snapshot is older than
    # this (or it has none at all). 0 disables the behaviour entirely.
    auto_scan_on_view_days: float = 30.0
    request_delay_range: list = field(default_factory=lambda: [2.0, 5.0])
    sources_enabled: list = field(default_factory=lambda: ["bricklink", "ebay", "brickowl"])
    scrape_engine: str = "selenium"   # or "playwright" (pip install playwright)
    # Chrome profile used for eBay. Signing in there (python -m
    # brickonomy.ebay_login) unlocks eBay's sold/completed search, which is
    # closed to anonymous clients. "" disables it and keeps eBay asks-only.
    ebay_profile_dir: str = str(REPO_ROOT / ".chrome-ebay")
    # Once eBay sold data is available, price eBay from sold listings alone
    # instead of PriceAnalyzer's 70/30 sold-and-asks blend. eBay asks are
    # aspirational; its sales are the honest number.
    ebay_price_from_sold_only: bool = True
    # Publish the portfolio — holdings, what was paid, the collection total —
    # in the clear on the exported site. Off by default because that site is
    # usually public; see brickonomy/lockbox.py for the encrypted alternative.
    portfolio_public: bool = False
    # Supabase project that holds the private online portfolio (cloud.py).
    # Both values are public by design: use the publishable (anon) key here,
    # never the secret or service_role one. Empty turns the feature off.
    supabase_url: str = ""
    supabase_key: str = ""
    # Importing to Israel: VAT charged on arrival, plus a flat shipping
    # allowance. The shipping figure is a starting point the set page lets you
    # change per item — courier rates vary far more than the tax does.
    import_vat_pct: float = 18.0
    import_shipping_usd: float = 25.0
    # A minifigure travels in a padded envelope, not a parcel. Also a starting
    # point, not a quote.
    import_shipping_fig_usd: float = 8.0
    # Goods worth up to this much enter Israel free of VAT. It was briefly $150
    # and then $130; the Knesset revoked that on 2026-06-01, back to $75.
    import_vat_exempt_usd: float = 75.0
    # Marketplaces that price an item but will not sell to the owner. BrickLink
    # closed its marketplace to buyers in Israel on 2026-01-31. Their listings
    # stay visible as a reference and never count as something to buy. Empty
    # this if you order through an address abroad.
    cannot_order_from: list = field(default_factory=lambda: ["bricklink"])
    rates_ttl_hours: float = 24.0
    fixture_mode: bool = False
    fixtures_dir: str = str(Path(__file__).resolve().parent / "tests" / "fixtures")

    def validate(self):
        if self.display_currency not in SUPPORTED_CURRENCIES:
            raise ValueError(
                f"display_currency must be one of {SUPPORTED_CURRENCIES}, got {self.display_currency!r}"
            )
        if self.supabase_key.startswith("sb_secret_") or _is_service_key(self.supabase_key):
            raise ValueError("supabase_key is a secret key. It would be published "
                             "with the site; use the publishable (anon) key.")
        if self.supabase_url and not self.supabase_url.startswith("https://"):
            raise ValueError("supabase_url must start with https://")
        return self


def _is_service_key(key: str) -> bool:
    """A legacy key is a JWT that names its own role."""
    try:
        body = key.split(".")[1]
        role = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))["role"]
        return role != "anon"
    except (IndexError, KeyError, TypeError, ValueError):
        return False


def _coerce(value: str, target_type):
    if target_type is bool:
        return value.strip().lower() in ("1", "true", "yes", "on")
    if target_type is float:
        return float(value)
    if target_type is list:
        return [x.strip() for x in value.split(",") if x.strip()]
    return value


def load_config() -> Config:
    cfg = Config()

    if CONFIG_JSON.exists():
        data = json.loads(CONFIG_JSON.read_text())
        for f in fields(Config):
            if f.name in data:
                setattr(cfg, f.name, data[f.name])

    for f in fields(Config):
        env_key = f"BRICKONOMY_{f.name.upper()}"
        if env_key in os.environ:
            target = type(getattr(cfg, f.name))
            setattr(cfg, f.name, _coerce(os.environ[env_key], target))

    return cfg.validate()


_config = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = load_config()
    return _config
