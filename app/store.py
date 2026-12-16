"""등록된 링크 저장소.

DB가 정해지기 전까지 쓰는 메모리 저장소다. 서버를 재시작하면 사라진다.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class Content:
    title: str
    lang: str | None
    paragraphs: list[list[str]]  # 문단마다 문장 목록
    # 대상 언어별 번역: {대상 언어: {문장 번호(0부터): 번역}}. 누른 문장만 채워진다.
    translations: dict[str, dict[int, str]] = field(default_factory=dict)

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
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    content: Content | None = None


class LinkStore:
    def __init__(self) -> None:
        self._links: dict[str, Link] = {}

    def add(self, url: str) -> Link:
        link = Link(id=secrets.token_urlsafe(8), url=url)
        self._links[link.id] = link
        return link

    def get(self, link_id: str) -> Link | None:
        return self._links.get(link_id)
