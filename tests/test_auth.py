import os
from code.auth import authenticate, hash_password, verify_password


def test_correct_credentials():
    # Default demo password in code/auth.py is SafePay2026! (via Argon2id hash), NOT password123
    assert authenticate("user_01", "password123") is None
    expected_pass = os.environ.get("SAFEPAY_DEMO_PASSWORD", "SafePay2026!")
    uuid_val = authenticate("user_01", expected_pass)
    assert uuid_val is not None


def test_incorrect_password():
    assert authenticate("user_01", "wrong_password") is None


def test_unknown_user():
    assert authenticate("unknown_user", "SafePay2026!") is None


def test_argon2_hash_and_verify():
    h = hash_password("TestSecret!42")
    assert h.startswith("$argon2")
    assert verify_password(h, "TestSecret!42") is True
    assert verify_password(h, "WrongSecret") is False
