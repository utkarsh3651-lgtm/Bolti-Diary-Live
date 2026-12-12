"""Sign-in security: hashed PINs, lockout after repeated wrong PINs, expiring tokens.

Everything here uses the standard library only. A 4-digit PIN is a small secret, so the protection
comes from the lockout and the hash cost together, not from the PIN alone.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time

ITERATIONS = 120_000
TOKEN_TTL_SECONDS = int(os.environ.get("BOLTI_TOKEN_HOURS", "12")) * 3600
MAX_FAILS = int(os.environ.get("BOLTI_MAX_PIN_FAILS", "5"))
LOCK_SECONDS = int(os.environ.get("BOLTI_LOCK_MINUTES", "5")) * 60

_HASH_PREFIX = "pbkdf2$"


def is_hashed(stored: str | None) -> bool:
    return bool(stored) and stored.startswith(_HASH_PREFIX)


def hash_pin(pin: str) -> str:
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), ITERATIONS).hex()
    return f"{_HASH_PREFIX}{ITERATIONS}${salt}${digest}"


def verify_pin(stored: str | None, pin: str) -> bool:
    """True if `pin` matches. Accepts an old plain-text value so a database made before hashing still signs in."""
    if not stored or not pin:
        return False
    if not is_hashed(stored):
        return hmac.compare_digest(stored, pin)
    try:
        _, iters, salt, digest = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), int(iters)).hex()
    except ValueError:
        return False
    return hmac.compare_digest(got, digest)


def valid_new_pin(pin: str) -> bool:
    """4 to 6 digits, not all the same and not a straight run (1234, 4321)."""
    if not (pin.isdigit() and 4 <= len(pin) <= 6):
        return False
    if len(set(pin)) == 1:
        return False
    steps = {int(b) - int(a) for a, b in zip(pin, pin[1:])}
    return steps not in ({1}, {-1})


# ---------------------------------------------------------------- lockout

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}


def _recent(key: str) -> list[float]:
    cutoff = time.time() - LOCK_SECONDS
    _fails[key] = [t for t in _fails.get(key, []) if t > cutoff]
    return _fails[key]


def locked_for(key: str) -> int:
    """Seconds left on a lockout for this key (a user id), 0 if not locked."""
    with _lock:
        recent = _recent(key)
        if len(recent) < MAX_FAILS:
            return 0
        return max(1, int(recent[0] + LOCK_SECONDS - time.time()))


def record_failure(key: str) -> None:
    with _lock:
        _recent(key).append(time.time())


def clear_failures(key: str) -> None:
    with _lock:
        _fails.pop(key, None)


def reset_all() -> None:
    with _lock:
        _fails.clear()


# ---------------------------------------------------------------- tokens

def sign_token(secret: str, user_id: str, now: float | None = None) -> str:
    """`user.expiry.signature`, base64url. The signature covers both user and expiry."""
    exp = int((now or time.time()) + TOKEN_TTL_SECONDS)
    body = f"{user_id}.{exp}"
    sig = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{body}.{sig}".encode()).decode()


def read_token(secret: str, token: str, now: float | None = None) -> str | None:
    """Return the user id if the token is genuine and not expired, else None."""
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        user_id, exp, sig = raw.rsplit(".", 2)
        expected = hmac.new(secret.encode(), f"{user_id}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(expected, sig):
            return None
        if int(exp) < (now or time.time()):
            return None
        return user_id
    except Exception:
        return None
