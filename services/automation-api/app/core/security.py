
import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

_password_hasher = PasswordHasher()

# Used for a password verification attempt when an email address does not
# correspond to an account, reducing the timing difference between outcomes.
_DUMMY_PASSWORD_HASH = _password_hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    """Hash a password using Argon2id with a randomly generated salt."""

    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password against its stored Argon2 hash."""

    try:
        return _password_hasher.verify(password_hash, password)
    except VerificationError:
        return False


def password_hash_needs_rehash(password_hash: str) -> bool:
    """Check whether an existing hash uses outdated parameters."""

    return _password_hasher.check_needs_rehash(password_hash)


def dummy_password_hash() -> str:
    """Return the process-local dummy password hash."""

    return _DUMMY_PASSWORD_HASH


def generate_token() -> str:
    """Generate a cryptographically secure URL-safe token."""

    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Hash a high-entropy session or CSRF token."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token_matches(
    cookie_token: str | None,
    header_token: str | None,
    expected_hash: str,
) -> bool:
    """Validate the double-submit CSRF token against the session hash."""

    if not cookie_token or not header_token:
        return False

    if not hmac.compare_digest(cookie_token, header_token):
        return False

    supplied_hash = hash_token(cookie_token)

    return hmac.compare_digest(supplied_hash, expected_hash)
