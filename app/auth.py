"""Password hashing and bearer tokens, using only the standard library."""
import hashlib
import hmac
import secrets
import time

from .db import ApiToken, Session, User

TOKEN_TTL = 30 * 24 * 3600


def hash_password(password: str) -> str:
    # scrypt is deliberately slow and memory hungry, which makes stolen hashes costly to crack.
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split(":")
    except ValueError:
        return False
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(actual.hex(), digest)


def _digest(token: str) -> str:
    # Tokens are long random strings, so a fast hash is enough for them.
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(user_id: int) -> str:
    token = "tw_" + secrets.token_urlsafe(32)
    with Session.begin() as db:
        db.add(ApiToken(token_hash=_digest(token), user_id=user_id, expires_at=time.time() + TOKEN_TTL))
    return token


def user_for_token(token: str) -> User | None:
    with Session() as db:
        row = db.get(ApiToken, _digest(token))
        if row is None or row.expires_at < time.time():
            return None
        return db.get(User, row.user_id)
