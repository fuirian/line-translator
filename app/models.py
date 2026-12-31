from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    # 유료 회원. 결제가 아직 없어서 DB에서 직접 켠다 (README "듣기 켜기").
    is_paid: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuthSession(Base):
    """로그인 세션. 쿠키에는 토큰 원문을, DB에는 해시만 저장한다."""

    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LinkRecord(Base):
    """등록한 링크와 가져온 본문. 본문(paragraphs)은 처음 열 때 채워진다."""

    __tablename__ = "links"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    # 링크 주인: "user:<id>" 또는 비회원 방문자 쿠키 값. 본인만 볼 수 있다.
    owner: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    lang: Mapped[str | None] = mapped_column(String(16), nullable=True)
    paragraphs: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 다른 브라우저에서 주소를 열어 복사해 온 링크면 원래 링크 id (번역은 복사하지 않는다).
    copied_from: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)


class TranslationRecord(Base):
    """링크의 문장별 번역. 사용자끼리 공유하지 않도록 링크(=주인)에 묶는다."""

    __tablename__ = "translations"
    __table_args__ = (UniqueConstraint("link_id", "target_lang", "sentence_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[str] = mapped_column(ForeignKey("links.id", ondelete="CASCADE"))
    target_lang: Mapped[str] = mapped_column(String(16))
    sentence_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    # Azure 단어 정렬 (원문 단어 ↔ 번역문 위치). 다른 엔진이 번역했으면 None.
    alignment: Mapped[str | None] = mapped_column(Text, nullable=True)


class VocabWord(Base):
    """회원 단어장. 같은 사람이 같은 단어(대소문자 무시)를 두 번 저장하지 않는다."""

    __tablename__ = "vocab_words"
    __table_args__ = (UniqueConstraint("user_id", "word_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    word: Mapped[str] = mapped_column(String(100))
    # 중복 확인용: 앞뒤 공백을 없애고 소문자로 바꾼 단어
    word_key: Mapped[str] = mapped_column(String(100))
    meaning: Mapped[str] = mapped_column(Text, default="")
    lang: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sentence: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 단어를 고른 링크와 문장. 단어장에서 그 문장으로 돌아갈 때 쓴다. 링크를 지우면 비운다.
    link_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("links.id", ondelete="SET NULL"), nullable=True
    )
    sentence_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SavedSentence(Base):
    """회원이 저장한 문장. 원문과 저장할 때의 번역을 함께 둔다. 같은 문장은 한 번만."""

    __tablename__ = "saved_sentences"
    __table_args__ = (UniqueConstraint("user_id", "link_id", "sentence_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # 문장을 고른 링크. 링크를 지우면 비우고, 문장은 남긴다.
    link_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("links.id", ondelete="SET NULL"), nullable=True
    )
    sentence_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    translation: Mapped[str] = mapped_column(Text, default="")
    lang: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LibraryItem(Base):
    """회원이 라이브러리에 저장한 글과 마지막으로 읽은 문장. 같은 글은 한 번만."""

    __tablename__ = "library_items"
    __table_args__ = (UniqueConstraint("user_id", "link_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    link_id: Mapped[str] = mapped_column(String(32), ForeignKey("links.id", ondelete="CASCADE"))
    # 마지막으로 읽은 문장 번호 (0부터)
    position: Mapped[int] = mapped_column(Integer, default=0)
    # 목록에서 "N / 전체"를 보여줄 때 긴 본문을 읽지 않으려고 저장할 때 세어 둔다.
    sentence_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApiUsage(Base):
    """번역·음성 엔진의 달별 사용 글자 수. 사용자나 글 내용은 남기지 않는다."""

    __tablename__ = "api_usage"

    engine: Mapped[str] = mapped_column(String(16), primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)  # "2027-01" (UTC)
    chars: Mapped[int] = mapped_column(Integer, default=0)
    # 엔진이 한도를 다 썼다고 답한 시각
    exhausted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
