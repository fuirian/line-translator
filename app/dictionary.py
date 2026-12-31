"""단어장에 넣을 단어의 뜻 찾기.

1. Azure Translator 사전 조회(Dictionary Lookup): 품사별로 여러 뜻을 준다.
   번역과 같은 키·같은 무료 한도(월 200만 자)를 쓰고, 영어 ↔ 다른 언어 짝만 된다.
   문서: https://learn.microsoft.com/azure/ai-services/translator/text-translation/reference/v3/dictionary-lookup
2. 사전에 없거나(숙어, 고유명사, 영어가 아닌 원문) Azure 키가 없으면
   지금 쓰는 번역 엔진으로 단어를 번역한 결과를 뜻으로 쓴다.
3. 둘 다 안 되면 뜻을 비워 두고, 사용자가 단어장에서 직접 적는다.

외부 사전 데이터(Wiktionary 등)를 내려받아 두지는 않는다 (용량·라이선스 관리 부담).
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import dataclass, field

import httpx

from app.translation.azure import is_quota_exceeded
from app.translation.base import TIMEOUT, TranslationError, Translator
from app.usage import Meter

logger = logging.getLogger(__name__)

LOOKUP_URL = "https://api.cognitive.microsofttranslator.com/dictionary/lookup"
MAX_WORD_LENGTH = 100  # Azure 사전 조회 한 단어 최대 길이
MAX_SENSES = 5  # 뜻은 많이 써도 다섯 개까지만

POS_LABELS = {
    "NOUN": "명사",
    "VERB": "동사",
    "ADJ": "형용사",
    "ADV": "부사",
    "PRON": "대명사",
    "PREP": "전치사",
    "CONJ": "접속사",
    "DET": "한정사",
    "MODAL": "조동사",
}


@dataclass
class Sense:
    text: str
    pos: str | None = None  # 한국어 품사 이름 (예: "동사")


@dataclass
class Meaning:
    senses: list[Sense] = field(default_factory=list)
    source: str = "none"  # "dictionary" | "translation" | "none"

    def as_text(self) -> str:
        """단어장에 저장할 한 줄: '날다, 비행하다 (동사) · 파리 (명사)'."""
        groups: dict[str | None, list[str]] = {}
        for sense in self.senses:
            groups.setdefault(sense.pos, []).append(sense.text)
        parts = []
        for pos, texts in groups.items():
            joined = ", ".join(texts)
            parts.append(f"{joined} ({pos})" if pos else joined)
        return " · ".join(parts)


class AzureDictionary:
    def __init__(
        self,
        api_key: str,
        region: str | None = None,
        client: httpx.AsyncClient | None = None,
        meter: Meter | None = None,
    ) -> None:
        self._api_key = api_key
        self._region = region
        self._client = client
        self._meter = meter  # 번역과 같은 한도라 "azure"로 센다

    async def lookup(self, word: str, source_lang: str, target_lang: str) -> list[Sense]:
        """사전에 없으면 빈 목록. 영어가 아닌 짝은 부르지 않는다."""
        if "en" not in (source_lang, target_lang) or source_lang == target_lang:
            return []
        params = {"api-version": "3.0", "from": source_lang, "to": target_lang}
        headers = {"Ocp-Apim-Subscription-Key": self._api_key}
        if self._region:
            headers["Ocp-Apim-Subscription-Region"] = self._region
        client = self._client or httpx.AsyncClient(timeout=TIMEOUT)
        try:
            res = await client.post(
                LOOKUP_URL, params=params, headers=headers, json=[{"Text": word}]
            )
        except httpx.HTTPError as exc:
            raise TranslationError("사전 서버에 연결하지 못했어요.") from exc
        finally:
            if self._client is None:
                await client.aclose()
        if res.status_code != 200:
            if self._meter and is_quota_exceeded(res):
                await self._meter.exhausted("azure")
            raise TranslationError(f"사전을 찾지 못했어요. (azure {res.status_code})")
        if self._meter:
            await self._meter.used("azure", len(word))
        try:
            items = res.json()[0]["translations"]
            senses = [
                Sense(text=item["displayTarget"], pos=POS_LABELS.get(item.get("posTag")))
                for item in sorted(items, key=lambda i: -float(i.get("confidence", 0)))
            ]
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise TranslationError("사전 결과가 올바르지 않아요.") from exc
        # 같은 뜻이 품사만 달리 여러 번 나오면 하나만 둔다.
        seen, unique = set(), []
        for sense in senses:
            if sense.text not in seen:
                seen.add(sense.text)
                unique.append(sense)
        return unique[:MAX_SENSES]


# 드래그할 때마다 사전을 부르므로 찾은 뜻을 잠깐 기억해 둔다.
# 단어 뜻은 번역본이 아니라서 사용자끼리 공유해도 된다.
CACHE_SIZE = 5000
_cache: OrderedDict[tuple[str, str | None, str], Meaning] = OrderedDict()


def clear_cache() -> None:
    _cache.clear()


async def find_meaning(
    word: str,
    source_lang: str | None,
    target_lang: str,
    dictionary: AzureDictionary | None,
    translator: Translator | None,
) -> Meaning:
    """사전 → 번역 순서로 뜻을 찾는다. 실패해도 예외 없이 빈 뜻을 돌려준다."""
    key = (word, (source_lang or "").lower() or None, target_lang)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    meaning = await _find_meaning(word, source_lang, target_lang, dictionary, translator)
    if meaning.senses:  # 실패한 결과는 기억하지 않는다 (한도 초과가 풀리면 다시 찾게)
        _cache[key] = meaning
        if len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return meaning


async def _find_meaning(
    word: str,
    source_lang: str | None,
    target_lang: str,
    dictionary: AzureDictionary | None,
    translator: Translator | None,
) -> Meaning:
    source = (source_lang or "").lower().split("-")[0] or None
    word = word.replace("’", "'")  # 굽은 따옴표(Australia’s)는 사전이 모른다
    if dictionary is not None and source:
        for candidate in _lookup_forms(word):
            try:
                senses = await dictionary.lookup(candidate, source, target_lang)
            except TranslationError as exc:
                logger.warning("사전 조회 실패: %s", exc)
                break
            if senses:
                return Meaning(senses=senses, source="dictionary")
    if translator is not None and source != target_lang:
        try:
            [translated] = await translator.translate([word], target_lang, source)
        except (TranslationError, ValueError) as exc:
            logger.warning("단어 번역 실패: %s", exc)
        else:
            if translated.strip() and translated.strip().lower() != word.lower():
                return Meaning(senses=[Sense(text=translated.strip())], source="translation")
    return Meaning()


def _lookup_forms(word: str) -> list[str]:
    """사전에서 찾아볼 형태: 그대로, 그리고 문장 첫 글자라 대문자가 된 경우 소문자로."""
    forms = [word]
    if word[:1].isupper() and word[1:].islower():
        forms.append(word.lower())
    return forms
