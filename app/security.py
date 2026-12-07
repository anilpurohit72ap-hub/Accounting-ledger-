from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from .config import SECRET_KEY, TOKEN_TTL_MINUTES


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


def create_token(user_id: int, version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user_id), "ver": version, "iat": now,
                       "exp": now + timedelta(minutes=TOKEN_TTL_MINUTES)}, SECRET_KEY, algorithm="HS256")


def decode_token(token: str) -> tuple[int, int] | None:
    """(user id, token version). Tokens from before a password change or 'sign out everywhere'
    carry an older version and are rejected."""
    try:
        claims = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return int(claims["sub"]), int(claims.get("ver", 0))
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
