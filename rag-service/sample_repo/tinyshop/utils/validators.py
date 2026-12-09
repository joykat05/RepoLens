"""Small input validation helpers."""
import re

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email(email: str) -> bool:
    """Return True if the string looks like an email address."""
    return bool(_EMAIL_RE.match(email))


def validate_quantity(value) -> int:
    """Coerce a user supplied quantity to a positive integer or raise ValueError."""
    n = int(value)
    if n < 1:
        raise ValueError("quantity must be >= 1")
    return n
