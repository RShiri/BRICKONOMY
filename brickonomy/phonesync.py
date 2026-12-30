"""The collection and the wishlist, changed on the phone as well as here.

The online portfolio is a static page, so what is changed on the phone has to
be kept somewhere both sides can write to. That is one encrypted file,
list.json, in a GitHub repository of its own. The key for it is limited to that
repository, so it cannot change the site.

The phone gets the access key from the locked page, inside the part only the
password opens (share.build). Guests never get it.

The database remembers what each item looked like after the last sync. Whatever
differs from that on one side is a change made there, field by field. An item
removed on one side and changed on the other stays. If the file is gone there
is nothing to compare with, so nothing is removed here because of it.

If the collection is open to everyone, what visitors may see is kept next to it
as it is, in open.json, by whoever makes a change. The page shows that file, so
an edit is seen without publishing the site again. That takes a public
repository; list.json is as unreadable there as the locked file on the site.
"""
import base64
import json
import re
import secrets
import threading
from datetime import datetime, timezone

import requests

from . import db as dbq
from . import lockbox, share
from .compat import REPO_ROOT
from .config import SUPPORTED_CURRENCIES
from .importer import iso_date, item_type_for
from .share import ShareError

API = "https://api.github.com"
FILE = "list.json"
OPEN_FILE = "open.json"
LOG_FILE = REPO_ROOT / "logs" / "phone-changes.jsonl"
REPO_NAME = "bricko-list"
KINDS = ("items", "own")                       # wanted, owned
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{1,24}")
_LOCK = threading.Lock()


class _Conflict(Exception):
    """Someone else saved in between."""


def repo():
    """owner/name of the repository the lists are kept in."""
    site = share._repo()
    return f"{site.split('/')[0]}/{REPO_NAME}" if site else None


def connected() -> bool:
    return bool(share.state().get("list_token"))


def new_repo_url():
    owner, name = repo().split("/")
    return f"https://github.com/new?owner={owner}&name={name}&visibility=public"


def new_key_url():
    return ("https://github.com/settings/personal-access-tokens/new?name=BRICKO+list"
            f"&target_name={repo().split('/')[0]}&expires_in=366&contents=write")


def access():
    """What the phone needs to read and save the list. Owner only."""
    s = share.state()
    return {"repo": s["list_repo"], "token": s["list_token"], "key": s["list_key"],
            "open": bool(live_url())} if s.get("list_token") else None


def live_url():
    """Where visitors read the open collection, or None if they cannot."""
    s = share.state()
    return f"https://raw.githubusercontent.com/{s['list_repo']}/HEAD/{OPEN_FILE}" \
        if s.get("list_token") and s.get("list_public") and s.get("open") else None


# ── GitHub ─────────────────────────────────────────────────────────────────
def _call(method, path, token, **kw):
    try:
        r = requests.request(method, f"{API}/repos/{path}", timeout=20, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "User-Agent": "brickonomy", "Cache-Control": "no-cache"}, **kw)
    except requests.RequestException as exc:
        # Not chained: the exception text can carry the request's headers.
        raise ShareError(f"Could not reach GitHub ({type(exc).__name__}).") from None
    if r.status_code == 401:
        raise ShareError("The key for the list no longer works. Make a new one and paste it here.")
    if r.status_code in (409, 422) and method == "PUT":
        raise _Conflict
    if r.status_code == 404 and method == "GET":
        return None
    if not r.ok:
        raise ShareError(f"GitHub refused the list ({r.status_code}). Check that the key may "
                         "read and write Contents.")
    return r.json()


def _read(s):
    """The shared file as {"items": wanted, "own": owned}, and its version."""
    found = _call("GET", f"{s['list_repo']}/contents/{FILE}", s["list_token"])
    if found is None:
        return {}, None
    try:
        raw = found["content"]
        if not raw:                            # GitHub leaves it out above 1 MB
            raw = _call("GET", f"{s['list_repo']}/git/blobs/{found['sha']}", s["list_token"])["content"]
        doc = lockbox.unseal(json.loads(base64.b64decode(raw)), base64.b64decode(s["list_key"]))
        return {k: {i: e for i, e in doc[k].items() if ID_RE.fullmatch(i) and isinstance(e, dict)}
                for k in KINDS if k in doc}, found["sha"]
    except ShareError:
        raise
    except Exception:
        raise ShareError(f"The file on GitHub was locked by another copy of the app. Delete {FILE} "
                         f"from {s['list_repo']} and connect again to start from this computer's list.") from None


def _write(s, doc, sha):
    blob = lockbox.seal(doc, base64.b64decode(s["list_key"]))
    body = {"message": "Update the list", "content": lockbox.b64(json.dumps(blob).encode())}
    _call("PUT", f"{s['list_repo']}/contents/{FILE}", s["list_token"],
          json={**body, "sha": sha} if sha else body)


def connect(token: str):
    """Keep the key once it is known to read and write the repository."""
    token = token.strip()
    if not share.state().get("key"):
        raise ShareError("Choose a password for the online page first.")
    if not token.startswith("github_pat_"):
        raise ShareError("That is not a fine-grained GitHub key. It starts with github_pat_.")
    found = _call("GET", repo(), token)
    if found is None:
        raise ShareError(f"The key cannot open {repo()}. Create the repository, and choose it under "
                         "Only select repositories when making the key.")
    s = share.state()
    trial = {"list_token": token, "list_repo": repo(),
             "list_key": s.get("list_key") or lockbox.b64(secrets.token_bytes(32))}
    doc, sha = _read(trial)
    try:
        _write(trial, doc, sha)              # proves that it may write as well
    except _Conflict:
        raise ShareError("The list was being saved elsewhere. Try again.") from None
    share._save(**trial, list_public=not found.get("private"), pending=True)


def show_open(conn):
    """Bring what visitors see up to date with the database."""
    s = share.state()
    if not s.get("list_token"):
        return
    with _LOCK:
        found = _call("GET", s["list_repo"], s["list_token"]) or {}
        public = not found.get("private", True)
        if public != bool(s.get("list_public")):       # changed on GitHub since
            share._save(list_public=public, pending=True)
        if not public:
            return
        path = f"{s['list_repo']}/contents/{OPEN_FILE}"
        now = share.open_view(conn) if s.get("open") else None
        for _ in range(4):
            was = _call("GET", path, s["list_token"])
            try:
                old = json.loads(base64.b64decode(was["content"])) if was else None
            except ValueError:
                old = {}

            def same(d):
                return d and {k: v for k, v in d.items() if k not in ("at", "as_of")}
            if same(old) == same(now):
                return
            body = {"message": "Update the open collection",
                    "content": lockbox.b64(json.dumps(now, separators=(",", ":")).encode())}
            try:
                _call("PUT", path, s["list_token"], json={**body, "sha": was["sha"]} if was else body)
                return
            except _Conflict:
                continue
        raise ShareError("The open collection kept changing while it was being saved. Try again.")


def disconnect():
    share._save(list_token=None, pending=True)


# ── keeping both sides the same ────────────────────────────────────────────
def _text(value, limit):
    return " ".join(str(value or "").split())[:limit] or None


def _clean(kind, entry):
    """The fields that are kept the same, in one form, whoever wrote them."""
    if entry is None:
        return None
    try:
        qty = min(999, max(1, int(entry.get("qty") or 1)))
    except (TypeError, ValueError, OverflowError):
        qty = 1
    out = {"qty": qty, "note": _text(entry.get("note"), 300)}
    if kind == "own":
        paid = entry.get("paid")
        good = isinstance(paid, (int, float)) and not isinstance(paid, bool) and 0 <= paid < 1e7
        ccy = entry.get("ccy")
        out.update(condition="used" if entry.get("condition") == "used" else "new",
                   # One field: an amount means nothing without its currency.
                   paid=[paid, ccy if ccy in SUPPORTED_CURRENCIES else "USD"] if good else None,
                   date=iso_date(_text(entry.get("date"), 20)))
    return out


def _settle(local, remote, seen):
    """What both sides should have, from what each has now."""
    if local == seen:
        return remote
    if remote == seen:
        return local
    if local is None or remote is None:
        return local or remote
    seen = seen or {}
    out = {f: remote[f] if f in seen and local[f] == seen[f] else local[f] for f in local}
    if "qty" not in seen or seen["qty"] not in (local["qty"], remote["qty"]):
        out["qty"] = max(local["qty"], remote["qty"])
    for f in local:                            # known on one side only
        if out[f] is None and not seen.get(f):
            out[f] = remote[f]
    return out


def _local(conn, kind, seen):
    """{id: (fields, what it is)} for everything here."""
    column = "owned" if kind == "own" else "wanted"
    rows = conn.execute(f"""SELECT p.*, i.name, i.theme, i.year, i.item_type
        FROM portfolio p JOIN items i ON i.item_id = p.item_id WHERE p.{column} > 0""")
    out = {}
    for r in rows:
        iid = r["item_id"]
        if not ID_RE.fullmatch(iid):
            continue
        out[iid] = _clean(kind, {
            "qty": r[column], "condition": r["condition"], "paid": r["purchase_price"],
            "ccy": r["purchase_currency"] or "USD", "date": r["purchase_date"],
            # The note of a wanted item is written on the phone, and only kept here.
            "note": r["notes"] if kind == "own" else (seen.get(iid) or {}).get("note")}), {
            "name": r["name"], "theme": r["theme"], "year": r["year"], "type": r["item_type"]}
    return out


def _seen(conn, kind):
    return {r["item_id"]: json.loads(r["seen"]) for r in conn.execute(
        "SELECT item_id, seen FROM phone_sync WHERE kind = ? AND seen IS NOT NULL", (kind,))}


def sync(conn) -> bool:
    """Bring the database and the shared file together. True if anything on
    this computer changed."""
    with _LOCK:
        s = share.state()
        if not s.get("list_token"):
            return False
        for _ in range(4):
            doc, sha = _read(s)
            new, plans = {}, []
            for kind in KINDS:
                remote = doc.get(kind, {})
                seen = _seen(conn, kind)
                local = _local(conn, kind, seen)
                base = seen if kind in doc else {}
                out = {}
                for iid in {*remote, *local, *seen}:
                    mine = local[iid][0] if iid in local else None
                    want = _settle(mine, _clean(kind, remote.get(iid)), base.get(iid))
                    if want:
                        paid = want.get("paid")
                        out[iid] = {
                            "added": datetime.now(timezone.utc).date().isoformat(),
                            **(local[iid][1] if iid in local else {}), **remote.get(iid, {}), **want,
                            **({"paid": paid[0] if paid else None, "ccy": paid[1] if paid else None}
                               if kind == "own" else {})}
                    plans.append((kind, iid, mine, want, remote.get(iid) or {}))
                new[kind] = out
            if new != doc:
                try:
                    _write(s, new, sha)
                except _Conflict:
                    continue
            return _store(conn, plans)
        raise ShareError("The list kept changing while it was being saved. Try again.")


def _store(conn, plans):
    changed = False
    for kind, iid, had, want, entry in plans:
        if want != had:
            now = _local(conn, kind, _seen(conn, kind)).get(iid)
            # Changed here since it was read: leave it, the next sync sees it.
            if (now[0] if now else None) == had:
                changed = True
                _apply(conn, kind, iid, had, want, entry)
        conn.execute("""INSERT INTO phone_sync (kind, item_id, seen) VALUES (?, ?, ?)
                        ON CONFLICT(kind, item_id) DO UPDATE SET seen = excluded.seen""",
                     (kind, iid, json.dumps(want) if want else None))
    conn.execute("DELETE FROM phone_sync WHERE seen IS NULL AND custom = 0")
    conn.commit()
    return changed


def _apply(conn, kind, iid, had, want, entry):
    if want and dbq.get_item(conn, iid) is None:
        year = str(entry.get("year") or "")
        dbq.upsert_item(conn, iid, name=_text(entry.get("name"), 120),
                        item_type="M" if entry.get("type") == "M" else item_type_for(iid),
                        theme=_text(entry.get("theme"), 60),
                        year=int(year) if re.fullmatch(r"\d{4}", year) else None)
        # Not from the catalog: publicdb keeps it out of the public copy.
        conn.execute("INSERT OR REPLACE INTO phone_sync (kind, item_id, custom) VALUES (?, ?, 1)", (kind, iid))
    held = dbq.get_holding(conn, iid)
    if kind == "items":
        if held:
            dbq.update_holding(conn, iid, wanted=want["qty"] if want else 0)
        elif want:
            dbq.upsert_portfolio(conn, iid, owned=0, wanted=want["qty"])
        return
    _log(iid, held, want)
    # Only what differs is written, so the rest stays exactly as it was typed.
    cols = {"owned": 0, "purchase_price": None, "purchase_date": None, "notes": None}
    if want:
        cols = {}
        for field, column in (("qty", "owned"), ("condition", "condition"),
                              ("date", "purchase_date"), ("note", "notes")):
            if not had or want[field] != had[field]:
                cols[column] = want[field]
        if not had or want["paid"] != had["paid"]:
            cols["purchase_price"], cols["purchase_currency"] = want["paid"] or (None, "USD")
        if not held:
            dbq.upsert_portfolio(conn, iid, owned=want["qty"])
    dbq.update_holding(conn, iid, **cols)


def _log(iid, held, want):
    """What an owned item was before the phone changed it, in case it was a
    slip. The folder is not in git."""
    try:
        LOG_FILE.parent.mkdir(exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "item": iid,
                                 "before": dict(held) if held else None, "after": want}) + "\n")
    except OSError:
        pass
