"""여러 번역 엔진을 순서대로 쓴다.

앞 엔진이 한도 초과, 키 오류, 서버 오류로 실패하면 다음 엔진으로 번역한다.
실패한 엔진은 오류 종류에 맞는 시간 동안 건너뛴다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from app.translation.base import QuotaExceededError, Translated, TranslationError, Translator

logger = logging.getLogger(__name__)


class FallbackTranslator:
    def __init__(
        self, engines: list[Translator], clock: Callable[[], float] = time.monotonic
    ) -> None:
        if not engines:
            raise ValueError("번역 엔진이 하나 이상 필요해요.")
        self.engines = engines
        self.name = "+".join(e.name for e in engines)
        self._clock = clock
        self._resting_until: dict[str, float] = {}

    async def translate(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[str]:
        return [t.text for t in await self.translate_detailed(texts, target_lang, source_lang)]

    async def translate_detailed(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[Translated]:
        last_error: TranslationError | None = None
        now = self._clock()
        for engine in self.engines:
            if self._resting_until.get(engine.name, 0) > now:
                continue
            try:
                return await translate_detailed(engine, texts, target_lang, source_lang)
            except TranslationError as exc:
                logger.warning("번역 엔진 %s 실패: %s", engine.name, exc)
                self._resting_until[engine.name] = self._clock() + exc.cooldown
                last_error = exc
        # 한도 상태는 관리자만 안다. 이용자에게는 아래의 일반 안내를 보여준다.
        quota = isinstance(last_error, QuotaExceededError)
        if last_error is not None and len(self.engines) == 1 and not quota:
            raise last_error
        raise TranslationError(
            "지금은 쓸 수 있는 번역 엔진이 없어요. 잠시 뒤에 다시 시도해 주세요."
        )

    def available(self) -> list[str]:
        now = self._clock()
        return [e.name for e in self.engines if self._resting_until.get(e.name, 0) <= now]


async def translate_detailed(
    engine, texts: list[str], target_lang: str, source_lang: str | None = None
) -> list[Translated]:
    """정렬을 줄 수 있는 엔진이면 정렬까지, 아니면 번역문만."""
    detailed = getattr(engine, "translate_detailed", None)
    if detailed is not None:
        return await detailed(texts, target_lang, source_lang)
    return [Translated(t) for t in await engine.translate(texts, target_lang, source_lang)]
