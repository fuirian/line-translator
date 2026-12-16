from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.config import get_settings
from app.extract import ExtractionError, extract_article
from app.fetcher import FetchError, fetch_html
from app.sentences import split_paragraphs
from app.store import Content, Link, LinkStore
from app.translation import TranslationError, build_translator
from app.url_validation import InvalidUrlError, normalize_url

BASE_DIR = Path(__file__).resolve().parent
VISITOR_COOKIE = "lt_visitor"
VISITOR_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
MAX_SENTENCES_PER_REQUEST = 200

app = FastAPI(title="한 줄 번역기")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
store = LinkStore()
settings = get_settings()
# 테스트에서 바꿔 끼울 수 있게 앱 상태에 둔다.
app.state.fetch_html = fetch_html
app.state.translator = build_translator(settings)
app.state.target_lang = settings.target_lang


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html", {"url": "", "error": None})


@app.post("/links", response_class=HTMLResponse)
def register_link(request: Request, url: str = Form("")):
    try:
        normalized = normalize_url(url)
    except InvalidUrlError as exc:
        return templates.TemplateResponse(
            request,
            "index.html",
            {"url": url, "error": str(exc)},
            status_code=400,
        )

    # 가입 없이도 내가 등록한 링크와 번역은 나만 보도록 방문자 쿠키로 구분한다.
    visitor = request.cookies.get(VISITOR_COOKIE) or secrets.token_urlsafe(24)
    link = store.add(normalized, owner=visitor)
    response = RedirectResponse(request.url_for("link_detail", link_id=link.id), status_code=303)
    response.set_cookie(
        VISITOR_COOKIE,
        visitor,
        max_age=VISITOR_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@app.get("/links/{link_id}", response_class=HTMLResponse, name="link_detail")
async def link_detail(request: Request, link_id: str) -> HTMLResponse:
    link = store.get(link_id, request.cookies.get(VISITOR_COOKIE))
    if link is None:
        raise HTTPException(status_code=404, detail="링크를 찾을 수 없어요.")

    error = None
    if link.content is None:
        try:
            link.content = await load_content(link)
        except (FetchError, ExtractionError) as exc:
            error = str(exc)

    target_lang = app.state.target_lang
    translations = link.content.translations.get(target_lang, {}) if link.content else {}
    return templates.TemplateResponse(
        request,
        "link_detail.html",
        {
            "link": link,
            "content": link.content,
            "error": error,
            "lines": _pair_lines(link.content, translations),
            "translations_enabled": app.state.translator is not None,
            "target_lang": target_lang,
        },
    )


class TranslateRequest(BaseModel):
    indices: list[int] = Field(min_length=1, max_length=MAX_SENTENCES_PER_REQUEST)


@app.post("/links/{link_id}/translations", name="translate_sentences")
async def translate_sentences(
    request: Request, link_id: str, body: TranslateRequest
) -> JSONResponse:
    """요청한 문장만 번역해서 돌려준다. 이미 번역한 문장은 다시 번역하지 않는다."""
    link = store.get(link_id, request.cookies.get(VISITOR_COOKIE))
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    count = link.content.sentence_count
    if any(i < 0 or i >= count for i in body.indices):
        return _json_error(400, "잘못된 문장 번호예요.")
    translator = app.state.translator
    if translator is None:
        return _json_error(503, "번역 API 키가 설정되지 않았어요.")

    target_lang = app.state.target_lang
    try:
        result = await translate_content(link.content, translator, target_lang, body.indices)
    except TranslationError as exc:
        return _json_error(502, str(exc))
    return JSONResponse({"translations": {str(i): t for i, t in result.items()}})


def _json_error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


async def load_content(link: Link) -> Content:
    page = await app.state.fetch_html(link.url)
    # 본문 추출과 문장 분리는 CPU 작업이라 스레드에서 돌린다.
    article = await run_in_threadpool(extract_article, page.html, page.url)
    paragraphs = await run_in_threadpool(split_paragraphs, article.paragraphs, article.lang)
    return Content(title=article.title, lang=article.lang, paragraphs=paragraphs)


async def translate_content(
    content: Content, translator, target_lang: str, indices: list[int]
) -> dict[int, str]:
    sentences = content.sentences
    wanted = list(dict.fromkeys(indices))
    if content.lang and content.lang == target_lang:
        # 원문이 이미 대상 언어면 번역하지 않는다 (비용 절약)
        return {i: sentences[i] for i in wanted}

    saved = content.translations.setdefault(target_lang, {})
    missing = [i for i in wanted if i not in saved]
    if missing:
        translated = await translator.translate([sentences[i] for i in missing], target_lang)
        saved.update(zip(missing, translated, strict=True))
    return {i: saved[i] for i in wanted}


def _pair_lines(content: Content | None, translations: dict[int, str]):
    """화면용: 문단마다 (문장 번호, 원문, 저장된 번역 또는 None) 목록."""
    if content is None:
        return []
    result, n = [], 0
    for paragraph in content.paragraphs:
        rows = []
        for original in paragraph:
            rows.append((n, original, translations.get(n)))
            n += 1
        result.append(rows)
    return result
