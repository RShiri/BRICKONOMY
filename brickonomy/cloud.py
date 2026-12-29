"""Send the portfolio to private storage, so its owner can see it online.

  python -m brickonomy.cloud          # update the online copy

The published site is static and public, so the collection cannot live in it.
It goes to a Supabase project instead (supabase/portfolio.sql): the owner signs
in to read it, and may open a link that shows a guest version. The guest
version is made here and leaves out what was paid, when, the notes and the
wishlist, so those are not merely hidden from guests; they are never sent.

The project address and its publishable key are in config.json and are public
by design. The sign-in is not: only a refresh token is kept, in a git-ignored
file, and never the password.
"""
import json
import os
import sys
from datetime import datetime, timezone

import requests

from . import db as dbq
from .compat import REPO_ROOT
from .config import get_config

SESSION_FILE = REPO_ROOT / "cloud_session.json"
TIMEOUT = 20


class CloudError(Exception):
    """Something the owner can act on, worded for them."""


def configured() -> bool:
    cfg = get_config()
    return bool(cfg.supabase_url and cfg.supabase_key)


def _call(method, path, token=None, **kw):
    cfg = get_config()
    headers = {"apikey": cfg.supabase_key, **kw.pop("headers", {})}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        return requests.request(method, cfg.supabase_url.rstrip("/") + path,
                                headers=headers, timeout=TIMEOUT, **kw)
    except requests.RequestException as exc:
        raise CloudError("Could not reach the online storage. If the project "
                         "was paused, resume it in Supabase.") from exc


def _save_session(data):
    # Written whole and then moved: the old refresh token is already spent, so
    # a half-written file would mean signing in again.
    tmp = SESSION_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, SESSION_FILE)


def session():
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sign_in(email, password):
    r = _call("POST", "/auth/v1/token?grant_type=password",
              json={"email": email, "password": password})
    if r.status_code != 200:
        raise CloudError("Sign-in failed. Check the email and password.")
    _save_session({"refresh_token": r.json()["refresh_token"], "email": email,
                   "synced_at": None})


def sign_out():
    SESSION_FILE.unlink(missing_ok=True)


def _access_token():
    s = session()
    if not s:
        raise CloudError("Not signed in to the online portfolio.")
    r = _call("POST", "/auth/v1/token?grant_type=refresh_token",
              json={"refresh_token": s["refresh_token"]})
    if r.status_code in (400, 401, 403):
        sign_out()
        raise CloudError("The online sign-in expired. Sign in again.")
    if r.status_code != 200:
        raise CloudError(f"The online storage answered {r.status_code}. Try again later.")
    body = r.json()
    _save_session({**s, "refresh_token": body["refresh_token"]})
    return body["access_token"]


OWNER_ONLY = ("paid", "gain", "date", "notes")


def payloads(conn, ccy=None):
    """(full, shared) versions of the collection, as plain data."""
    from .analytics.valuation import current_value
    from .web.app import disp

    ccy = ccy or get_config().display_currency
    items = []
    for r in dbq.get_portfolio(conn):
        condition = "used" if (r["condition"] or "new") == "used" else "new"
        value = disp(conn, current_value(conn, r["item_id"], condition)[0], "ILS", ccy)
        paid = disp(conn, r["purchase_price"], r["purchase_currency"] or "USD", ccy) \
            if r["purchase_price"] else None
        items.append({
            "id": r["item_id"], "type": r["item_type"], "name": r["name"],
            "theme": r["theme"], "year": r["year"], "qty": r["owned"],
            "condition": condition, "value": round(value, 2) if value else None,
            "paid": round(paid, 2) if paid else None,
            "gain": round((value - paid) / paid * 100, 1) if value and paid else None,
            "date": r["purchase_date"], "notes": r["notes"]})
    items.sort(key=lambda i: (i["value"] or 0) * i["qty"], reverse=True)
    wanted = [{"id": r["item_id"], "type": r["item_type"], "name": r["name"],
               "qty": r["wanted"]} for r in conn.execute(
        """SELECT p.item_id, p.wanted, i.name, i.item_type FROM portfolio p
           JOIN items i ON i.item_id = p.item_id WHERE p.wanted > 0
           ORDER BY p.item_id""")]
    base = {"currency": ccy, "as_of": datetime.now(timezone.utc).date().isoformat()}
    return ({**base, "items": items, "wanted": wanted},
            {**base, "items": [{k: v for k, v in i.items() if k not in OWNER_ONLY}
                               for i in items]})


def push(conn):
    """Replace the online copy with what is here now. Returns the item count."""
    full, shared = payloads(conn)
    token = _access_token()
    r = _call("POST", "/rest/v1/portfolios?on_conflict=user_id", token,
              headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
              json={"full_data": full, "shared_data": shared,
                    "updated_at": datetime.now(timezone.utc).isoformat()})
    if r.status_code == 404:
        raise CloudError("The online storage has no portfolio table yet. Run "
                         "supabase/portfolio.sql in the Supabase SQL editor.")
    if not r.ok:
        raise CloudError(f"The online storage refused the update ({r.status_code}).")
    _save_session({**session(), "synced_at": datetime.now().isoformat(timespec="minutes")})
    return len(full["items"])


def main():
    # Runs after every nightly scan, on computers that never set this up too.
    if not configured() or not session():
        print("[cloud] online portfolio is not set up, nothing to update")
        return 0
    conn = dbq.connect()
    try:
        print(f"[cloud] online portfolio updated, {push(conn)} items")
        return 0
    except CloudError as exc:
        print(f"[cloud] {exc}")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
