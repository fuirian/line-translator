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
    owner: str  # 링크를 등록한 사람 ("user:<id>" 또는 비회원 방문자 쿠키). 본인만 볼 수 있다.
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    content: Content | None = None


class LinkStore:
    def __init__(self) -> None:
        self._links: dict[str, Link] = {}

    def add(self, url: str, owner: str) -> Link:
        link = Link(id=secrets.token_urlsafe(8), url=url, owner=owner)
        self._links[link.id] = link
        return link

    def get(self, link_id: str, owner: str | None) -> Link | None:
        """등록한 본인에게만 링크를 돌려준다. 다른 사람에게는 없는 링크처럼 보인다."""
        link = self._links.get(link_id)
        if link is None or owner is None or not secrets.compare_digest(link.owner, owner):
            return None
        return link

    def transfer(self, old_owner: str | None, new_owner: str) -> int:
        """비회원으로 등록한 링크를 로그인한 계정으로 옮긴다. 옮긴 개수를 돌려준다."""
        if not old_owner:
            return 0
        moved = 0
        for link in self._links.values():
            if secrets.compare_digest(link.owner, old_owner):
                link.owner = new_owner
                moved += 1
        return moved
