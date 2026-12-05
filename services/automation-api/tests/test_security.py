from pydantic import SecretStr

from app.core.config import settings
from app.modules.auth_rate_limit_service import hash_rate_limit_key

from app.core.security import (
    csrf_token_matches,
    generate_token,
    hash_password,
    hash_token,
    verify_password,
)


def test_password_hash_is_argon2id() -> None:
    password = "Local-Test-Password-2026!"
    password_hash = hash_password(password)

    assert password_hash.startswith("$argon2id$")
    assert password_hash != password
    assert verify_password(password_hash, password)


def test_password_verification_rejects_wrong_password() -> None:
    password_hash = hash_password("Correct-Local-Password-2026!")

    assert not verify_password(
        password_hash,
        "Incorrect-Local-Password-2026!",
    )


def test_session_tokens_are_random_and_hashed() -> None:
    first_token = generate_token()
    second_token = generate_token()

    assert first_token != second_token
    assert hash_token(first_token) != first_token
    assert hash_token(first_token) == hash_token(first_token)


def test_csrf_validation_accepts_matching_session_token() -> None:
    csrf_token = generate_token()
    csrf_hash = hash_token(csrf_token)

    assert csrf_token_matches(
        csrf_token,
        csrf_token,
        csrf_hash,
    )


def test_csrf_validation_rejects_missing_header() -> None:
    csrf_token = generate_token()

    assert not csrf_token_matches(
        csrf_token,
        None,
        hash_token(csrf_token),
    )


def test_csrf_validation_rejects_mismatched_header() -> None:
    csrf_token = generate_token()

    assert not csrf_token_matches(
        csrf_token,
        generate_token(),
        hash_token(csrf_token),
    )


def test_csrf_validation_rejects_token_from_another_session() -> None:
    first_token = generate_token()
    second_token = generate_token()

    assert not csrf_token_matches(
        first_token,
        first_token,
        hash_token(second_token),
    )
from pydantic import SecretStr

from app.core.config import settings
from app.modules.auth_rate_limit_service import hash_rate_limit_key


def test_rate_limit_hash_uses_dedicated_secret(
    monkeypatch,
) -> None:
    first_secret = SecretStr("first-dedicated-secret-" + "a" * 40)
    second_secret = SecretStr("second-dedicated-secret-" + "b" * 40)

    monkeypatch.setattr(
        settings,
        "auth_rate_limit_hash_secret",
        first_secret,
    )

    first_hash = hash_rate_limit_key(
        "login-email",
        "owner@example.com",
    )

    monkeypatch.setattr(
        settings,
        "auth_rate_limit_hash_secret",
        second_secret,
    )

    second_hash = hash_rate_limit_key(
        "login-email",
        "owner@example.com",
    )

    assert first_hash != second_hash
    assert len(first_hash) == 64
    assert len(second_hash) == 64