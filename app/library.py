"""회원 라이브러리 저장소 (DB). 저장한 글 목록과 글마다 마지막으로 읽은 문장.

글의 제목·주소·본문은 링크(links)에 있고, 여기에는 어떤 링크를 모아 두었는지만 저장한다.
모든 조회·수정은 user_id로 묶어 본인 것만 다룬다.
모든 메서드는 동기 함수라 async 라우트에서는 run_in_threadpool로 부른다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.db import Database
from app.models import LibraryItem, LinkRecord
from app.vocab import Page

MAX_ITEMS_PER_USER = 5_000
PAGE_SIZE = 30


class LibraryError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


@dataclass
class LibraryEntry:
    """라이브러리 화면의 한 줄."""

    link_id: str
    title: str
    url: str
    position: int  # 마지막으로 읽은 문장 번호 (0부터)
    sentence_count: int
    created_at: datetime

    @property
    def percent(self) -> int:
        return (self.position + 1) * 100 // max(1, self.sentence_count)


class LibraryStore:
    def __init__(self, get_db: Callable[[], Database]) -> None:
        self._get_db = get_db

    def find(self, user_id: int, link_id: str) -> LibraryItem | None:
        with self._get_db().session() as s:
            return s.scalar(
                select(LibraryItem).where(
                    LibraryItem.user_id == user_id, LibraryItem.link_id == link_id
                )
            )

    def add(self, user_id: int, link_id: str, position: int, sentence_count: int) -> bool:
        """새로 저장했으면 True. 이미 있으면 그대로 두고 False."""
        if self.find(user_id, link_id) is not None:
            return False
        with self._get_db().session() as s:
            count = s.scalar(select(func.count()).where(LibraryItem.user_id == user_id))
            if count >= MAX_ITEMS_PER_USER:
                raise LibraryError(f"글은 {MAX_ITEMS_PER_USER:,}개까지 저장할 수 있어요.")
            s.add(
                LibraryItem(
                    user_id=user_id,
                    link_id=link_id,
                    position=position,
                    sentence_count=sentence_count,
                )
            )
            try:
                s.commit()
            except IntegrityError:  # 같은 글을 동시에 두 번 저장한 경우
                s.rollback()
                return False
            return True

    def set_position(self, user_id: int, link_id: str, position: int) -> bool:
        """마지막으로 읽은 문장을 기록한다. 라이브러리에 없거나 없는 문장 번호면 False."""
        with self._get_db().session() as s:
            result = s.execute(
                update(LibraryItem)
                .where(
                    LibraryItem.user_id == user_id,
                    LibraryItem.link_id == link_id,
                    LibraryItem.sentence_count > position,
                )
                .values(position=position, last_read_at=datetime.now(UTC))
            )
            s.commit()
            return bool(result.rowcount)

    def list(self, user_id: int, page: int = 1) -> Page:
        """최근에 읽거나 저장한 글부터."""
        recent = func.coalesce(LibraryItem.last_read_at, LibraryItem.created_at)
        with self._get_db().session() as s:
            total = s.scalar(select(func.count()).where(LibraryItem.user_id == user_id)) or 0
            pages = max(1, -(-total // PAGE_SIZE))
            page = min(max(1, page), pages)
            # 긴 본문(paragraphs)은 읽지 않도록 필요한 칸만 고른다.
            rows = s.execute(
                select(
                    LibraryItem.link_id,
                    LinkRecord.title,
                    LinkRecord.url,
                    LibraryItem.position,
                    LibraryItem.sentence_count,
                    LibraryItem.created_at,
                )
                .join(LinkRecord, LinkRecord.id == LibraryItem.link_id)
                .where(LibraryItem.user_id == user_id)
                .order_by(recent.desc(), LibraryItem.id.desc())
                .offset((page - 1) * PAGE_SIZE)
                .limit(PAGE_SIZE)
            )
            items = [LibraryEntry(*row) for row in rows]
        return Page(items=items, total=total, page=page, pages=pages)

    def delete(self, user_id: int, link_id: str) -> bool:
        """목록에서만 뺀다. 글과 번역, 저장한 문장·단어는 그대로 둔다."""
        with self._get_db().session() as s:
            result = s.execute(
                delete(LibraryItem).where(
                    LibraryItem.user_id == user_id, LibraryItem.link_id == link_id
                )
            )
            s.commit()
            return bool(result.rowcount)
