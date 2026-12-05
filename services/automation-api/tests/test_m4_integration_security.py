import base64
import json

import pytest

from app.core.config import settings
from app.modules.integration_security import IntegrationEncryptionError, decrypt_secret_map, encrypt_secret_map
from app.modules.integration_service import IntegrationConfigurationError, validate_base_url, validate_public_config


def configure_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    key = base64.b64encode(b"a" * 32).decode("ascii")
    monkeypatch.setattr(settings, "integration_encryption_keys_raw", json.dumps({"v1": key}))
    monkeypatch.setattr(settings, "integration_active_encryption_key_id", "v1")


def test_secret_encryption_is_authenticated_and_tenant_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_keys(monkeypatch)
    key_id, nonce, ciphertext = encrypt_secret_map(
        {"token": "very-secret"}, organization_id="org-a", resource_id="connection-a",
        purpose="integration-credentials",
    )
    assert "very-secret" not in ciphertext
    assert decrypt_secret_map(
        key_id=key_id, nonce_b64=nonce, ciphertext_b64=ciphertext,
        organization_id="org-a", resource_id="connection-a", purpose="integration-credentials",
    ) == {"token": "very-secret"}
    with pytest.raises(IntegrationEncryptionError):
        decrypt_secret_map(
            key_id=key_id, nonce_b64=nonce, ciphertext_b64=ciphertext,
            organization_id="org-b", resource_id="connection-a", purpose="integration-credentials",
        )


def test_old_key_remains_readable_during_key_rotation(monkeypatch: pytest.MonkeyPatch) -> None:
    old_key = base64.b64encode(b"o" * 32).decode("ascii")
    new_key = base64.b64encode(b"n" * 32).decode("ascii")
    monkeypatch.setattr(settings, "integration_encryption_keys_raw", json.dumps({"old": old_key, "new": new_key}))
    monkeypatch.setattr(settings, "integration_active_encryption_key_id", "old")
    key_id, nonce, ciphertext = encrypt_secret_map({"api_key": "secret"}, organization_id="org", resource_id="id", purpose="test")
    monkeypatch.setattr(settings, "integration_active_encryption_key_id", "new")
    assert decrypt_secret_map(key_id=key_id, nonce_b64=nonce, ciphertext_b64=ciphertext,
        organization_id="org", resource_id="id", purpose="test") == {"api_key": "secret"}


def test_missing_encryption_key_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "integration_encryption_keys_raw", "")
    with pytest.raises(IntegrationEncryptionError):
        encrypt_secret_map({"token": "secret"}, organization_id="org", resource_id="id", purpose="test")


def test_public_config_rejects_secrets() -> None:
    with pytest.raises(IntegrationConfigurationError):
        validate_public_config({"auth": {"api_key": "should-not-be-here"}})



def test_custom_rest_config_rejects_unbounded_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.integration_service import validate_provider_config
    with pytest.raises(IntegrationConfigurationError):
        validate_provider_config("custom_rest", {
            "auth_mode": "bearer",
            "headers": {"X-Custom": "plaintext-secret"},
        })


def test_custom_rest_config_rejects_path_traversal() -> None:
    from app.modules.integration_service import validate_provider_config
    with pytest.raises(IntegrationConfigurationError):
        validate_provider_config("custom_rest", {
            "auth_mode": "none",
            "paths": {"orders": "/api/../admin/"},
        })

def test_base_url_requires_exact_allowlisted_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "store.example.test,127.0.0.1")
    assert validate_base_url("https://store.example.test") == "https://store.example.test"
    assert validate_base_url("https://store.example.test/oauth/token", allow_path=True) == "https://store.example.test/oauth/token"
    with pytest.raises(IntegrationConfigurationError):
        validate_base_url("https://store.example.test/api")
    with pytest.raises(IntegrationConfigurationError):
        validate_base_url("https://attacker.example.test/api")
    with pytest.raises(IntegrationConfigurationError):
        validate_base_url("https://user:pass@store.example.test/api")


@pytest.mark.parametrize(
    "url",
    [
        "https://store.example.test/api/%2e%2e/admin",
        "https://store.example.test/api/%252e%252e/admin",
        "https://store.example.test/api/%255cadmin",
    ],
)
def test_allowlisted_url_still_rejects_encoded_path_traversal(
    url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "integration_allowed_hosts_raw", "store.example.test")
    with pytest.raises(IntegrationConfigurationError):
        validate_base_url(url, allow_path=True)
