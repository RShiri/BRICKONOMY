"""Publish the portfolio online, locked, and optionally show it to guests.

The site is static and its repository is public, so what is private here is
encrypted before it leaves this computer (lockbox.py). One file is published,
docs/portfolio-data.json, holding up to two sealed versions:

  owner   everything, opened with a password
  guest   items and values only, opened by the key inside a link

If the owner chooses to show the collection to everyone, what a guest would
see is also there as it is, under "open".

What was paid, when, the notes and the wishlist are left out of the guest
version when it is made, so they are not merely hidden from guests.

The keys are kept in a git-ignored file, so an update does not ask for the
password again. The password itself is never saved. Nothing is published except
by pressing a button on the portfolio page.
"""
import base64
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbq
from . import lockbox
from .compat import REPO_ROOT
from .config import SUPPORTED_CURRENCIES, get_config
from .importer import iso_date

STATE_FILE = REPO_ROOT / "portfolio_share.json"
DATA_FILE = "docs/portfolio-data.json"
MIN_PASSWORD = 14
_LOCK = threading.Lock()


class ShareError(Exception):
    """Something the owner can act on, worded for them."""


# ── what is kept here ──────────────────────────────────────────────────────
def state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(**changes):
    data = {**state(), **changes}
    # Written whole and then moved, so a crash cannot lose the keys.
    tmp = STATE_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, STATE_FILE)


def suggest_password() -> str:
    """100 random bits, in letters that are hard to misread."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(letters) for _ in range(4)) for _ in range(5))


def set_password(password: str):
    if len(password) < MIN_PASSWORD or len(set(password)) < 8:
        raise ShareError(f"Use a longer password: at least {MIN_PASSWORD} varied characters. "
                         "The locked file is public, so anyone can keep guessing at it.")
    salt = secrets.token_bytes(16)
    rounds = lockbox.PBKDF2_ITERATIONS
    _save(salt=lockbox.b64(salt), iterations=rounds, pending=True,
          key=lockbox.b64(lockbox.derive(password, salt, rounds)))


def start_guest():
    if not state().get("key"):
        raise ShareError("Choose a password first.")
    if not state().get("guest"):
        _save(guest=lockbox.b64(secrets.token_bytes(32)), pending=True)


def stop_guest():
    """The next link has a new key, so this one never works again."""
    _save(guest=None, pending=True)


def set_open(on: bool):
    """Let anyone who opens the page see what a guest would, or stop."""
    if on and not state().get("key"):
        raise ShareError("Choose a password first. You will need it to edit.")
    _save(open=on, pending=True)


def remove():
    _save(salt=None, key=None, guest=None, pending=True)


def mark_uploaded():
    """The owner put the file on GitHub by hand."""
    _save(pending=False, published_at=datetime.now().isoformat(timespec="minutes"))


def guest_link():
    key = state().get("guest")
    if not key:
        return None
    # After the '#', so the browser never sends it to any server.
    return f"{online_url()}#k={key.replace('+', '-').replace('/', '_').rstrip('=')}"


# ── what is published ──────────────────────────────────────────────────────
OWNER_ONLY = ("paid", "gain", "date", "notes", "vnew", "vused", "raw")


def payloads(conn, ccy=None):
    """(full, shared) versions of the collection, as plain data."""
    from .analytics.valuation import current_value
    from .web.app import disp

    ccy = ccy or get_config().display_currency
    items = []
    for r in dbq.get_portfolio(conn):
        condition = "used" if (r["condition"] or "new") == "used" else "new"
        worth = {c: disp(conn, current_value(conn, r["item_id"], c)[0], "ILS", ccy) for c in ("new", "used")}
        value = worth[condition]
        paid = disp(conn, r["purchase_price"], r["purchase_currency"] or "USD", ccy) \
            if r["purchase_price"] is not None else None
        items.append({
            "id": r["item_id"], "type": r["item_type"], "name": r["name"],
            "theme": r["theme"], "year": r["year"], "qty": r["owned"],
            "condition": condition, "value": round(value, 2) if value else None,
            "paid": round(paid, 2) if paid is not None else None,
            "gain": round((value - paid) / paid * 100, 1) if value and paid else None,
            "date": iso_date(r["purchase_date"]), "notes": r["notes"],
            # For editing on the phone: as it was typed, and either condition's value.
            "raw": [r["purchase_price"], r["purchase_currency"] or "USD"],
            "vnew": round(worth["new"], 2) if worth["new"] else None,
            "vused": round(worth["used"], 2) if worth["used"] else None})
    items.sort(key=lambda i: (i["value"] or 0) * i["qty"], reverse=True)
    wanted = [{"id": r["item_id"], "type": r["item_type"], "name": r["name"],
               "theme": r["theme"], "year": r["year"], "qty": r["wanted"],
               "value": round(disp(conn, current_value(conn, r["item_id"], "new")[0], "ILS", ccy) or 0, 2)
               or None} for r in conn.execute(
        """SELECT p.item_id, p.wanted, i.name, i.theme, i.year, i.item_type FROM portfolio p
           JOIN items i ON i.item_id = p.item_id WHERE p.wanted > 0
           ORDER BY p.item_id""")]
    # Already part of what the sets are worth, so kept apart from the items.
    in_sets = []
    for f in dbq.figs_in_owned_sets(conn):
        value = disp(conn, current_value(conn, f["item_id"], "used" if f["used"] else "new")[0],
                     "ILS", ccy)
        in_sets.append({"id": f["item_id"], "type": "M", "name": f["name"], "qty": f["qty"],
                        "sets": f["set_ids"], "value": round(value, 2) if value else None})
    in_sets.sort(key=lambda f: f["value"] or 0, reverse=True)
    base = {"currency": ccy, "in_sets": in_sets, "as_of": datetime.now(timezone.utc).date().isoformat()}
    rates = {c: disp(conn, 1, c, ccy) for c in SUPPORTED_CURRENCIES}
    return ({**base, "items": items, "wanted": wanted, "rates": rates},
            {**base, "items": [{k: v for k, v in i.items() if k not in OWNER_ONLY}
                               for i in items]})


def open_view(conn):
    """What everyone sees when the collection is open: what a guest would."""
    return {**payloads(conn)[1], "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def build(conn) -> bytes:
    """The file as it goes online."""
    s = state()
    if not s.get("key"):
        return b'{"owner": null, "guest": null}'      # taken off the site
    from . import phonesync

    full, shared = payloads(conn)
    full["list"] = phonesync.access()              # so the phone can change the list
    guest = s.get("guest")
    return json.dumps({
        # Not encrypted: the owner chose to show the collection to everyone.
        "open": {**shared, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        if s.get("open") else None,
        "live": phonesync.live_url(),             # a newer version of it, if any
        "owner": {"salt": s["salt"], "iterations": s["iterations"],
                  **lockbox.seal(full, base64.b64decode(s["key"]))},
        "guest": lockbox.seal(shared, base64.b64decode(guest)) if guest else None,
    }).encode("ascii")


# ── where it goes ──────────────────────────────────────────────────────────
def online_url():
    return get_config().site_url.rstrip("/") + "/portfolio.html"


def _repo():
    """owner/name of the repository behind a github.io address."""
    m = re.match(r"https://([\w-]+)\.github\.io/([\w.-]+)", get_config().site_url)
    return f"{m[1]}/{m[2]}" if m else None


def upload_url():
    return f"https://github.com/{_repo()}/upload/main/docs" if _repo() else None


def _git(*args, data=None, **env):
    try:
        r = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, input=data, capture_output=True, timeout=90,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **env})
    except FileNotFoundError as exc:
        raise ShareError("Git is not installed on this computer.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ShareError("GitHub did not answer in time.") from exc
    if r.returncode:
        raise ShareError({
            "fetch": "Could not read the site from GitHub.",
            "push": "GitHub did not accept the update. Check that this computer is "
                    "signed in to GitHub, or try again if the site was just changed.",
        }.get(args[0], "This folder is not connected to the site on GitHub."))
    return r.stdout.decode("utf-8", "replace").strip()


def publish(conn):
    """Put the current file online as one commit on main.

    The commit is built on GitHub's own latest version and touches this one
    file. The folder's files, branch and unfinished changes are left alone.
    """
    with _LOCK:
        data = build(conn)
        before = state()
        origin = _git("remote", "get-url", "origin")
        remote = origin.removesuffix(".git").lower()
        if not _repo() or not re.search(rf"[/:]{re.escape(_repo().lower())}$", remote):
            raise ShareError("This folder is not connected to the site on GitHub.")
        # With several GitHub accounts saved on the computer, git asks which one
        # to use in a window that may never be seen. It is the one that owns the
        # site, spelled as in the remote: saved names are matched by case.
        account = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_VALUE_0": origin.split("/")[-2].split(":")[-1],
                   "GIT_CONFIG_KEY_0": "credential.https://github.com.username"}
        _git("fetch", "--quiet", "origin", "main", **account)
        base = _git("rev-parse", "FETCH_HEAD")
        blob = _git("hash-object", "-w", "--stdin", data=data)
        with tempfile.TemporaryDirectory() as tmp:
            index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            _git("read-tree", base, **index)
            _git("update-index", "--add", "--cacheinfo", f"100644,{blob},{DATA_FILE}", **index)
            tree = _git("write-tree", **index)
        who = {} if _has_identity() else {
            f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER")
            for k, v in (("NAME", "BRICKONOMY"), ("EMAIL", "brickonomy@localhost"))}
        commit = _git("commit-tree", tree, "-p", base, "-m", "Update the locked portfolio", **who)
        _git("push", "--quiet", "origin", f"{commit}:refs/heads/main", **account)
        # A change made while this was uploading is not online yet.
        now = state()
        same = all(now.get(k) == before.get(k) for k in ("key", "guest"))
        _save(pending=not same, published_at=datetime.now().isoformat(timespec="minutes"))


def _has_identity():
    try:
        return bool(_git("config", "user.email") and _git("config", "user.name"))
    except ShareError:
        return False
