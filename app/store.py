"""등록한 링크, 본문, 번역 저장소 (DB).

모든 메서드는 동기 함수라 async 라우트에서는 run_in_threadpool로 부른다.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db import Database
from app.models import LinkRecord, TranslationRecord


@dataclass
class Content:
    title: str
    lang: str | None
    paragraphs: list[list[str]]  # 문단마다 문장 목록

    @property
    def sentences(self) -> list[str]:
        """문단 구분 없이 펼친 문장 목록. 문장 번호는 이 목록의 위치다."""
        return [s for p in self.paragraphs for s in p]

    @property
    def sentence_count(self) -> int:
        return sum(len(p) for p in self.paragraphs)


@dataclass
class Link:
    id: str
    url: str
    owner: str
    created_at: datetime
    content: Content | None = None


def _to_link(record: LinkRecord) -> Link:
    content = None
    if record.paragraphs is not None:
        content = Content(title=record.title or "", lang=record.lang, paragraphs=record.paragraphs)
    return Link(
        id=record.id,
        url=record.url,
        owner=record.owner,
        created_at=record.created_at,
        content=content,
    )


class LinkStore:
    def __init__(self, get_db: Callable[[], Database]) -> None:
        # 테스트에서 DB를 바꿔 끼울 수 있게 DB를 그때그때 가져온다.
        self._get_db = get_db

    def add(self, url: str, owner: str) -> Link:
        record = LinkRecord(id=secrets.token_urlsafe(8), url=url, owner=owner)
        with self._get_db().session() as s:
            s.add(record)
            s.commit()
            return _to_link(record)

    def get(self, link_id: str, owner: str | None) -> Link | None:
        """등록한 본인에게만 링크를 돌려준다. 다른 사람에게는 없는 링크처럼 보인다."""
        if not owner:
            return None
        with self._get_db().session() as s:
            record = s.get(LinkRecord, link_id)
            if record is None or not secrets.compare_digest(record.owner, owner):
                return None
            return _to_link(record)

    def save_content(self, link_id: str, content: Content) -> None:
        with self._get_db().session() as s:
            s.execute(
                update(LinkRecord)
                .where(LinkRecord.id == link_id)
                .values(title=content.title, lang=content.lang, paragraphs=content.paragraphs)
            )
            s.commit()

    def transfer(self, old_owner: str | None, new_owner: str) -> int:
        """비회원으로 등록한 링크를 로그인한 계정으로 옮긴다. 옮긴 개수를 돌려준다."""
        if not old_owner:
            return 0
        with self._get_db().session() as s:
            result = s.execute(
                update(LinkRecord).where(LinkRecord.owner == old_owner).values(owner=new_owner)
            )
            s.commit()
            return result.rowcount or 0

    def translations(self, link_id: str, target_lang: str) -> dict[int, str]:
        with self._get_db().session() as s:
            rows = s.execute(
                select(TranslationRecord.sentence_index, TranslationRecord.text).where(
                    TranslationRecord.link_id == link_id,
                    TranslationRecord.target_lang == target_lang,
                )
            )
            return {index: text for index, text in rows}

    def save_translations(self, link_id: str, target_lang: str, items: dict[int, str]) -> None:
        if not items:
            return
        db = self._get_db()
        rows = [
            {"link_id": link_id, "target_lang": target_lang, "sentence_index": i, "text": t}
            for i, t in items.items()
        ]
        insert = pg_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
        # 같은 문장을 동시에 번역해 저장하는 경우 먼저 저장된 것을 둔다.
        stmt = insert(TranslationRecord).values(rows).on_conflict_do_nothing()
        with db.session() as s:
            s.execute(stmt)
            s.commit()
