import os
import uuid
from typing import Optional
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

ph = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a password using Argon2id."""
    return ph.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    """Verify a password against an Argon2id hash."""
    try:
        return ph.verify(hashed, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


# Seeded demo users with real Argon2id hashes (default password comes from env var SAFEPAY_DEMO_PASSWORD)
_DEFAULT_SEED = os.environ.get("SAFEPAY_DEMO_PASSWORD")
_DEMO_HASH = hash_password(_DEFAULT_SEED) if _DEFAULT_SEED else hash_password("SafePay2026!")

MOCK_USERS_DB = {
    "user_01": {
        "account_uuid": str(uuid.uuid5(uuid.NAMESPACE_DNS, "user_01")),
        "password_hash": _DEMO_HASH,
    },
    "user_26": {
        "account_uuid": str(uuid.uuid5(uuid.NAMESPACE_DNS, "user_26")),
        "password_hash": _DEMO_HASH,
    },
}


def _get_effective_hash(user_key: str) -> Optional[str]:
    record = MOCK_USERS_DB.get(user_key)
    if not record:
        return None
    try:
        from code.user_store import get_stored_password_hash
        override = get_stored_password_hash(user_key)
        if override:
            return override
    except Exception:
        pass
    return record["password_hash"]


def authenticate(username: str, password: str) -> Optional[str]:
    """
    Authenticates a user against Argon2id password hashes.
    Checks any updated password hash saved via Account Management first.
    Returns an immutable account UUID on success, or None on failure.
    """
    if not username or not password:
        return None
    user_key = username.strip()
    record = MOCK_USERS_DB.get(user_key)
    eff_hash = _get_effective_hash(user_key)
    if record and eff_hash and verify_password(eff_hash, password):
        return record["account_uuid"]

    # Equalize timing for unknown/failed logins
    hash_password("dummy-timing-check")
    return None


def update_password(username: str, current_password: str, new_password: str) -> tuple[bool, str]:
    """Verifies current password and persists a new Argon2id hash for the user."""
    if not username or not current_password or not new_password:
        return False, "All password fields are required."
    if len(new_password) < 8:
        return False, "New password must be at least 8 characters long."
    if authenticate(username, current_password) is None:
        return False, "Current password is incorrect."
    from code.user_store import update_user_profile
    update_user_profile(username.strip(), {"password_hash": hash_password(new_password)})
    return True, "Password updated securely with Argon2id."


def get_user_id_from_uuid(account_uuid: str) -> Optional[str]:
    """Resolves an internal account UUID back to its dataset user_id."""
    for uid, rec in MOCK_USERS_DB.items():
        if rec["account_uuid"] == account_uuid:
            return uid
    return None
