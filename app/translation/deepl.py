"""DeepL API 번역 엔진.

문서: https://developers.deepl.com/api-reference/translate
무료 키(끝이 :fx)는 api-free.deepl.com, 유료 키는 api.deepl.com을 쓴다. 무료 한도 월 50만 자.
"""

from __future__ import annotations

import httpx

from app.translation.base import HttpTranslator, QuotaExceededError, common_error
from app.usage import Meter

FREE_URL = "https://api-free.deepl.com/v2/translate"
PRO_URL = "https://api.deepl.com/v2/translate"


class DeepLTranslator(HttpTranslator):
    name = "deepl"
    max_texts = 50
    max_chars = 30_000  # 요청 본문 128KiB 제한보다 넉넉히 작게

    def __init__(
        self, api_key: str, client: httpx.AsyncClient | None = None, meter: Meter | None = None
    ) -> None:
        super().__init__(client, meter)
        self._api_key = api_key
        self._url = FREE_URL if api_key.endswith(":fx") else PRO_URL

    async def send(self, client, texts, target_lang, source_lang):
        payload: dict = {"text": texts, "target_lang": _deepl_lang(target_lang)}
        if source_lang:
            payload["source_lang"] = source_lang.upper()
        return await client.post(
            self._url,
            json=payload,
            headers={"Authorization": f"DeepL-Auth-Key {self._api_key}"},
        )

    def parse(self, res):
        return [t["text"] for t in res.json()["translations"]]

    def error_for(self, res):
        if res.status_code == 456:
            return QuotaExceededError("DeepL 무료 번역 한도를 다 썼어요.")
        return common_error(res.status_code, self.name)


def _deepl_lang(lang: str) -> str:
    # DeepL은 영어·포르투갈어 대상 언어에 지역을 붙여야 한다.
    lang = lang.upper()
    return {"EN": "EN-US", "PT": "PT-BR"}.get(lang, lang)
