"""Google Cloud Translation - Basic(v2) 번역 엔진.

문서: https://cloud.google.com/translate/docs/reference/rest/v2/translate
매월 50만 자까지 무료 (월 10달러 크레딧). API 키로 인증한다.
"""

from __future__ import annotations

import httpx

from app.translation.base import (
    COOLDOWN_AUTH,
    COOLDOWN_RATE_LIMIT,
    HttpTranslator,
    QuotaExceededError,
    TranslationError,
    common_error,
)
from app.usage import Meter

URL = "https://translation.googleapis.com/language/translate/v2"


class GoogleTranslator(HttpTranslator):
    name = "google"
    max_texts = 100
    max_chars = 5_000

    def __init__(
        self, api_key: str, client: httpx.AsyncClient | None = None, meter: Meter | None = None
    ) -> None:
        super().__init__(client, meter)
        self._api_key = api_key

    async def send(self, client, texts, target_lang, source_lang):
        payload: dict = {"q": texts, "target": target_lang.lower(), "format": "text"}
        if source_lang:
            payload["source"] = source_lang.lower()
        # 키를 주소(쿼리)에 넣지 않고 헤더로 보낸다 (로그에 남지 않게).
        return await client.post(URL, json=payload, headers={"X-Goog-Api-Key": self._api_key})

    def parse(self, res):
        return [t["translatedText"] for t in res.json()["data"]["translations"]]

    def error_for(self, res):
        reason = _error_reason(res)
        if reason in {"dailyLimitExceeded", "quotaExceeded"}:
            return QuotaExceededError("Google 번역 한도를 다 썼어요.")
        if reason == "userRateLimitExceeded":
            return TranslationError(
                "번역 요청이 너무 많아요. 잠시 뒤에 다시 시도해 주세요.", COOLDOWN_RATE_LIMIT
            )
        if res.status_code == 400 and reason in {"keyInvalid", "badRequest"}:
            if "API key" in res.text:
                return TranslationError("번역 API 키가 올바르지 않아요.", COOLDOWN_AUTH)
        return common_error(res.status_code, self.name)


def _error_reason(res: httpx.Response) -> str | None:
    try:
        return res.json()["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, TypeError, IndexError):
        return None
