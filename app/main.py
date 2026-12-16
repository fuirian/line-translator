from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.extract import ExtractionError, extract_article
from app.fetcher import FetchError, fetch_html
from app.sentences import split_paragraphs
from app.store import Content, Link, LinkStore
from app.translation import TranslationError, build_translator
from app.url_validation import InvalidUrlError, normalize_url

BASE_DIR = Path(__file__).resolve().parent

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

    link = store.add(normalized)
    return RedirectResponse(request.url_for("link_detail", link_id=link.id), status_code=303)


@app.get("/links/{link_id}", response_class=HTMLResponse, name="link_detail")
async def link_detail(request: Request, link_id: str) -> HTMLResponse:
    link = store.get(link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="링크를 찾을 수 없어요.")

    error = None
    if link.content is None:
        try:
            link.content = await load_content(link)
        except (FetchError, ExtractionError) as exc:
            error = str(exc)

    target_lang = app.state.target_lang
    translator = app.state.translator
    translation_error = None
    if link.content is not None and translator is not None:
        try:
            await translate_content(link.content, translator, target_lang)
        except TranslationError as exc:
            translation_error = str(exc)

    translations = link.content.translations.get(target_lang) if link.content else None
    return templates.TemplateResponse(
        request,
        "link_detail.html",
        {
            "link": link,
            "content": link.content,
            "error": error,
            "lines": _pair_lines(link.content, translations),
            "translations_enabled": translator is not None,
            "translation_error": translation_error,
            "target_lang": target_lang,
        },
    )


async def load_content(link: Link) -> Content:
    page = await app.state.fetch_html(link.url)
    # 본문 추출과 문장 분리는 CPU 작업이라 스레드에서 돌린다.
    article = await run_in_threadpool(extract_article, page.html, page.url)
    paragraphs = await run_in_threadpool(split_paragraphs, article.paragraphs, article.lang)
    return Content(title=article.title, lang=article.lang, paragraphs=paragraphs)


async def translate_content(content: Content, translator, target_lang: str) -> None:
    if target_lang in content.translations:
        return
    if content.lang and content.lang == target_lang:
        return  # 원문이 이미 대상 언어면 번역하지 않는다 (비용 절약)
    sentences = [s for p in content.paragraphs for s in p]
    translated = iter(await translator.translate(sentences, target_lang))
    content.translations[target_lang] = [[next(translated) for _ in p] for p in content.paragraphs]


def _pair_lines(content: Content | None, translations: list[list[str]] | None):
    """화면용: 문단마다 (번호, 원문, 번역) 목록."""
    if content is None:
        return []
    result, n = [], 0
    for i, paragraph in enumerate(content.paragraphs):
        rows = []
        for j, original in enumerate(paragraph):
            n += 1
            rows.append((n, original, translations[i][j] if translations else None))
        result.append(rows)
    return result
