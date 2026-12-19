"""HTML에서 본문만 뽑아 문단 목록으로 만든다.

1순위 trafilatura, 실패하거나 너무 짧으면 readability로 한 번 더 시도한다.
둘 다 실패하면 ExtractionError를 낸다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import lxml.html
import trafilatura
from readability import Document

MIN_TEXT_LENGTH = 80
BLOCK_TAGS = ("p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "td")
_LANG_RE = re.compile(r"<html[^>]*\blang\s*=\s*[\"']?([A-Za-z]{2,3})", re.IGNORECASE)


class ExtractionError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


@dataclass(frozen=True)
class Article:
    title: str
    paragraphs: list[str]
    lang: str | None


def extract_article(html: str, url: str | None = None) -> Article:
    paragraphs = _with_trafilatura(html, url)
    if _too_short(paragraphs):
        paragraphs = _with_readability(html)
    if _too_short(paragraphs):
        raise ExtractionError("본문을 찾지 못했어요.")
    lang = pick_lang(detect_lang(html), " ".join(paragraphs))
    return Article(title=_title(html), paragraphs=paragraphs, lang=lang)


def detect_lang(html: str) -> str | None:
    match = _LANG_RE.search(html[:5000])
    return match.group(1).lower() if match else None


def pick_lang(html_lang: str | None, text: str) -> str | None:
    """본문 글자로 한중일을 알아낼 수 있으면 그걸 믿고, 아니면 html lang을 쓴다.

    픽시브처럼 html lang이 글의 언어가 아니라 보는 사람의 화면 언어인 사이트가 있다.
    """
    return guess_lang(text) or html_lang


def guess_lang(text: str) -> str | None:
    """글자 종류로 한중일을 대략 추측한다. 라틴 문자 글은 None."""
    sample = text[:3000]
    counts = {"ko": 0, "ja": 0, "zh": 0, "latin": 0}
    for ch in sample:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            counts["ko"] += 1
        elif 0x3040 <= code <= 0x30FF:
            counts["ja"] += 1
        elif 0x4E00 <= code <= 0x9FFF:
            counts["zh"] += 1
        elif ch.isascii() and ch.isalpha():
            counts["latin"] += 1
    cjk = counts["ja"] + counts["zh"]
    if counts["ja"] > 0 and cjk > counts["latin"] and cjk > counts["ko"]:
        return "ja"  # 일본어는 한자와 가나를 섞어 쓴다
    best = max(counts, key=counts.get)
    if counts[best] == 0 or best == "latin":
        return None
    return best


def _too_short(paragraphs: list[str]) -> bool:
    return sum(len(p) for p in paragraphs) < MIN_TEXT_LENGTH


def _with_trafilatura(html: str, url: str | None) -> list[str]:
    try:
        text = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
            deduplicate=True,
        )
    except Exception:
        return []
    return _split_lines(text or "")


def _with_readability(html: str) -> list[str]:
    try:
        summary = Document(html).summary(html_partial=True)
        tree = lxml.html.fromstring(summary)
    except Exception:
        return []
    paragraphs = []
    for el in tree.iter(*BLOCK_TAGS):
        # 중첩된 블록(li 안의 p 등)은 안쪽 것만 쓴다.
        if any(child.tag in BLOCK_TAGS for child in el.iterdescendants()):
            continue
        text = " ".join(el.text_content().split())
        if text:
            paragraphs.append(text)
    return paragraphs


def _title(html: str) -> str:
    try:
        meta = trafilatura.extract_metadata(html)
        if meta and meta.title:
            return meta.title
    except Exception:
        pass
    try:
        return Document(html).short_title() or ""
    except Exception:
        return ""


def _split_lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]
