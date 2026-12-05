import base64
import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from . import config
from .db import get_db
from .models import User

INT32_MAX = 2**31 - 1


def fits_int32(value: int) -> bool:
    return -INT32_MAX - 1 <= value <= INT32_MAX


def check_id(value: int) -> int:
    """Ids outside Postgres' integer range can't exist: 404 instead of a DB error (spec C5)."""
    if not fits_int32(value):
        raise HTTPException(404, "not_found")
    return value

_BCRYPT_ROUNDS = 10


def _pw_bytes(password: str) -> bytes:
    # Pre-hash so passwords of any length work (bcrypt itself stops at 72 bytes; bcrypt>=5 raises).
    return base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_pw_bytes(password), bcrypt.gensalt(_BCRYPT_ROUNDS)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(_pw_bytes(password), password_hash.encode())
    except ValueError:
        return False


# Precomputed so that a login with an unknown email costs the same as a wrong password.
DUMMY_HASH = hash_password("not-a-real-password")


def create_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)  # JWTs use the real clock (spec C2), not X-Test-Now
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=config.JWT_TTL_S)).timestamp()),
    }
    return jwt.encode(payload, config.JWT_SECRET, algorithm="HS256")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def _user_from_header(request: Request, db: Session) -> User:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized("not_authenticated")
    try:
        claims = jwt.decode(token.strip(), config.JWT_SECRET, algorithms=["HS256"],
                            options={"require": ["sub", "exp"]})
        user_id = int(claims["sub"])
    except jwt.ExpiredSignatureError:
        raise _unauthorized("token_expired")
    except (jwt.PyJWTError, ValueError, TypeError):
        raise _unauthorized("invalid_token")
    user = db.get(User, user_id) if fits_int32(user_id) else None
    if user is None:
        raise _unauthorized("invalid_token")
    return user


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    return _user_from_header(request, db)


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Auth optional: no Authorization header means anonymous, but a bad token is still 401 (spec C7)."""
    if "authorization" not in request.headers:
        return None
    return _user_from_header(request, db)


def require_internal(request: Request) -> None:
    given = request.headers.get("x-internal-secret", "")
    if not hmac.compare_digest(given.encode(), config.INTERNAL_SECRET.encode()):
        raise HTTPException(401, "invalid_internal_secret")
