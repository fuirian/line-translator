from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.store import LinkStore
from app.url_validation import InvalidUrlError, normalize_url

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="한 줄 번역기")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
store = LinkStore()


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
def link_detail(request: Request, link_id: str) -> HTMLResponse:
    link = store.get(link_id)
    if link is None:
        raise HTTPException(status_code=404, detail="링크를 찾을 수 없어요.")
    return templates.TemplateResponse(request, "link_detail.html", {"link": link})
