"""The list of sets still wanted, shared between this computer and the phone.

The online portfolio is a static page, so what is added on the phone has to be
kept somewhere both sides can write to. That is one encrypted file, list.json,
in a private GitHub repository that holds nothing else. The key for it is
limited to that repository, so it cannot change the site.

The phone gets the access key from the locked page, inside the part only the
password opens (share.build). Guests never get it.

The database remembers what the list looked like after the last sync. Whatever
differs from that on one side is a change made there; if both sides changed the
same item, it stays on the list.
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
from .importer import item_type_for
from .share import ShareError

API = "https://api.github.com"
FILE = "list.json"
REPO_NAME = "bricko-list"
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{1,24}")
_LOCK = threading.Lock()


class _Conflict(Exception):
    """Someone else saved in between."""


def repo():
    """owner/name of the private repository the list is kept in."""
    site = share._repo()
    return f"{site.split('/')[0]}/{REPO_NAME}" if site else None


def connected() -> bool:
    return bool(share.state().get("list_token"))


def new_repo_url():
    owner, name = repo().split("/")
    return f"https://github.com/new?owner={owner}&name={name}&visibility=private"


def new_key_url():
    return ("https://github.com/settings/personal-access-tokens/new?name=BRICKO+list"
            f"&target_name={repo().split('/')[0]}&expires_in=366&contents=write")


def access():
    """What the phone needs to read and save the list. Owner only."""
    s = share.state()
    return {"repo": s["list_repo"], "token": s["list_token"], "key": s["list_key"]} \
        if s.get("list_token") else None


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
    found = _call("GET", f"{s['list_repo']}/contents/{FILE}", s["list_token"])
    if found is None:
        return {}, None
    try:
        blob = json.loads(base64.b64decode(found["content"]))
        items = lockbox.unseal(blob, base64.b64decode(s["list_key"]))["items"]
    except Exception:
        raise ShareError(f"The list on GitHub was locked by another copy of the app. Delete {FILE} "
                         f"from {s['list_repo']} and connect again to start from this computer's list.") from None
    return {i: e for i, e in items.items() if ID_RE.fullmatch(i)}, found["sha"]


def _write(s, items, sha):
    blob = lockbox.seal({"items": items}, base64.b64decode(s["list_key"]))
    body = {"message": "Update the list", "content": lockbox.b64(json.dumps(blob).encode())}
    _call("PUT", f"{s['list_repo']}/contents/{FILE}", s["list_token"],
          json={**body, "sha": sha} if sha else body)


def connect(token: str):
    """Keep the key once it is known to open a private repository."""
    token = token.strip()
    if not share.state().get("key"):
        raise ShareError("Choose a password for the online page first.")
    if not token.startswith("github_pat_"):
        raise ShareError("That is not a fine-grained GitHub key. It starts with github_pat_.")
    found = _call("GET", repo(), token)
    if found is None:
        raise ShareError(f"The key cannot open {repo()}. Create the repository, and choose it under "
                         "Only select repositories when making the key.")
    if not found.get("private"):
        raise ShareError(f"{repo()} is public. Make it private first.")
    s = share.state()
    trial = {"list_token": token, "list_repo": repo(),
             "list_key": s.get("list_key") or lockbox.b64(secrets.token_bytes(32))}
    items, sha = _read(trial)
    try:
        _write(trial, items, sha)              # proves that it may write as well
    except _Conflict:
        raise ShareError("The list was being saved elsewhere. Try again.") from None
    share._save(**trial, pending=True)


def disconnect():
    share._save(list_token=None, pending=True)


# ── keeping both sides the same ────────────────────────────────────────────
def _qty(entry):
    try:
        return min(99, max(1, int(entry.get("qty") or 1))) if entry else 0
    except (TypeError, ValueError):
        return 1


def _settle(local, remote, seen):
    """The quantity both sides should have, from what each has now."""
    if local == seen:
        return remote
    if remote == seen:
        return local
    return max(local, remote)


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit] or None


def sync(conn) -> bool:
    """Bring the database and the shared list together. True if anything on
    this computer changed."""
    with _LOCK:
        s = share.state()
        if not s.get("list_token"):
            return False
        for _ in range(4):
            remote, sha = _read(s)
            local = {r["item_id"]: r for r in conn.execute(
                """SELECT p.item_id, p.wanted, i.name, i.theme, i.year, i.item_type
                   FROM portfolio p JOIN items i ON i.item_id = p.item_id WHERE p.wanted > 0""")
                if ID_RE.fullmatch(r["item_id"])}
            seen = {r["item_id"]: r["qty"] for r in conn.execute("SELECT item_id, qty FROM wish_sync")}
            merged = {}
            for iid in {*remote, *local, *seen}:
                row = local.get(iid)
                qty = _settle(row["wanted"] if row else 0, _qty(remote.get(iid)), seen.get(iid, 0))
                if qty:
                    merged[iid] = {**(remote.get(iid) or {
                        "name": row["name"], "theme": row["theme"], "year": row["year"],
                        "type": row["item_type"],
                        "added": datetime.now(timezone.utc).date().isoformat()}), "qty": qty}
            if merged != remote:
                try:
                    _write(s, merged, sha)
                except _Conflict:
                    continue
            return _store(conn, merged, local, seen)
        raise ShareError("The list kept changing while it was being saved. Try again.")


def _store(conn, merged, local, seen):
    changed = False
    for iid in {*merged, *local, *seen}:
        entry = merged.get(iid)
        qty, had = _qty(entry), local[iid]["wanted"] if iid in local else 0
        if qty != had:
            held = dbq.get_holding(conn, iid)
            # Changed here since it was read: leave it, the next sync sees it.
            if (held["wanted"] if held else 0) == had:
                changed = True
                if entry and dbq.get_item(conn, iid) is None:
                    year = str(entry.get("year") or "")
                    dbq.upsert_item(conn, iid, name=_text(entry.get("name"), 120),
                                    item_type="M" if entry.get("type") == "M" else item_type_for(iid),
                                    theme=_text(entry.get("theme"), 60),
                                    year=int(year) if re.fullmatch(r"\d{4}", year) else None)
                    # Not from the catalog: publicdb keeps it out of the public copy.
                    conn.execute("INSERT OR REPLACE INTO wish_sync (item_id, qty, custom) VALUES (?, 0, 1)", (iid,))
                if held:
                    dbq.update_holding(conn, iid, wanted=qty)
                else:
                    dbq.upsert_portfolio(conn, iid, owned=0, wanted=qty)
        note = _text((entry or {}).get("note"), 200)
        was = conn.execute("SELECT note FROM wish_sync WHERE item_id=?", (iid,)).fetchone()
        changed |= (was["note"] if was else None) != note
        conn.execute("""INSERT INTO wish_sync (item_id, qty, note) VALUES (?, ?, ?)
                        ON CONFLICT(item_id) DO UPDATE SET qty=excluded.qty, note=excluded.note""",
                     (iid, qty, note))
    conn.execute("DELETE FROM wish_sync WHERE qty = 0 AND custom = 0")
    conn.commit()
    return changed
