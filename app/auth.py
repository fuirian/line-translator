"""회원가입, 로그인, 로그아웃.

- 이메일 + 비밀번호. 비밀번호는 argon2로 해시해서 저장한다.
- 로그인하면 무작위 세션 토큰을 HttpOnly 쿠키로 주고, DB에는 토큰의 SHA-256 해시만 둔다.
- 이메일 인증, 소셜 로그인, 비밀번호 찾기는 아직 없다.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.db import Database
from app.models import AuthSession, User

SESSION_COOKIE = "lt_session"
SESSION_DAYS = 30
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_hasher = PasswordHasher()
# 없는 이메일로 로그인할 때도 비슷한 시간이 걸리게 해서, 가입 여부를 시간으로 알 수 없게 한다.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


class AuthError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise AuthError("올바른 이메일 주소를 입력해 주세요.")
    return email


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"비밀번호는 {MIN_PASSWORD_LENGTH}자 이상이어야 해요.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise AuthError(f"비밀번호는 {MAX_PASSWORD_LENGTH}자 이하여야 해요.")


def sign_up(db: Database, email: str, password: str, reserved: Collection[str] = ()) -> User:
    """reserved(관리자 이메일)로는 새로 가입할 수 없다.

    이메일 인증이 없어서, 막지 않으면 남이 그 이메일로 가입해 관리자가 될 수 있다.
    """
    email = normalize_email(email)
    check_password(password)
    if email in reserved:  # 관리자 이메일인지 드러나지 않게 같은 메시지를 쓴다
        raise AuthError("이미 가입된 이메일이에요.")
    with db.session() as s:
        if s.scalar(select(User).where(User.email == email)):
            raise AuthError("이미 가입된 이메일이에요.")
        user = User(email=email, password_hash=_hasher.hash(password))
        s.add(user)
        try:
            s.commit()
        except IntegrityError as exc:  # 동시에 같은 이메일로 가입한 경우
            raise AuthError("이미 가입된 이메일이에요.") from exc
        return user


def authenticate(db: Database, email: str, password: str) -> User:
    error = AuthError("이메일 또는 비밀번호가 올바르지 않아요.")
    try:
        email = normalize_email(email)
    except AuthError:
        raise error from None
    with db.session() as s:
        user = s.scalar(select(User).where(User.email == email))
        try:
            _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
        except (VerificationError, InvalidHashError):
            raise error from None
        if user is None:
            raise error
        if _hasher.check_needs_rehash(user.password_hash):
            user.password_hash = _hasher.hash(password)
            s.commit()
        return user


def create_session(db: Database, user: User) -> str:
    token = secrets.token_urlsafe(32)
    with db.session() as s:
        s.add(
            AuthSession(
                token_hash=_hash_token(token),
                user_id=user.id,
                expires_at=datetime.now(UTC) + timedelta(days=SESSION_DAYS),
            )
        )
        s.commit()
    return token


def user_for_session(db: Database, token: str | None) -> User | None:
    if not token:
        return None
    with db.session() as s:
        session = s.get(AuthSession, _hash_token(token))
        if session is None:
            return None
        if _aware(session.expires_at) <= datetime.now(UTC):
            s.delete(session)
            s.commit()
            return None
        return s.get(User, session.user_id)


def end_session(db: Database, token: str | None) -> None:
    if not token:
        return
    with db.session() as s:
        s.execute(delete(AuthSession).where(AuthSession.token_hash == _hash_token(token)))
        s.commit()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(value: datetime) -> datetime:
    # SQLite는 시간대 정보를 저장하지 않는다.
    return value if value.tzinfo else value.replace(tzinfo=UTC)
