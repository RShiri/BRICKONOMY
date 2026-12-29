"""Encryption for the portfolio page, and the switch that turns it off.

GitHub Pages serves files, nothing else, and this repository is public, so a
JavaScript "enter the password" prompt would protect nothing at all. Anyone can
read the served file, or the same file in the repo, without ever meeting the
prompt.

So the portfolio is genuinely encrypted instead (AES-256-GCM). The owner's key
is derived from a password by PBKDF2-HMAC-SHA256; a guest's key is random and
travels in the link. The browser does the same with WebCrypto. share.py decides
what goes into each and publishes it.

Caveats worth knowing:
  * The file is public, so guesses at the password are unlimited. PBKDF2 makes
    each one expensive, not impossible: the password has to be a long one.
  * Whoever opens the page can, of course, save what they see.
  * Git keeps every published version. An old one still opens with the password
    or link it was made for.
"""
import base64
import hashlib
import json
import os
import secrets

PBKDF2_ITERATIONS = 600_000        # OWASP's floor for PBKDF2-HMAC-SHA256
PAD_TO = 16 * 1024                 # the length would hint at how much is owned
PUBLIC_ENV_VAR = "BRICKONOMY_PORTFOLIO_PUBLIC"


def publish_in_the_clear():
    """True when the portfolio is deliberately published unencrypted.

    Requires an explicit opt-in, and the opt-in is a setting rather than a
    default, because the exported site is normally public and the data names
    what is owned and what it cost. Set portfolio_public in the config, or
    BRICKONOMY_PORTFOLIO_PUBLIC=1 for a one-off export.
    """
    from .config import get_config

    if os.environ.get(PUBLIC_ENV_VAR, "").strip().lower() in ("1", "true", "yes"):
        return True
    return bool(get_config().portfolio_public)


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def derive(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def seal(payload: dict, key: bytes) -> dict:
    """Encrypt a JSON-serialisable payload. The nonce is fresh each time, so
    the same portfolio never produces the same file twice."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    plain = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    plain += b" " * (-len(plain) % PAD_TO)      # JSON ignores trailing spaces
    return {"nonce": b64(nonce), "ciphertext": b64(AESGCM(key).encrypt(nonce, plain, None))}


def unseal(blob: dict, key: bytes) -> dict:
    """Inverse of `seal`. Raises on a wrong key (AES-GCM authenticates, it does
    not return garbage)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    return json.loads(AESGCM(key).decrypt(
        base64.b64decode(blob["nonce"]), base64.b64decode(blob["ciphertext"]), None))
