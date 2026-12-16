"""번역 엔진 공통 인터페이스.

기계번역(DeepL 등)과 나중에 붙일 LLM 문맥 번역이 같은 모양을 따른다.
"""

from __future__ import annotations

from typing import Protocol


class TranslationError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


class Translator(Protocol):
    name: str

    async def translate(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[str]:
        """texts와 같은 순서, 같은 길이의 번역 목록을 돌려준다.

        source_lang이 None이면 엔진이 원문 언어를 자동으로 감지한다.
        """
        ...
