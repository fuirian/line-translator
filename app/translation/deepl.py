"""DeepL API 번역 엔진.

문서: https://developers.deepl.com/api-reference/translate
무료 키(끝이 :fx)는 api-free.deepl.com, 유료 키는 api.deepl.com을 쓴다.
"""

from __future__ import annotations

import asyncio

import httpx

from app.translation.base import TranslationError

FREE_URL = "https://api-free.deepl.com/v2/translate"
PRO_URL = "https://api.deepl.com/v2/translate"
MAX_TEXTS_PER_REQUEST = 50
MAX_CHARS_PER_REQUEST = 30_000  # 요청 본문 128KiB 제한보다 넉넉히 작게
MAX_CONCURRENT_REQUESTS = 3
TIMEOUT = httpx.Timeout(30.0, connect=5.0)

_ERRORS = {
    403: "번역 API 키가 올바르지 않아요.",
    429: "번역 요청이 너무 많아요. 잠시 뒤에 다시 시도해 주세요.",
    456: "이번 달 무료 번역 한도를 다 썼어요.",
}


class DeepLTranslator:
    name = "deepl"

    def __init__(self, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._url = FREE_URL if api_key.endswith(":fx") else PRO_URL
        self._client = client

    async def translate(
        self, texts: list[str], target_lang: str, source_lang: str | None = None
    ) -> list[str]:
        if not texts:
            return []
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

        async def run(batch: list[str]) -> list[str]:
            async with semaphore:
                return await self._request(client, batch, target_lang, source_lang)

        client = self._client or httpx.AsyncClient(timeout=TIMEOUT)
        try:
            results = await asyncio.gather(*(run(b) for b in _batches(texts)))
        finally:
            if self._client is None:
                await client.aclose()
        return [text for batch in results for text in batch]

    async def _request(
        self,
        client: httpx.AsyncClient,
        texts: list[str],
        target_lang: str,
        source_lang: str | None,
    ) -> list[str]:
        payload: dict = {"text": texts, "target_lang": _deepl_lang(target_lang)}
        if source_lang:
            payload["source_lang"] = source_lang.upper()
        try:
            res = await client.post(
                self._url,
                json=payload,
                headers={"Authorization": f"DeepL-Auth-Key {self._api_key}"},
            )
        except httpx.HTTPError as exc:
            raise TranslationError("번역 서버에 연결하지 못했어요.") from exc

        if res.status_code != 200:
            message = _ERRORS.get(res.status_code, f"번역하지 못했어요. (DeepL {res.status_code})")
            raise TranslationError(message)

        translations = res.json().get("translations", [])
        if len(translations) != len(texts):
            raise TranslationError("번역 결과가 올바르지 않아요.")
        return [t["text"] for t in translations]


def _deepl_lang(lang: str) -> str:
    # DeepL은 영어·포르투갈어 대상 언어에 지역을 붙여야 한다.
    lang = lang.upper()
    return {"EN": "EN-US", "PT": "PT-BR"}.get(lang, lang)


def _batches(texts: list[str]) -> list[list[str]]:
    batches: list[list[str]] = []
    current: list[str] = []
    size = 0
    for text in texts:
        if current and (
            len(current) >= MAX_TEXTS_PER_REQUEST or size + len(text) > MAX_CHARS_PER_REQUEST
        ):
            batches.append(current)
            current, size = [], 0
        current.append(text)
        size += len(text)
    if current:
        batches.append(current)
    return batches
