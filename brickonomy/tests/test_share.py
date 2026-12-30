"""The locked online portfolio: what leaves this computer, and how — offline."""
import base64
import json
import subprocess

import pytest
from starlette.testclient import TestClient

from brickonomy import db as dbq
from brickonomy import lockbox, share
from brickonomy.config import get_config

from .test_export import seeded_db  # noqa: F401

PASSWORD = "correct horse battery"
HERE = {"origin": "http://testserver"}


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture()
def site(seeded_db, tmp_path, monkeypatch):  # noqa: F811
    """A copy of the app connected to a stand-in for GitHub."""
    hub = tmp_path / "RShiri" / "BRICKONOMY.git"
    here = tmp_path / "here"
    hub.mkdir(parents=True)
    git(hub, "init", "-q", "--bare", "-b", "main")
    git(tmp_path, "clone", "-q", hub.as_posix(), str(here))
    git(here, "config", "user.name", "T")
    git(here, "config", "user.email", "t@example.com")
    git(here, "checkout", "-q", "-b", "main")
    (here / "docs").mkdir()
    (here / "docs" / "index.html").write_text("site")
    git(here, "add", ".")
    git(here, "commit", "-q", "-m", "site")
    git(here, "push", "-q", "origin", "main")

    monkeypatch.setattr(share, "REPO_ROOT", here)
    monkeypatch.setattr(share, "STATE_FILE", tmp_path / "portfolio_share.json")
    monkeypatch.setattr(lockbox, "PBKDF2_ITERATIONS", 1000)
    monkeypatch.setattr(get_config(), "auto_scan_on_view_days", 0)
    conn = dbq.connect(db_path=str(seeded_db))
    dbq.add_holding(conn, "sw0879", qty=2, paid=25.0, currency="ILS",
                    date="2026-05-01", notes="top secret drawer")
    dbq.add_wanted(conn, "75192")
    yield conn, hub, here
    conn.close()


def online(hub):
    return json.loads(git(hub, "show", f"main:{share.DATA_FILE}"))


def link_key():
    text = share.guest_link().split("#k=")[1]
    return base64.urlsafe_b64decode(text + "=")


def test_the_password_opens_everything_and_the_link_only_the_guest_view(site):
    conn, hub, _ = site
    share.set_password(PASSWORD)
    share.start_guest()
    share.publish(conn)
    data = online(hub)
    owner = data["owner"]
    full = lockbox.unseal(owner, lockbox.derive(
        PASSWORD, base64.b64decode(owner["salt"]), owner["iterations"]))
    fig = next(i for i in full["items"] if i["id"] == "sw0879")
    assert (fig["paid"], fig["date"], fig["notes"]) == (25.0, "2026-05-01", "top secret drawer")
    assert full["wanted"]

    shared = lockbox.unseal(data["guest"], link_key())
    assert set(shared) == {"currency", "as_of", "items", "in_sets"}
    for fig in shared["in_sets"]:
        assert set(fig) == {"id", "type", "name", "qty", "sets", "value"}
    for item in shared["items"]:
        assert set(item) == {"id", "type", "name", "theme", "year", "qty", "condition", "value"}
    with pytest.raises(Exception):
        lockbox.unseal(owner, link_key())


def test_figures_inside_owned_sets_are_listed_apart_from_the_items(site):
    conn = site[0]
    dbq.add_holding(conn, "10179", qty=2)
    dbq.upsert_set_minifigs(conn, "10179", [{"id": "sw0111", "name": "Leia", "qty": 3}])
    full, shared = share.payloads(conn)
    for data in (full, shared):
        fig = next(f for f in data["in_sets"] if f["id"] == "sw0111")
        assert (fig["qty"], fig["sets"]) == (6, "10179")
        assert "sw0111" not in [i["id"] for i in data["items"]]


def test_the_password_is_not_kept(site):
    share.set_password(PASSWORD)
    assert PASSWORD not in share.STATE_FILE.read_text()


@pytest.mark.parametrize("weak", ["", "short", "aaaaaaaaaaaaaaaaaaaa", "12341234123412341234"])
def test_a_weak_password_is_refused(site, weak):
    with pytest.raises(share.ShareError):
        share.set_password(weak)
    assert not share.state()


def test_suggested_passwords_are_accepted(site):
    for _ in range(50):
        share.set_password(share.suggest_password())


def test_stopping_takes_the_guest_view_off_and_a_new_link_is_a_new_key(site):
    conn, hub, _ = site
    share.set_password(PASSWORD)
    share.start_guest()
    old = share.guest_link()
    share.publish(conn)
    share.stop_guest()
    share.publish(conn)
    assert online(hub)["guest"] is None and share.guest_link() is None
    share.start_guest()
    assert share.guest_link() != old


def test_taking_it_offline_leaves_nothing_to_open(site):
    conn, hub, _ = site
    share.set_password(PASSWORD)
    share.start_guest()
    share.publish(conn)
    share.remove()
    share.publish(conn)
    assert online(hub) == {"owner": None, "guest": None}


def test_publishing_changes_one_file_and_leaves_this_folder_alone(site):
    conn, hub, here = site
    # Someone else updated the site, and there is unfinished work here.
    other = here.parent / "other"
    git(here.parent, "clone", "-q", str(hub), str(other))
    (other / "docs" / "index.html").write_text("newer site")
    git(other, "-c", "user.name=O", "-c", "user.email=o@example.com", "commit", "-qam", "newer")
    git(other, "push", "-q", "origin", "main")
    (here / "docs" / "index.html").write_text("half done")
    git(here, "add", ".")
    before = git(here, "rev-parse", "HEAD"), git(here, "status", "--porcelain")

    share.set_password(PASSWORD)
    share.publish(conn)
    assert (git(here, "rev-parse", "HEAD"), git(here, "status", "--porcelain")) == before
    assert git(hub, "show", "main:docs/index.html") == "newer site"
    assert git(hub, "diff", "--name-only", "main~1", "main") == share.DATA_FILE
    assert share.state()["pending"] is False


def test_a_failed_upload_says_so_and_stays_pending(site):
    conn, hub, here = site
    hub.rename(hub.parent / "gone")
    client = _client()
    r = client.post("/portfolio/online/password", data={"password": PASSWORD}, headers=HERE)
    assert "Could not read the site from GitHub" in r.text
    assert "The last change is not online yet" in r.text
    # The same file, for uploading by hand.
    assert client.get("/portfolio/online/file").json()["owner"]["ciphertext"]


def test_it_is_not_sent_to_another_repository(site):
    conn, hub, here = site
    git(here, "remote", "set-url", "origin", str(hub.parent / "OTHER.git"))
    share.set_password(PASSWORD)
    with pytest.raises(share.ShareError, match="not connected"):
        share.publish(conn)


def test_git_is_told_which_saved_account_owns_the_site(site, monkeypatch):
    """In the remote's own spelling: a saved "RShiri" is not found as "rshiri"."""
    real, told = share._git, {}

    def git(*args, **kw):
        told[args[0]] = kw.get("GIT_CONFIG_VALUE_0")
        return real(*args, **kw)
    monkeypatch.setattr(share, "_git", git)
    share.set_password(PASSWORD)
    share.publish(site[0])
    assert (told["fetch"], told["push"]) == ("RShiri", "RShiri")


def _client():
    from brickonomy.web.app import app
    return TestClient(app)


def test_another_site_cannot_drive_the_forms(site):
    _, hub, _ = site
    client = _client()
    share.set_password(PASSWORD)
    for headers in ({}, {"origin": "https://evil.example"}, {"origin": "null"}):
        for action in ("password", "show", "update", "remove"):
            assert client.post(f"/portfolio/online/{action}", data={"password": PASSWORD},
                               headers=headers, follow_redirects=False).status_code == 403
    assert share.guest_link() is None
    assert git(hub, "rev-list", "--count", "main") == "1"
    assert client.post("/portfolio/online/show", headers=HERE,
                       follow_redirects=False).status_code == 303
    assert online(hub)["guest"]


def test_a_rebuilt_site_keeps_the_locked_file_and_names_nothing(site, monkeypatch):
    import shutil

    from brickonomy.export import export
    conn, hub, here = site
    monkeypatch.delenv(lockbox.PUBLIC_ENV_VAR, raising=False)
    monkeypatch.setattr(get_config(), "portfolio_public", False)
    share.set_password(PASSWORD)
    share.publish(conn)
    git(here, "pull", "-q", "origin", "main")
    was = (here / share.DATA_FILE).read_bytes()
    shutil.rmtree(here / "docs")
    export(str(here / "docs"), "ILS", quiet=True)
    assert (here / share.DATA_FILE).read_bytes() == was
    page = (here / "docs" / "portfolio.html").read_text(encoding="utf-8")
    assert 'data-src="portfolio-data.json"' in page and "static/online.js" in page
    for private in ("Falcon", "Han Solo", "secret drawer"):
        assert private not in page
