"""The portfolio must never reach a public Pages site in the clear."""
import base64

import pytest

from brickonomy import lockbox
from brickonomy.config import get_config
from brickonomy.tests.test_export import seeded_db  # noqa: F401

SECRET = {"html": "<table>76210 Hulkbuster paid 328.00</table>",
          "history": [{"t": "2026-08-01", "v": 15502.0}]}


KEY = bytes(range(32))


class TestLockbox:
    def test_round_trip(self):
        assert lockbox.unseal(lockbox.seal(SECRET, KEY), KEY) == SECRET

    def test_a_wrong_key_fails_rather_than_returning_rubbish(self):
        """AES-GCM authenticates, so the page can tell 'wrong password' from
        'decrypted into nonsense' — the UI depends on that."""
        with pytest.raises(Exception):
            lockbox.unseal(lockbox.seal(SECRET, KEY), bytes(32))

    def test_the_plaintext_is_not_recoverable_from_the_blob(self):
        blob = lockbox.seal(SECRET, KEY)
        raw = base64.b64decode(blob["ciphertext"])
        # Long enough that random bytes do not hold one by chance: three
        # characters turn up in about one ciphertext in a thousand.
        for giveaway in (b"Hulkbuster", b"328.00", b"15502.0"):
            assert giveaway not in raw
        assert "Hulkbuster" not in str(blob)

    def test_the_same_data_never_looks_the_same(self):
        """Or the diff alone would tell whether anything changed."""
        a, b = lockbox.seal(SECRET, KEY), lockbox.seal(SECRET, KEY)
        assert a["nonce"] != b["nonce"] and a["ciphertext"] != b["ciphertext"]

    def test_the_length_does_not_tell_how_much_is_owned(self):
        assert len(lockbox.seal({}, KEY)["ciphertext"]) \
            == len(lockbox.seal({"items": ["75192"] * 900}, KEY)["ciphertext"])

    def test_iterations_meet_the_owasp_floor(self):
        assert lockbox.PBKDF2_ITERATIONS >= 600_000


class TestPublishingInTheClear:
    """Publishing holdings openly is a choice, and has to look like one."""

    def test_off_unless_asked(self, monkeypatch):
        monkeypatch.delenv(lockbox.PUBLIC_ENV_VAR, raising=False)
        monkeypatch.setattr(get_config(), "portfolio_public", False)
        assert lockbox.publish_in_the_clear() is False

    def test_by_default_only_a_locked_page_is_written(
            self, seeded_db, monkeypatch, tmp_path):
        """The failure mode that matters: without a setting that says so, no
        plaintext portfolio and no value history."""
        from brickonomy.export import export
        monkeypatch.delenv(lockbox.PUBLIC_ENV_VAR, raising=False)
        monkeypatch.setattr(get_config(), "portfolio_public", False)
        out = tmp_path / "site"
        export(str(out), "ILS", quiet=True)
        text = (out / "portfolio.html").read_text(encoding="utf-8")
        assert "static/online.js" in text
        assert "Millennium Falcon" not in text
        assert not (out / "api" / "portfolio" / "history.json").exists()

    @pytest.mark.parametrize("value", ["1", "true", "YES"])
    def test_the_env_var_opts_in(self, monkeypatch, value):
        monkeypatch.setenv(lockbox.PUBLIC_ENV_VAR, value)
        assert lockbox.publish_in_the_clear() is True

    def test_the_config_setting_opts_in(self, seeded_db, monkeypatch, tmp_path):
        from brickonomy.export import export
        monkeypatch.delenv(lockbox.PUBLIC_ENV_VAR, raising=False)
        monkeypatch.setattr(get_config(), "portfolio_public", True)
        out = tmp_path / "site"
        export(str(out), "ILS", quiet=True)
        text = (out / "portfolio.html").read_text(encoding="utf-8")
        assert "Millennium Falcon" in text, "the real page, not the locked one"
        # The chart data ships too, or the page renders with an empty graph.
        assert (out / "api" / "portfolio" / "history.json").exists()
