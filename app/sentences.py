"""문단을 문장 단위로 나눈다.

pysbd가 지원하는 언어는 pysbd로, 나머지는 문장부호 기준의 단순 규칙으로 나눈다.
"""

from __future__ import annotations

import re
from functools import lru_cache

import pysbd

PYSBD_LANGS = {
    "am", "ar", "bg", "da", "de", "el", "en", "es", "fa", "fr", "hi", "hy", "it",
    "ja", "kk", "mr", "my", "nl", "pl", "ru", "sk", "ur", "zh",
}  # fmt: skip
DEFAULT_LANG = "en"
# 서양 문장부호는 뒤에 공백이 있을 때, 한중일 문장부호는 공백 없이도 나눈다.
_FALLBACK_RE = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])\s*")
# 각주 표시: [1], [a], [citation needed]
_FOOTNOTE_RE = re.compile(r"\[[^\]]{1,30}\]")
_LEADING_FOOTNOTES_RE = re.compile(r"^(?:\[[^\]]{1,30}\]\s*)+")


def _clean(sentence: str) -> str:
    # 문장 분리기가 앞 문장의 각주를 다음 문장 앞에 붙이는 경우가 있어 떼어낸다.
    return _LEADING_FOOTNOTES_RE.sub("", sentence.strip()).strip()


def _is_meaningful(sentence: str) -> bool:
    """각주나 숫자만 있는 줄처럼 번역할 내용이 없는 줄은 뺀다."""
    return any(ch.isalpha() for ch in _FOOTNOTE_RE.sub("", sentence))


@lru_cache(maxsize=32)
def _segmenter(lang: str) -> pysbd.Segmenter:
    return pysbd.Segmenter(language=lang, clean=False)


def split_sentences(paragraph: str, lang: str | None = None) -> list[str]:
    lang = (lang or DEFAULT_LANG).lower()
    if lang in PYSBD_LANGS:
        parts = _segmenter(lang).segment(paragraph)
    else:
        parts = _FALLBACK_RE.split(paragraph)
    cleaned = (_clean(p) for p in parts)
    return [p for p in cleaned if _is_meaningful(p)]


def split_paragraphs(paragraphs: list[str], lang: str | None = None) -> list[list[str]]:
    result = []
    for paragraph in paragraphs:
        sentences = split_sentences(paragraph, lang)
        if sentences:
            result.append(sentences)
    return result
