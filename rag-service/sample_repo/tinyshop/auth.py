"""Authentication: registration, password hashing and login sessions."""
import hashlib
import hmac
import os
import secrets
import time

from db import get_connection
from utils.validators import validate_email

SESSION_LIFETIME_SECONDS = 30 * 60
_sessions: dict[str, tuple[int, float]] = {}


def hash_password(password: str, salt: bytes | None = None) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a random salt."""
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return salt.hex() + "$" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    """Compare a password against a stored salt$hash string in constant time."""
    salt_hex, digest_hex = stored.split("$")
    candidate = hash_password(password, bytes.fromhex(salt_hex)).split("$")[1]
    return hmac.compare_digest(candidate, digest_hex)


def register_user(email: str, password: str) -> int:
    """Create a new user account and return its id."""
    if not validate_email(email):
        raise ValueError("invalid email address")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    conn = get_connection()
    cur = conn.execute(
        "INSERT INTO users (email, password_hash) VALUES (?, ?)", (email, hash_password(password))
    )
    conn.commit()
    return cur.lastrowid


def login(email: str, password: str) -> str | None:
    """Return a new session token if the credentials are valid, otherwise None."""
    row = get_connection().execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    if row is None or not verify_password(password, row["password_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    _sessions[token] = (row["id"], time.time() + SESSION_LIFETIME_SECONDS)
    return token


def get_user_from_token(token: str) -> int | None:
    """Resolve a session token to a user id, expiring stale sessions."""
    entry = _sessions.get(token)
    if not entry:
        return None
    user_id, expires = entry
    if expires < time.time():
        del _sessions[token]
        return None
    return user_id
