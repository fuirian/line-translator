"""등록한 링크, 본문, 번역 저장소 (DB).

모든 메서드는 동기 함수라 async 라우트에서는 run_in_threadpool로 부른다.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db import Database
from app.models import LinkRecord, TranslationRecord

# 북마클릿으로 보낸 글은 이 주인으로 잠깐 두었다가, 쿠키가 붙는 다음 요청에서 진짜 주인에게 옮긴다.
IMPORT_OWNER_PREFIX = "import:"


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

    def add(self, url: str, owner: str, content: Content | None = None) -> Link:
        """링크를 등록한다. 본문을 이미 가지고 있으면(북마클릿, 붙여넣기) 함께 저장한다."""
        record = LinkRecord(id=secrets.token_urlsafe(8), url=url, owner=owner)
        if content is not None:
            record.title = content.title
            record.lang = content.lang
            record.paragraphs = content.paragraphs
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

    def exists(self, link_id: str) -> bool:
        """주인과 상관없이 링크가 있는지. 북마클릿 임시 글은 없는 것으로 본다."""
        with self._get_db().session() as s:
            record = s.get(LinkRecord, link_id)
            return record is not None and not record.owner.startswith(IMPORT_OWNER_PREFIX)

    def find_copy(self, source_id: str, owner: str | None) -> str | None:
        """이 주인이 source_id에서 이미 복사해 둔 링크 id."""
        if not owner:
            return None
        with self._get_db().session() as s:
            return s.scalars(
                select(LinkRecord.id).where(
                    LinkRecord.copied_from == source_id, LinkRecord.owner == owner
                )
            ).first()

    def copy(self, source_id: str, owner: str) -> str | None:
        """다른 사람(다른 브라우저의 나)이 등록한 링크의 주소·본문을 owner의 새 링크로 복사한다.

        번역은 복사하지 않는다 (사용자끼리 번역을 공유하지 않는다). 이미 복사해 둔 것이 있으면
        그 id를 돌려준다. 원래 링크가 없으면 None.
        """
        if existing := self.find_copy(source_id, owner):
            return existing
        with self._get_db().session() as s:
            source = s.get(LinkRecord, source_id)
            if source is None or source.owner.startswith(IMPORT_OWNER_PREFIX):
                return None
            record = LinkRecord(
                id=secrets.token_urlsafe(8),
                url=source.url,
                owner=owner,
                title=source.title,
                lang=source.lang,
                paragraphs=source.paragraphs,
                copied_from=source.id,
            )
            s.add(record)
            s.commit()
            return record.id

    def save_content(self, link_id: str, content: Content) -> None:
        with self._get_db().session() as s:
            s.execute(
                update(LinkRecord)
                .where(LinkRecord.id == link_id)
                .values(title=content.title, lang=content.lang, paragraphs=content.paragraphs)
            )
            s.commit()

    def claim(self, temp_owner: str, owner: str, since: datetime) -> str | None:
        """임시 주인(북마클릿으로 가져온 글)을 진짜 주인으로 바꾼다. 링크 id를 돌려준다.

        since보다 오래된 것은 받지 않는다.
        """
        with self._get_db().session() as s:
            record = s.scalars(
                select(LinkRecord).where(
                    LinkRecord.owner == temp_owner, LinkRecord.created_at >= since
                )
            ).first()
            if record is None:
                return None
            record.owner = owner
            s.commit()
            return record.id

    def delete_unclaimed(self, prefix: str, before: datetime) -> int:
        """가져가지 않은 임시 글을 지운다."""
        with self._get_db().session() as s:
            result = s.execute(
                delete(LinkRecord).where(
                    LinkRecord.owner.startswith(prefix), LinkRecord.created_at < before
                )
            )
            s.commit()
            return result.rowcount or 0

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

    def alignments(self, link_id: str, target_lang: str) -> dict[int, str]:
        """번역에 단어 정렬이 있는 문장만."""
        with self._get_db().session() as s:
            rows = s.execute(
                select(TranslationRecord.sentence_index, TranslationRecord.alignment).where(
                    TranslationRecord.link_id == link_id,
                    TranslationRecord.target_lang == target_lang,
                    TranslationRecord.alignment.is_not(None),
                )
            )
            return {index: alignment for index, alignment in rows}

    def save_translations(
        self,
        link_id: str,
        target_lang: str,
        items: dict[int, str],
        alignments: dict[int, str | None] | None = None,
    ) -> None:
        if not items:
            return
        db = self._get_db()
        alignments = alignments or {}
        rows = [
            {
                "link_id": link_id,
                "target_lang": target_lang,
                "sentence_index": i,
                "text": t,
                "alignment": alignments.get(i),
            }
            for i, t in items.items()
        ]
        insert = pg_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
        # 같은 문장을 동시에 번역해 저장하는 경우 먼저 저장된 것을 둔다.
        stmt = insert(TranslationRecord).values(rows).on_conflict_do_nothing()
        with db.session() as s:
            s.execute(stmt)
            s.commit()

    def replace_translation(
        self, link_id: str, target_lang: str, index: int, text: str, alignment: str | None
    ) -> None:
        """한 문장의 번역을 정렬이 있는 새 번역으로 바꾼다 (예전 번역에 정렬이 없을 때)."""
        with self._get_db().session() as s:
            s.execute(
                delete(TranslationRecord).where(
                    TranslationRecord.link_id == link_id,
                    TranslationRecord.target_lang == target_lang,
                    TranslationRecord.sentence_index == index,
                )
            )
            s.add(
                TranslationRecord(
                    link_id=link_id,
                    target_lang=target_lang,
                    sentence_index=index,
                    text=text,
                    alignment=alignment,
                )
            )
            s.commit()
