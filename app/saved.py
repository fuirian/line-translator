"""회원 저장 문장 저장소 (DB). 모든 조회·수정은 user_id로 묶어 본인 문장만 다룬다.

모든 메서드는 동기 함수라 async 라우트에서는 run_in_threadpool로 부른다.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.db import Database
from app.models import SavedSentence
from app.vocab import Page, _escape_like

MAX_NOTE_LENGTH = 2000
MAX_SENTENCES_PER_USER = 10_000
PAGE_SIZE = 30


class SavedError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


class SavedSentenceStore:
    def __init__(self, get_db: Callable[[], Database]) -> None:
        self._get_db = get_db

    def find(self, user_id: int, link_id: str, sentence_index: int) -> SavedSentence | None:
        with self._get_db().session() as s:
            return s.scalar(
                select(SavedSentence).where(
                    SavedSentence.user_id == user_id,
                    SavedSentence.link_id == link_id,
                    SavedSentence.sentence_index == sentence_index,
                )
            )

    def saved_indices(self, user_id: int, link_id: str) -> set[int]:
        """이 링크에서 이미 저장한 문장 번호 (번역 화면에 ★ 표시용)."""
        with self._get_db().session() as s:
            rows = s.scalars(
                select(SavedSentence.sentence_index).where(
                    SavedSentence.user_id == user_id, SavedSentence.link_id == link_id
                )
            )
            return {i for i in rows if i is not None}

    def add(
        self,
        user_id: int,
        link_id: str,
        sentence_index: int,
        text: str,
        translation: str,
        lang: str | None,
        source_url: str | None,
    ) -> tuple[SavedSentence, bool]:
        """(문장, 새로 저장했는지). 이미 있으면 그 문장을 그대로 돌려준다."""
        existing = self.find(user_id, link_id, sentence_index)
        if existing is not None:
            return existing, False
        with self._get_db().session() as s:
            count = s.scalar(select(func.count()).where(SavedSentence.user_id == user_id))
            if count >= MAX_SENTENCES_PER_USER:
                raise SavedError(f"문장은 {MAX_SENTENCES_PER_USER:,}개까지 저장할 수 있어요.")
            record = SavedSentence(
                user_id=user_id,
                link_id=link_id,
                sentence_index=sentence_index,
                text=text,
                translation=translation or "",
                lang=lang,
                source_url=source_url,
                note="",
            )
            s.add(record)
            try:
                s.commit()
            except IntegrityError:  # 같은 문장을 동시에 두 번 저장한 경우
                s.rollback()
                return self.find(user_id, link_id, sentence_index), False
            return record, True

    def count(self, user_id: int) -> int:
        with self._get_db().session() as s:
            return s.scalar(select(func.count()).where(SavedSentence.user_id == user_id)) or 0

    def list(self, user_id: int, query: str = "", page: int = 1, memo: bool = False) -> Page:
        conditions = [SavedSentence.user_id == user_id]
        if memo:  # 메모를 쓴 것만
            conditions.append(SavedSentence.note != "")
        query = query.strip()
        if query:
            pattern = f"%{_escape_like(query.lower())}%"
            conditions.append(
                or_(
                    func.lower(SavedSentence.text).like(pattern, escape="\\"),
                    func.lower(SavedSentence.translation).like(pattern, escape="\\"),
                    func.lower(SavedSentence.note).like(pattern, escape="\\"),
                )
            )
        with self._get_db().session() as s:
            total = s.scalar(select(func.count()).select_from(SavedSentence).where(*conditions))
            pages = max(1, -(-total // PAGE_SIZE))
            page = min(max(1, page), pages)
            items = list(
                s.scalars(
                    select(SavedSentence)
                    .where(*conditions)
                    .order_by(SavedSentence.created_at.desc(), SavedSentence.id.desc())
                    .offset((page - 1) * PAGE_SIZE)
                    .limit(PAGE_SIZE)
                )
            )
        return Page(items=items, total=total, page=page, pages=pages)

    def update_note(self, user_id: int, sentence_id: int, note: str) -> bool:
        with self._get_db().session() as s:
            record = s.get(SavedSentence, sentence_id)
            if record is None or record.user_id != user_id:
                return False
            record.note = note.strip()[:MAX_NOTE_LENGTH]
            s.commit()
            return True

    def delete(self, user_id: int, sentence_id: int) -> bool:
        with self._get_db().session() as s:
            result = s.execute(
                delete(SavedSentence).where(
                    SavedSentence.id == sentence_id, SavedSentence.user_id == user_id
                )
            )
            s.commit()
            return bool(result.rowcount)

    def unsave(self, user_id: int, link_id: str, sentence_index: int, with_note: bool) -> bool:
        """번역 화면에서 저장을 취소한다. 메모가 있어서 남겨 뒀으면 False.

        with_note가 False면 메모가 없는 문장만 지운다. 이미 지워진 문장이면 True.
        """
        conditions = [
            SavedSentence.user_id == user_id,
            SavedSentence.link_id == link_id,
            SavedSentence.sentence_index == sentence_index,
        ]
        if not with_note:
            conditions.append(SavedSentence.note == "")
        with self._get_db().session() as s:
            s.execute(delete(SavedSentence).where(*conditions))
            s.commit()
        return self.find(user_id, link_id, sentence_index) is None
