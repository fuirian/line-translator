"""Microsoft Azure AI Translator 번역 엔진 (Text Translation v3).

문서: https://learn.microsoft.com/azure/ai-services/translator/text-translation/reference/v3/translate
단어 정렬(includeAlignment)도 받는다. 영어 ↔ 대부분 언어만 되고,
자주 쓰는 짧은 문장은 빈 값일 수 있다.
무료 등급(F0)은 월 200만 자. 요청 하나에 최대 1,000개 문장, 5만 자.
F0은 분당 약 3만 3천 자를 넘으면 429를 돌려주므로 요청을 작게 나눈다.
"""

from __future__ import annotations

import httpx

from app.translation.base import (
    HttpTranslator,
    QuotaExceededError,
    Translated,
    common_error,
)
from app.usage import Meter

URL = "https://api.cognitive.microsofttranslator.com/translate"


class AzureTranslator(HttpTranslator):
    name = "azure"
    max_texts = 100
    max_chars = 10_000

    def __init__(
        self,
        api_key: str,
        region: str | None = None,
        client: httpx.AsyncClient | None = None,
        meter: Meter | None = None,
    ) -> None:
        super().__init__(client, meter)
        self._api_key = api_key
        self._region = region

    async def send(self, client, texts, target_lang, source_lang):
        params = {
            "api-version": "3.0",
            "to": _azure_lang(target_lang),
            "textType": "plain",
            # 단어 정렬: 원문에서 고른 단어가 번역문의 어디에 해당하는지 (추가 요금 없음)
            "includeAlignment": "true",
        }
        if source_lang:
            params["from"] = _azure_lang(source_lang)
        headers = {"Ocp-Apim-Subscription-Key": self._api_key}
        if self._region:
            headers["Ocp-Apim-Subscription-Region"] = self._region
        return await client.post(
            URL, params=params, headers=headers, json=[{"Text": t} for t in texts]
        )

    def parse(self, res):
        return [t.text for t in self.parse_detailed(res)]

    def parse_detailed(self, res):
        result = []
        for item in res.json():
            translation = item["translations"][0]
            proj = (translation.get("alignment") or {}).get("proj") or None
            result.append(Translated(translation["text"], proj))
        return result

    def error_for(self, res):
        if is_quota_exceeded(res):
            return QuotaExceededError("Azure 무료 번역 한도를 다 썼어요.")
        return common_error(res.status_code, self.name)


def is_quota_exceeded(res: httpx.Response) -> bool:
    """이번 달 한도를 다 썼다는 응답인지. 1분 제한(429)이나 키 오류(401, 403)와 구분한다.

    문서의 403001 말고 "Out of call volume quota ..." 문구로 올 때도 있다.
    """
    if res.status_code not in (403, 429):
        return False
    return _error_code(res) == 403001 or "out of call volume quota" in res.text.lower()


def _error_code(res: httpx.Response) -> int | None:
    try:
        return int(res.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return None


def _azure_lang(lang: str) -> str:
    # Azure는 중국어 간체/번체를 구분한다.
    lang = lang.lower()
    return {"zh": "zh-Hans"}.get(lang, lang)
