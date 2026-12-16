"""등록된 링크 저장소.

DB가 정해지기 전까지 쓰는 메모리 저장소다. 서버를 재시작하면 사라진다.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True)
class Link:
    id: str
    url: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class LinkStore:
    def __init__(self) -> None:
        self._links: dict[str, Link] = {}

    def add(self, url: str) -> Link:
        link = Link(id=secrets.token_urlsafe(8), url=url)
        self._links[link.id] = link
        return link

    def get(self, link_id: str) -> Link | None:
        return self._links.get(link_id)
