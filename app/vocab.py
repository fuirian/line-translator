"""회원 단어장 저장소 (DB). 모든 조회·수정은 user_id로 묶어 본인 단어만 다룬다.

모든 메서드는 동기 함수라 async 라우트에서는 run_in_threadpool로 부른다.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.db import Database
from app.models import VocabWord

MAX_WORD_LENGTH = 100
MAX_MEANING_LENGTH = 1000
MAX_NOTE_LENGTH = 2000
MAX_SENTENCE_LENGTH = 2000
MAX_WORDS_PER_USER = 10_000
PAGE_SIZE = 50


class VocabError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


def clean_word(word: str) -> str:
    """앞뒤 공백과 문장부호를 떼고, 안쪽 공백은 하나로 줄인다."""
    word = re.sub(r"\s+", " ", word or "").strip()
    word = word.strip(".,!?;:\"'()[]{}“”‘’«»…—–-")
    word = word.strip()
    if not word:
        raise VocabError("저장할 단어를 골라 주세요.")
    if len(word) > MAX_WORD_LENGTH:
        raise VocabError(f"단어는 {MAX_WORD_LENGTH}자까지 저장할 수 있어요.")
    return word


def word_key(word: str) -> str:
    return word.lower()


@dataclass
class Page:
    items: list[VocabWord]
    total: int
    page: int
    pages: int


class VocabStore:
    def __init__(self, get_db: Callable[[], Database]) -> None:
        self._get_db = get_db

    def find(self, user_id: int, word: str) -> VocabWord | None:
        with self._get_db().session() as s:
            return s.scalar(
                select(VocabWord).where(
                    VocabWord.user_id == user_id, VocabWord.word_key == word_key(word)
                )
            )

    def add(
        self,
        user_id: int,
        word: str,
        meaning: str,
        lang: str | None = None,
        sentence: str | None = None,
        source_url: str | None = None,
        link_id: str | None = None,
        sentence_index: int | None = None,
    ) -> tuple[VocabWord, bool]:
        """(단어, 새로 저장했는지). 이미 있으면 그 단어를 그대로 돌려준다."""
        word = clean_word(word)
        existing = self.find(user_id, word)
        if existing is not None:
            return existing, False
        with self._get_db().session() as s:
            count = s.scalar(select(func.count()).where(VocabWord.user_id == user_id))
            if count >= MAX_WORDS_PER_USER:
                raise VocabError(f"단어장에는 {MAX_WORDS_PER_USER:,}개까지 저장할 수 있어요.")
            record = VocabWord(
                user_id=user_id,
                word=word,
                word_key=word_key(word),
                meaning=(meaning or "")[:MAX_MEANING_LENGTH],
                lang=lang,
                sentence=(sentence or None) and sentence[:MAX_SENTENCE_LENGTH],
                source_url=source_url,
                link_id=link_id,
                sentence_index=sentence_index,
                note="",
            )
            s.add(record)
            try:
                s.commit()
            except IntegrityError:  # 같은 단어를 동시에 두 번 저장한 경우
                s.rollback()
                return self.find(user_id, word), False
            return record, True

    def get(self, user_id: int, word_id: int) -> VocabWord | None:
        with self._get_db().session() as s:
            record = s.get(VocabWord, word_id)
            return record if record is not None and record.user_id == user_id else None

    def count(self, user_id: int) -> int:
        with self._get_db().session() as s:
            return s.scalar(select(func.count()).where(VocabWord.user_id == user_id)) or 0

    def list(self, user_id: int, query: str = "", page: int = 1, memo: bool = False) -> Page:
        conditions = [VocabWord.user_id == user_id]
        if memo:  # 메모를 쓴 것만
            conditions.append(VocabWord.note != "")
        query = query.strip()
        if query:
            pattern = f"%{_escape_like(query.lower())}%"
            conditions.append(
                or_(
                    VocabWord.word_key.like(pattern, escape="\\"),
                    func.lower(VocabWord.meaning).like(pattern, escape="\\"),
                    func.lower(VocabWord.note).like(pattern, escape="\\"),
                )
            )
        with self._get_db().session() as s:
            total = s.scalar(select(func.count()).select_from(VocabWord).where(*conditions))
            pages = max(1, -(-total // PAGE_SIZE))
            page = min(max(1, page), pages)
            items = list(
                s.scalars(
                    select(VocabWord)
                    .where(*conditions)
                    .order_by(VocabWord.created_at.desc(), VocabWord.id.desc())
                    .offset((page - 1) * PAGE_SIZE)
                    .limit(PAGE_SIZE)
                )
            )
        return Page(items=items, total=total, page=page, pages=pages)

    def update(self, user_id: int, word_id: int, meaning: str, note: str) -> bool:
        with self._get_db().session() as s:
            record = s.get(VocabWord, word_id)
            if record is None or record.user_id != user_id:
                return False
            record.meaning = meaning.strip()[:MAX_MEANING_LENGTH]
            record.note = note.strip()[:MAX_NOTE_LENGTH]
            s.commit()
            return True

    def delete(self, user_id: int, word_id: int) -> bool:
        with self._get_db().session() as s:
            result = s.execute(
                delete(VocabWord).where(VocabWord.id == word_id, VocabWord.user_id == user_id)
            )
            s.commit()
            return bool(result.rowcount)


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
