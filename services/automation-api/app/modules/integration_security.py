"""AES-256-GCM encryption for tenant integration secrets."""
import base64
import binascii
import json
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings


class IntegrationEncryptionError(RuntimeError):
    """Credential encryption or authentication failed."""


def _key_ring() -> dict[str, bytes]:
    raw = settings.integration_encryption_keys_raw
    if not raw:
        raise IntegrationEncryptionError("INTEGRATION_ENCRYPTION_KEYS is not configured.")
    try:
        parsed: Any = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise IntegrationEncryptionError("The integration key ring is not valid JSON.") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise IntegrationEncryptionError("The integration key ring must be a non-empty JSON object.")
    result: dict[str, bytes] = {}
    for key_id, encoded in parsed.items():
        if not isinstance(key_id, str) or not key_id or not isinstance(encoded, str):
            raise IntegrationEncryptionError("Invalid integration key ring entry.")
        try:
            key = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise IntegrationEncryptionError(f"Encryption key {key_id!r} is not valid base64.") from exc
        if len(key) != 32:
            raise IntegrationEncryptionError(f"Encryption key {key_id!r} must decode to 32 bytes.")
        result[key_id] = key
    active = settings.integration_active_encryption_key_id
    if active not in result:
        raise IntegrationEncryptionError("The active integration encryption key is missing from the key ring.")
    return result


def encrypt_secret_map(
    values: dict[str, str], *, organization_id: str, resource_id: str, purpose: str,
) -> tuple[str, str, str]:
    if not values or any(not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v for k, v in values.items()):
        raise IntegrationEncryptionError("At least one non-empty string secret is required.")
    keys = _key_ring()
    key_id = settings.integration_active_encryption_key_id
    nonce = secrets.token_bytes(12)
    aad = f"tenant-integration:v1:{purpose}:{organization_id}:{resource_id}".encode()
    plaintext = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(plaintext) > 65_536:
        raise IntegrationEncryptionError("The encrypted secret document exceeds 64 KiB.")
    ciphertext = AESGCM(keys[key_id]).encrypt(nonce, plaintext, aad)
    return key_id, base64.b64encode(nonce).decode("ascii"), base64.b64encode(ciphertext).decode("ascii")


def decrypt_secret_map(
    *, key_id: str, nonce_b64: str, ciphertext_b64: str,
    organization_id: str, resource_id: str, purpose: str,
) -> dict[str, str]:
    keys = _key_ring()
    key = keys.get(key_id)
    if key is None:
        raise IntegrationEncryptionError(f"Encryption key {key_id!r} is unavailable; restore it before accessing this secret.")
    try:
        nonce = base64.b64decode(nonce_b64, validate=True)
        ciphertext = base64.b64decode(ciphertext_b64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise IntegrationEncryptionError("The encrypted secret envelope is malformed.") from exc
    if len(nonce) != 12:
        raise IntegrationEncryptionError("The encrypted secret nonce is invalid.")
    aad = f"tenant-integration:v1:{purpose}:{organization_id}:{resource_id}".encode()
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise IntegrationEncryptionError("Secret authentication failed; tenant or resource binding did not match.") from exc
    try:
        parsed: Any = json.loads(plaintext)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IntegrationEncryptionError("Decrypted secret data is invalid.") from exc
    if not isinstance(parsed, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in parsed.items()):
        raise IntegrationEncryptionError("Decrypted secret data has an invalid structure.")
    return parsed
