"""
auth.py
=======
Minimal single-user authentication: password check (bcrypt) + signed,
expiring session cookies (itsdangerous).

This is intentionally NOT a multi-user system with an accounts database -
you asked for "a login only I am aware of", i.e. one shared secret password
gating access to your own Gmail agent. That's exactly what this implements:

  1. verify_password()      - compares a typed password against the stored
                               bcrypt HASH (never the raw password itself).
  2. create_session_token() - after a correct password, mint a signed,
                               timestamped token to store in a cookie.
  3. verify_session_token()  - on every later request, check the cookie's
                               signature is valid AND it hasn't expired.
"""

import os
from typing import Optional

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

SESSION_COOKIE_NAME = "gmail_agent_session"


def _serializer() -> URLSafeTimedSerializer:
    secret = os.getenv("SESSION_SECRET")
    if not secret or secret.startswith("REPLACE_ME"):
        raise RuntimeError(
            "SESSION_SECRET is not set in .env. Run: python backend/setup_auth.py"
        )
    return URLSafeTimedSerializer(secret)


def verify_password(plain_password: str) -> bool:
    import bcrypt

    stored_hash = os.getenv("APP_PASSWORD_HASH", "")
    if not stored_hash or stored_hash.startswith("REPLACE_ME"):
        raise RuntimeError(
            "APP_PASSWORD_HASH is not set in .env. Run: python backend/setup_auth.py"
        )
    return bcrypt.checkpw(plain_password.encode("utf-8"), stored_hash.encode("utf-8"))


def create_session_token() -> str:
    return _serializer().dumps({"authenticated": True})


def verify_session_token(token: Optional[str]) -> bool:
    if not token:
        return False
    max_age_minutes = int(os.getenv("SESSION_MAX_AGE_MINUTES", "720"))
    try:
        data = _serializer().loads(token, max_age=max_age_minutes * 60)
        return bool(data.get("authenticated"))
    except (BadSignature, SignatureExpired):
        return False
