"""Sold prices from BrickLink's official API, looked up live and never kept.

  python -m brickonomy.bricklink_api            # save the four codes, test them
  python -m brickonomy.bricklink_api 75192      # look one set up

For a registered BrickLink seller, in the app on their own computer. The API
terms (https://www.bricklink.com/v3/terms_of_use_api.page) allow item content
to be shown for six hours and stored only as long as the service needs, so an
answer lives in this process's memory for an hour and goes nowhere else: not
into the database, the price history, the logs or the exported site.

The codes sit in the home folder, outside this repository, which is public.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

API = "https://api.bricklink.com/api/store/v1"
PATH_ENV = "BRICKONOMY_BRICKLINK_KEYS"
# As BrickLink labels them.
LABELS = {"consumer_key": "ConsumerKey", "consumer_secret": "ConsumerSecret",
          "token": "TokenValue", "token_secret": "TokenSecret"}
CODES = ("consumer_key", "consumer_secret", "token", "token_secret")
KEEP_SECONDS = 3600             # well inside the six hours the terms allow
NOTICE = ("The term 'BrickLink' is a trademark of the LEGO Group BrickLink. This "
          "application uses the BrickLink API but is not endorsed or certified by "
          "LEGO BrickLink, Inc.")

_memory = {}                    # {(type, no, condition, currency): (when, answer)}


class ApiError(Exception):
    """Worth showing to the person; never contains a code."""


def keys_path():
    return Path(os.environ.get(PATH_ENV)
                or Path.home() / ".brickonomy" / "bricklink_api.json")


def load_keys():
    """The four codes, or None when they were not saved."""
    try:
        data = json.loads(keys_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not all(data.get(c) for c in CODES):
        return None
    return {c: str(data[c]) for c in CODES}


def save_keys(keys):
    path = keys_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({c: keys[c] for c in CODES}, f)
    return path


def _enc(text):
    return quote(str(text), safe="-._~")


def auth_header(url, params, keys, nonce=None, timestamp=None):
    """OAuth 1.0a, HMAC-SHA1 (RFC 5849), for a GET request."""
    oauth = {
        "oauth_consumer_key": keys["consumer_key"],
        "oauth_token": keys["token"],
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(timestamp or int(time.time())),
        "oauth_nonce": nonce or secrets.token_hex(16),
        "oauth_version": "1.0",
    }
    pairs = sorted((_enc(k), _enc(v)) for k, v in {**params, **oauth}.items())
    base = "&".join(("GET", _enc(url), _enc("&".join(f"{k}={v}" for k, v in pairs))))
    secret = f"{_enc(keys['consumer_secret'])}&{_enc(keys['token_secret'])}"
    oauth["oauth_signature"] = base64.b64encode(
        hmac.new(secret.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return "OAuth " + ", ".join(f'{k}="{_enc(v)}"' for k, v in oauth.items())


def _get(path, params, keys):
    url = f"{API}{path}"
    try:
        r = requests.get(url, params=params, timeout=20,
                         headers={"Authorization": auth_header(url, params, keys)})
        body = r.json()
    except requests.RequestException as exc:
        raise ApiError(f"BrickLink did not answer ({type(exc).__name__})") from None
    except ValueError:
        raise ApiError(f"BrickLink sent an unreadable answer (HTTP {r.status_code})") from None
    # The HTTP status can be 200 while the envelope carries the real one.
    meta = body.get("meta") if isinstance(body, dict) else None
    code = (meta or {}).get("code") or r.status_code
    if code in (401, 403):
        raise ApiError("BrickLink refused the codes. Either one was copied wrong, or "
                       "your internet address changed since you registered it")
    if code == 404:
        raise ApiError("BrickLink does not list this item")
    if code != 200 or not isinstance(body.get("data"), dict):
        raise ApiError(f"BrickLink answered with error {code}")
    return body["data"]


def _num(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def sold(item_id, item_type, condition, currency, keys):
    """Six months of sales for one condition, or None where nothing sold."""
    kind = "MINIFIG" if item_type == "M" else "SET"
    no = item_id if kind == "MINIFIG" or "-" in item_id else f"{item_id}-1"
    slot = (kind, no, condition, currency)
    now = time.monotonic()
    # Requests run side by side, so another one may be tidying up as well.
    for old in [k for k, (at, _) in list(_memory.items()) if now - at > KEEP_SECONDS]:
        _memory.pop(old, None)
    known = _memory.get(slot)
    if known:
        return known[1]
    data = _get(f"/items/{kind}/{quote(no, safe='')}/price",
                {"guide_type": "sold", "new_or_used": "N" if condition == "new" else "U",
                 "currency_code": currency}, keys)
    average = _num(data.get("qty_avg_price")) or _num(data.get("avg_price"))
    answer = None
    if average > 0:
        answer = {"average": round(average, 2),
                  "low": round(_num(data.get("min_price")), 2),
                  "high": round(_num(data.get("max_price")), 2),
                  "sales": int(_num(data.get("unit_quantity"))),
                  "units": int(_num(data.get("total_quantity"))),
                  "currency": data.get("currency_code") or currency,
                  "at": datetime.now().isoformat(timespec="minutes")}
    _memory[slot] = (now, answer)
    return answer


def _ask_for_keys():
    print("\nCopy the four codes from BrickLink's API page, one at a time.\n"
          "Paste with a right-click, then press Enter.\n")
    keys = {}
    for code in CODES:
        while not keys.get(code):
            keys[code] = input(f"  {LABELS[code]}: ").strip()
    # They were typed in the clear; do not leave them on the screen.
    os.system("cls" if os.name == "nt" else "clear")
    return keys


def main():
    ap = argparse.ArgumentParser(description="BrickLink API codes and a live lookup")
    ap.add_argument("item", nargs="?", help="set number to look up")
    item = ap.parse_args().item
    keys = load_keys()
    if not item:
        keys = _ask_for_keys()
    if not keys:
        raise SystemExit("No codes saved yet. Run this without a set number first.")
    try:
        answer = sold(item or "75192", "S", "new", "ILS", keys)
    except ApiError as exc:
        raise SystemExit(f"{exc}.\nNothing was saved." if not item else f"{exc}.")
    if not item:
        print(f"It works. Saved in {save_keys(keys)}")
        print("Restart the site if it is open.")
        return
    print(answer or "No sales in the last six months.")


if __name__ == "__main__":
    main()
