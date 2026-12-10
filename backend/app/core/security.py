"""JWT bearer token signing/verification and security helpers."""

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import Settings

_argon2_hasher = PasswordHasher()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _argon2_hasher.hash(plain_password)


def verify_password(plain_password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against Argon2id or seed scrypt hashes."""
    if not plain_password or not stored_hash or stored_hash.startswith("!"):
        return False

    if stored_hash.startswith("$argon2"):
        try:
            return bool(_argon2_hasher.verify(stored_hash, plain_password))
        except (VerifyMismatchError, InvalidHashError):
            return False

    if stored_hash.startswith("scrypt$"):
        parts = stored_hash.split("$")
        if len(parts) != 6:
            return False
        try:
            n_val = int(parts[1])
            r_val = int(parts[2])
            p_val = int(parts[3])
            salt = bytes.fromhex(parts[4])
            expected = bytes.fromhex(parts[5])
        except ValueError:
            return False
        derived = hashlib.scrypt(
            plain_password.encode("utf-8"),
            salt=salt,
            n=n_val,
            r=r_val,
            p=p_val,
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)

    return False


class TokenValidationError(ValueError):
    """Raised when a bearer token is malformed, invalid, or expired."""


@dataclass(frozen=True)
class TokenClaims:
    """Verified identity and tenant claims extracted from a JWT."""

    user_id: UUID
    hospital_id: UUID
    exp: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(segment.encode("ascii") + padding.encode("ascii"))
    except Exception as exc:
        raise TokenValidationError("Invalid base64 encoding in token") from exc


def _require_jwt_secret(settings: Settings) -> bytes:
    if settings.JWT_SECRET_KEY is None or not settings.JWT_SECRET_KEY.get_secret_value():
        raise ValueError("JWT_SECRET_KEY is not configured.")
    raw = settings.JWT_SECRET_KEY.get_secret_value()
    if len(raw.encode("utf-8")) < 32:
        raise ValueError("JWT_SECRET_KEY must be at least 32 bytes.")
    if settings.APP_ENV.lower() != "test" and raw.strip().upper().startswith("CHANGE_ME"):
        raise ValueError("JWT_SECRET_KEY must not use a placeholder CHANGE_ME value.")
    return raw.encode("utf-8")


def create_access_token(
    *,
    user_id: UUID,
    hospital_id: UUID,
    settings: Settings,
    expires_delta: timedelta | None = None,
) -> str:
    """Create an HS256-signed JWT carrying user and tenant scope claims."""
    secret = _require_jwt_secret(settings)
    now = datetime.now(timezone.utc)
    delta = expires_delta or timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    exp = int((now + delta).timestamp())

    header_b64 = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(
            {
                "sub": str(user_id),
                "hospital_id": str(hospital_id),
                "iat": int(now.timestamp()),
                "exp": exp,
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str, settings: Settings) -> TokenClaims:
    """Verify HS256 signature and expiration, returning typed claims."""
    secret = _require_jwt_secret(settings)
    if not isinstance(token, str) or not token:
        raise TokenValidationError("Malformed JWT structure")

    parts = token.split(".")
    if len(parts) != 3:
        raise TokenValidationError("Malformed JWT structure")

    header_b64, payload_b64, sig_b64 = parts
    try:
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    except UnicodeEncodeError as exc:
        raise TokenValidationError("Non-ASCII characters in JWT") from exc

    expected_sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    provided_sig = _b64url_decode(sig_b64)
    if not hmac.compare_digest(expected_sig, provided_sig):
        raise TokenValidationError("Invalid token signature")

    try:
        header = json.loads(_b64url_decode(header_b64))
        payload = json.loads(_b64url_decode(payload_b64))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise TokenValidationError("Invalid JSON in token") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise TokenValidationError("Malformed JWT object")

    if header.get("alg") != "HS256":
        raise TokenValidationError("Unsupported JWT algorithm")

    exp = payload.get("exp")
    if (
        isinstance(exp, bool)
        or not isinstance(exp, int)
        or exp <= int(datetime.now(timezone.utc).timestamp())
    ):
        raise TokenValidationError("Token has expired")

    try:
        user_id = UUID(str(payload["sub"]))
        hospital_id = UUID(str(payload["hospital_id"]))
    except (KeyError, ValueError) as exc:
        raise TokenValidationError("Missing or invalid subject/tenant claims") from exc

    return TokenClaims(user_id=user_id, hospital_id=hospital_id, exp=exp)
