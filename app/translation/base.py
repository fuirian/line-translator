"""번역 엔진 공통 인터페이스와 HTTP 엔진 공통 동작.

기계번역(Azure, DeepL, Google)과 나중에 붙일 LLM 문맥 번역이 같은 모양을 따른다.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.usage import Meter

TIMEOUT = httpx.Timeout(30.0, connect=5.0)
MAX_CONCURRENT_REQUESTS = 3

# 오류 종류별로 그 엔진을 잠시 쉬게 할 시간(초). 그동안은 다음 엔진을 쓴다.
COOLDOWN_RATE_LIMIT = 60
COOLDOWN_SERVER = 60
COOLDOWN_QUOTA = 60 * 60
COOLDOWN_AUTH = 24 * 60 * 60


class TranslationError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다.

    cooldown: 이 엔진을 다시 쓰기 전에 쉴 시간(초).
    """

    def __init__(self, message: str, cooldown: int = COOLDOWN_SERVER) -> None:
        super().__init__(message)
        self.cooldown = cooldown


class QuotaExceededError(TranslationError):
    """이번 달 무료 한도를 다 썼다. 잠깐 몰린 요청(429)과 구분한다."""

    def __init__(self, message: str) -> None:
        super().__init__(message, COOLDOWN_QUOTA)


@dataclass(frozen=True)
class Translated:
    """번역 한 문장. alignment는 Azure 단어 정렬 문자열(없으면 None).

    형식: "원문시작:원문끝-번역시작:번역끝" 을 공백으로 이은 것 (끝 위치 포함, 문자 단위).
    """

    text: str
    alignment: str | None = None


class Translator(Protocol):
    name: str

    async def translate(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[str]:
        """texts와 같은 순서, 같은 길이의 번역 목록을 돌려준다.

        source_lang이 None이면 엔진이 원문 언어를 자동으로 감지한다.
        """
        ...


def make_batches(texts: list[str], max_texts: int, max_chars: int) -> list[list[str]]:
    batches: list[list[str]] = []
    current: list[str] = []
    size = 0
    for text in texts:
        if current and (len(current) >= max_texts or size + len(text) > max_chars):
            batches.append(current)
            current, size = [], 0
        current.append(text)
        size += len(text)
    if current:
        batches.append(current)
    return batches


class HttpTranslator:
    """HTTP API 번역 엔진의 공통 부분: 나눠 보내기, 동시 요청 제한, 오류 변환."""

    name = "http"
    max_texts = 50
    max_chars = 10_000

    def __init__(self, client: httpx.AsyncClient | None = None, meter: Meter | None = None) -> None:
        self._client = client
        self._meter = meter

    async def translate(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[str]:
        return [t.text for t in await self.translate_detailed(texts, target_lang, source_lang)]

    async def translate_detailed(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[Translated]:
        """translate와 같지만, 엔진이 주면 단어 정렬(alignment)도 함께 돌려준다."""
        if not texts:
            return []
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        client = self._client or httpx.AsyncClient(timeout=TIMEOUT)

        async def run(batch: list[str]) -> list[Translated]:
            async with semaphore:
                try:
                    res = await self.send(client, batch, target_lang, source_lang)
                except httpx.HTTPError as exc:
                    raise TranslationError("번역 서버에 연결하지 못했어요.") from exc
                if res.status_code != 200:
                    error = self.error_for(res)
                    if self._meter and isinstance(error, QuotaExceededError):
                        await self._meter.exhausted(self.name)
                    raise error
                if self._meter:
                    await self._meter.used(self.name, sum(map(len, batch)))
                try:
                    result = self.parse_detailed(res)
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    raise TranslationError("번역 결과가 올바르지 않아요.") from exc
                if len(result) != len(batch):
                    raise TranslationError("번역 결과가 올바르지 않아요.")
                return result

        try:
            batches = make_batches(texts, self.max_texts, self.max_chars)
            results = await asyncio.gather(*(run(b) for b in batches))
        finally:
            if self._client is None:
                await client.aclose()
        return [item for batch in results for item in batch]

    async def send(
        self,
        client: httpx.AsyncClient,
        texts: list[str],
        target_lang: str,
        source_lang: str | None,
    ) -> httpx.Response:
        raise NotImplementedError

    def parse(self, res: httpx.Response) -> list[str]:
        raise NotImplementedError

    def parse_detailed(self, res: httpx.Response) -> list[Translated]:
        return [Translated(text) for text in self.parse(res)]

    def error_for(self, res: httpx.Response) -> TranslationError:
        return common_error(res.status_code, self.name)


def common_error(status: int, engine: str) -> TranslationError:
    if status in (401, 403):
        return TranslationError("번역 API 키가 올바르지 않아요.", COOLDOWN_AUTH)
    if status == 429:
        return TranslationError(
            "번역 요청이 너무 많아요. 잠시 뒤에 다시 시도해 주세요.", COOLDOWN_RATE_LIMIT
        )
    return TranslationError(f"번역하지 못했어요. ({engine} {status})", COOLDOWN_SERVER)
