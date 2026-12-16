from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.extract import ExtractionError, extract_article
from app.fetcher import FetchError, fetch_html
from app.sentences import split_paragraphs
from app.store import Content, Link, LinkStore
from app.url_validation import InvalidUrlError, normalize_url

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="한 줄 번역기")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
store = LinkStore()
# 테스트에서 바꿔 끼울 수 있게 앱 상태에 둔다.
app.state.fetch_html = fetch_html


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

    return templates.TemplateResponse(
        request, "link_detail.html", {"link": link, "content": link.content, "error": error}
    )


async def load_content(link: Link) -> Content:
    page = await app.state.fetch_html(link.url)
    # 본문 추출과 문장 분리는 CPU 작업이라 스레드에서 돌린다.
    article = await run_in_threadpool(extract_article, page.html, page.url)
    paragraphs = await run_in_threadpool(split_paragraphs, article.paragraphs, article.lang)
    return Content(title=article.title, lang=article.lang, paragraphs=paragraphs)
