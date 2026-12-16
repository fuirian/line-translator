"""번역 결과 캐시.

같은 문장을 같은 언어로 다시 번역하지 않도록 엔진을 감싼다.
DB가 정해지기 전까지 메모리에 둔다 (서버를 재시작하면 사라진다).
"""

from __future__ import annotations

from app.translation.base import Translator

MAX_ENTRIES = 50_000


class CachedTranslator:
    def __init__(self, inner: Translator, max_entries: int = MAX_ENTRIES) -> None:
        self.inner = inner
        self.name = inner.name
        self._cache: dict[tuple[str, str, str], str] = {}
        self._max_entries = max_entries

    async def translate(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[str]:
        target = target_lang.lower()
        missing = list(dict.fromkeys(t for t in texts if self._key(t, target) not in self._cache))
        if missing:
            translated = await self.inner.translate(missing, target, source_lang)
            if len(self._cache) + len(missing) > self._max_entries:
                self._cache.clear()
            for text, result in zip(missing, translated, strict=True):
                self._cache[self._key(text, target)] = result
        return [self._cache[self._key(t, target)] for t in texts]

    def _key(self, text: str, target: str) -> tuple[str, str, str]:
        return (self.name, target, text)
