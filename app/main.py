from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import auth
from app.config import get_settings
from app.db import Database
from app.dictionary import AzureDictionary, find_meaning
from app.extract import ExtractionError, extract_article, guess_lang, pick_lang
from app.fetcher import FetchError, fetch_html
from app.library import LibraryError, LibraryStore
from app.saved import SavedError, SavedSentenceStore
from app.sentences import split_paragraphs
from app.speech import MAX_SPEECH_CHARS, MEDIA_TYPE, AzureSpeaker, SpeechError, is_speakable
from app.store import IMPORT_OWNER_PREFIX, Content, Link, LinkStore
from app.translation import TranslationError, build_translator, translate_detailed
from app.translation.azure import AzureTranslator
from app.url_validation import InvalidUrlError, normalize_url
from app.usage import UsageStore
from app.vocab import VocabError, VocabStore, clean_word

BASE_DIR = Path(__file__).resolve().parent
VISITOR_COOKIE = "lt_visitor"
VISITOR_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
MAX_SENTENCES_PER_REQUEST = 200
# 글 제목의 번역은 문장 번역과 같은 표에 이 번호로 저장한다 (문장 번호는 0부터).
TITLE_INDEX = -1
# 북마클릿으로 보낸 페이지 HTML 최대 크기, 붙여넣기 글 최대 길이
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_PASTE_CHARS = 200_000
IMPORT_CLAIM_TTL = timedelta(hours=1)

app = FastAPI(title="한 줄 번역기")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


def _asset_versions() -> dict[str, str]:
    """정적 파일 내용 해시. 주소 뒤에 ?v=로 붙여서, 파일이 바뀌면 브라우저가 새로 받게 한다."""
    return {
        path.relative_to(BASE_DIR / "static").as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()[:10]
        for path in (BASE_DIR / "static").rglob("*")
        if path.is_file()
    }


_ASSET_VERSIONS = _asset_versions()


def asset_url(request: Request, path: str) -> str:
    url = request.url_for("static", path=path)
    version = _ASSET_VERSIONS.get(path)
    return str(url.include_query_params(v=version)) if version else str(url)


templates.env.globals["asset_url"] = asset_url
KST = timezone(timedelta(hours=9))


def kst_date(value: datetime) -> str:
    """한국 날짜. SQLite는 시간대를 저장하지 않아서 UTC로 본다."""
    local = (value if value.tzinfo else value.replace(tzinfo=UTC)).astimezone(KST)
    return f"{local.year}년 {local.month}월 {local.day}일"


def host(url: str) -> str:
    """출처로 보여줄 사이트 이름."""
    return (urlsplit(url).hostname or url).removeprefix("www.")


templates.env.filters["kst_date"] = kst_date
templates.env.filters["host"] = host
templates.env.tests["speakable"] = is_speakable
settings = get_settings()
# 테스트에서 바꿔 끼울 수 있게 앱 상태에 둔다.
app.state.fetch_html = fetch_html
# 엔진별 이번 달 사용량 (무료 한도 알림용)
usage = UsageStore(lambda: app.state.db)
app.state.translator = build_translator(settings, usage)
app.state.target_lang = settings.target_lang
# 단어 정렬(원문 단어 ↔ 번역문 위치)은 Azure만 준다. 정렬 없는 예전 번역을 다시 번역할 때 쓴다.
app.state.aligner = (
    AzureTranslator(settings.azure_translator_key, settings.azure_translator_region, meter=usage)
    if settings.azure_translator_key
    else None
)
# 단어 뜻 사전 조회는 Azure 키가 있을 때만 (없으면 번역 엔진으로 단어를 번역한다)
app.state.dictionary = (
    AzureDictionary(settings.azure_translator_key, settings.azure_translator_region, meter=usage)
    if settings.azure_translator_key
    else None
)
# 읽어주기(유료 회원)는 음성 키와 지역이 모두 있을 때만 켠다
app.state.speaker = (
    AzureSpeaker(settings.azure_speech_key, settings.azure_speech_region, meter=usage)
    if settings.azure_speech_key and settings.azure_speech_region
    else None
)
# 관리자: 결제 없이 유료 기능을 모두 쓴다
app.state.admin_emails = settings.admin_emails
# 정기 확인이 /status/quota를 읽을 때 쓰는 토큰의 SHA-256 (토큰 자체는 서버에도 두지 않는다)
app.state.quota_token_sha256 = settings.quota_token_sha256
# 키가 있어서 한도를 지켜볼 엔진
app.state.metered_engines = [
    name
    for name, key in (
        ("azure", settings.azure_translator_key),
        ("deepl", settings.deepl_api_key),
        ("google", settings.google_translate_api_key),
        ("speech", settings.azure_speech_key and settings.azure_speech_region),
    )
    if key
]
app.state.db = Database(settings.database_url)
app.state.db.migrate()
store = LinkStore(lambda: app.state.db)
vocab = VocabStore(lambda: app.state.db)
saved_sentences = SavedSentenceStore(lambda: app.state.db)
library = LibraryStore(lambda: app.state.db)


def _cookie_options(request: Request) -> dict:
    return {"httponly": True, "samesite": "lax", "secure": request.url.scheme == "https"}


def _wants_html(request: Request) -> bool:
    """브라우저가 주소로 연 페이지인지 (fetch로 부른 API가 아닌지)."""
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    """주소로 연 페이지의 오류는 한국어 안내 화면으로, API 오류는 UTF-8 JSON으로 보낸다.

    charset이 없는 JSON은 사파리가 한글을 깨뜨려 보여준다.
    """
    if _wants_html(request):
        message = exc.detail if isinstance(exc.detail, str) and exc.status_code < 500 else None
        if exc.status_code == 404 and message in (None, "Not Found"):
            message = "페이지를 찾을 수 없어요."
        return templates.TemplateResponse(
            request,
            "error.html",
            {"message": message or "문제가 생겼어요. 잠시 뒤 다시 시도해 주세요."},
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )
    return _json_error(exc.status_code, exc.detail, getattr(exc, "headers", None))


@app.middleware("http")
async def load_user(request: Request, call_next):
    """로그인 세션 쿠키로 현재 사용자를 찾아 request.state.user에 둔다 (비회원이면 None)."""
    token = request.cookies.get(auth.SESSION_COOKIE)
    request.state.user = await run_in_threadpool(auth.user_for_session, app.state.db, token)
    return await call_next(request)


def owner_of(request: Request) -> str | None:
    """링크 주인 식별자. 로그인했으면 계정, 아니면 방문자 쿠키."""
    user = request.state.user
    if user is not None:
        return f"user:{user.id}"
    return request.cookies.get(VISITOR_COOKIE)


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    """배포 서비스(Render)의 상태 확인용. DB를 건드리지 않아서 Neon을 깨우지 않는다."""
    return {"status": "ok"}


@app.get("/status/quota", include_in_schema=False)
def quota_status(request: Request) -> dict:
    """엔진별 이번 달 무료 한도 상태. 정기 확인이 읽고 80%·소진 때 관리자에게 알린다.

    관리자로 로그인했거나 `Authorization: Bearer <토큰>`이 맞아야 하고, 아니면 없는 페이지로 보인다.
    """
    if not is_admin(request.state.user) and not _has_quota_token(request):
        raise HTTPException(status_code=404)
    return {"month": usage.month(), "engines": usage.snapshot(app.state.metered_engines)}


def _has_quota_token(request: Request) -> bool:
    expected = app.state.quota_token_sha256
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if not expected or scheme.lower() != "bearer" or not token:
        return False
    actual = hashlib.sha256(token.strip().encode()).hexdigest()
    return secrets.compare_digest(actual, expected.lower())


def _index(request: Request, status_code: int = 200, **values) -> HTMLResponse:
    context = {"url": "", "error": None, "title": "", "text": "", "text_error": None}
    context.update(values)
    return templates.TemplateResponse(request, "index.html", context, status_code=status_code)


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    return _index(request)


def _new_link_owner(request: Request) -> tuple[str, str | None]:
    """새 링크의 주인과, 응답에 심을 방문자 쿠키 값(비회원일 때만)."""
    user = request.state.user
    if user is not None:
        return f"user:{user.id}", None
    # 가입 없이도 내가 등록한 링크와 번역은 나만 보도록 방문자 쿠키로 구분한다.
    visitor = request.cookies.get(VISITOR_COOKIE) or secrets.token_urlsafe(24)
    return visitor, visitor


def _redirect_to_link(request: Request, link_id: str, visitor: str | None):
    response = RedirectResponse(request.url_for("link_detail", link_id=link_id), status_code=303)
    if visitor:
        response.set_cookie(
            VISITOR_COOKIE, visitor, max_age=VISITOR_COOKIE_MAX_AGE, **_cookie_options(request)
        )
    return response


@app.post("/links", response_class=HTMLResponse)
def register_link(request: Request, url: str = Form("")):
    try:
        normalized = normalize_url(url)
    except InvalidUrlError as exc:
        return _index(request, status_code=400, url=url, error=str(exc))

    owner, visitor = _new_link_owner(request)
    link = store.add(normalized, owner=owner)
    return _redirect_to_link(request, link.id, visitor)


@app.post("/texts", response_class=HTMLResponse, name="paste_text")
async def paste_text(request: Request, title: str = Form(""), text: str = Form("")):
    """링크 대신 글을 직접 붙여넣어 읽는다 (서버가 접속할 수 없는 사이트용)."""
    text = text.strip()
    title = title.strip()[:200]
    if not text:
        return _index(request, status_code=400, title=title, text_error="글을 붙여넣어 주세요.")
    if len(text) > MAX_PASTE_CHARS:
        return _index(
            request,
            status_code=400,
            title=title,
            text_error=f"글이 너무 길어요. {MAX_PASTE_CHARS:,}자까지 붙여넣을 수 있어요.",
        )
    lines = [line.strip() for line in text.splitlines()]
    lang = guess_lang(text)
    paragraphs = await run_in_threadpool(split_paragraphs, [x for x in lines if x], lang)
    if not paragraphs:
        return _index(
            request, status_code=400, title=title, text=text, text_error="문장을 찾지 못했어요."
        )
    content = Content(title=title or "붙여넣은 글", lang=lang, paragraphs=paragraphs)
    owner, visitor = _new_link_owner(request)
    link = await run_in_threadpool(store.add, "", owner, content)
    return _redirect_to_link(request, link.id, visitor)


def bookmarklet_code(request: Request) -> str:
    """읽던 페이지의 HTML을 우리 /import로 보내는 북마클릿.

    사이트가 서버의 접속을 막아도, 사용자의 브라우저가 이미 받은 페이지를 보내므로 읽을 수 있다.
    """
    action = json.dumps(str(request.url_for("import_page")))
    return (
        "javascript:(()=>{const f=document.createElement('form');"
        f"f.method='post';f.action={action};f.enctype='multipart/form-data';"
        "f.acceptCharset='utf-8';f.style.display='none';"
        "const a=(n,v)=>{const t=document.createElement('textarea');t.name=n;t.value=v;"
        "f.appendChild(t)};a('url',location.href);"
        "a('html',document.documentElement.outerHTML);"
        "document.body.appendChild(f);f.submit()})()"
    )


@app.get("/bookmarklet", response_class=HTMLResponse, name="bookmarklet")
def bookmarklet_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "bookmarklet.html",
        {"code": bookmarklet_code(request), "own_page": "own_page" in request.query_params},
    )


def _is_own_page(request: Request, url: str) -> bool:
    """우리 사이트의 페이지 주소인지."""
    try:
        return urlsplit(url.strip()).netloc.lower() == request.url.netloc.lower()
    except ValueError:
        return False


@app.post("/import", response_class=HTMLResponse, name="import_page")
async def import_page(request: Request):
    """북마클릿이 보낸 페이지를 받는다.

    다른 사이트에서 온 POST라 쿠키(SameSite=Lax)가 붙지 않는다. 그래서 임시 주인으로 저장하고,
    쿠키가 붙는 GET /import/{token}으로 보내서 거기서 진짜 주인에게 옮긴다.
    """
    try:
        form = await request.form(max_part_size=MAX_IMPORT_BYTES)
    except StarletteHTTPException:
        # 너무 큰 필드는 Starlette가 400으로 막는다
        return _index(request, status_code=413, error="페이지가 너무 커서 가져올 수 없어요.")
    url, html = form.get("url"), form.get("html")
    if not isinstance(url, str) or not isinstance(html, str) or not html.strip():
        return _index(request, status_code=400, error="페이지 내용을 받지 못했어요.")
    if _is_own_page(request, url):
        # 설치 안내나 번역 화면에서 누른 것. 우리 화면을 번역하지 않고 쓰는 방법을 알려준다.
        guide = request.url_for("bookmarklet").include_query_params(own_page=1)
        return RedirectResponse(guide, status_code=303)
    try:
        normalized = normalize_url(url)
    except InvalidUrlError as exc:
        return _index(request, status_code=400, error=str(exc))
    try:
        content = await content_from_html(html, normalized)
    except ExtractionError as exc:
        return _index(request, status_code=400, url=normalized, error=str(exc))

    token = secrets.token_urlsafe(24)
    now = datetime.now(UTC)
    await run_in_threadpool(store.delete_unclaimed, IMPORT_OWNER_PREFIX, now - IMPORT_CLAIM_TTL)
    await run_in_threadpool(store.add, normalized, IMPORT_OWNER_PREFIX + token, content)
    return RedirectResponse(request.url_for("claim_import", token=token), status_code=303)


@app.get("/import/{token}", name="claim_import")
async def claim_import(request: Request, token: str):
    owner, visitor = _new_link_owner(request)
    since = datetime.now(UTC) - IMPORT_CLAIM_TTL
    link_id = await run_in_threadpool(store.claim, IMPORT_OWNER_PREFIX + token, owner, since)
    if link_id is None:
        raise HTTPException(status_code=404, detail="가져온 글을 찾을 수 없어요.")
    return _redirect_to_link(request, link_id, visitor)


@app.get("/links/{link_id}", response_class=HTMLResponse, name="link_detail")
async def link_detail(request: Request, link_id: str) -> HTMLResponse:
    owner = owner_of(request)
    link = await run_in_threadpool(store.get, link_id, owner)
    if link is None:
        # 다른 브라우저(예: 카카오톡에서 연 글을 사파리로)에서 연 주소일 수 있다.
        # 이미 복사해 둔 것이 있으면 그리로, 아니면 이 브라우저로 가져올지 묻는다.
        # 링크 미리 보기 봇이 GET만으로 복사본을 만들지 않게 복사는 POST로 한다.
        if copy_id := await run_in_threadpool(store.find_copy, link_id, owner):
            return RedirectResponse(request.url_for("link_detail", link_id=copy_id))
        if not await run_in_threadpool(store.exists, link_id):
            raise HTTPException(status_code=404, detail="링크를 찾을 수 없어요.")
        return templates.TemplateResponse(
            request, "open_elsewhere.html", {"link_id": link_id}, status_code=200
        )

    error = None
    if link.content is None:
        try:
            link.content = await load_content(link)
        except (FetchError, ExtractionError) as exc:
            error = str(exc)
        else:
            await run_in_threadpool(store.save_content, link.id, link.content)
    elif (lang := _corrected_lang(link.content)) != link.content.lang:
        # 예전에 html lang만 믿고 잘못 저장된 글(예: 픽시브 일본어가 ko)을 고친다
        link.content.lang = lang
        await run_in_threadpool(store.save_content, link.id, link.content)

    target_lang = app.state.target_lang
    translations = (
        await run_in_threadpool(store.translations, link.id, target_lang) if link.content else {}
    )
    alignments = (
        await run_in_threadpool(store.alignments, link.id, target_lang) if link.content else {}
    )
    user = request.state.user
    saved = (
        await run_in_threadpool(saved_sentences.saved_indices, user.id, link.id)
        if user and link.content
        else set()
    )
    library_item = (
        await run_in_threadpool(library.find, user.id, link.id) if user and link.content else None
    )
    return templates.TemplateResponse(
        request,
        "link_detail.html",
        {
            "link": link,
            "content": link.content,
            "error": error,
            "lines": _pair_lines(link.content, translations, alignments),
            "title_translation": translations.get(TITLE_INDEX),
            "translations_enabled": app.state.translator is not None,
            "target_lang": target_lang,
            "logged_in": request.state.user is not None,
            "speech": speech_mode(user),
            "saved": saved,
            "library_item": library_item,
        },
    )


@app.post("/links/{link_id}/copy", name="copy_link")
async def copy_link(request: Request, link_id: str):
    """다른 브라우저에서 연 글의 주소·본문을 이 브라우저(또는 계정)로 가져온다. 번역은 새로 한다."""
    owner, visitor = _new_link_owner(request)
    copy_id = await run_in_threadpool(store.copy, link_id, owner)
    if copy_id is None:
        raise HTTPException(status_code=404, detail="링크를 찾을 수 없어요.")
    return _redirect_to_link(request, copy_id, visitor)


class TranslateRequest(BaseModel):
    indices: list[int] = Field(min_length=1, max_length=MAX_SENTENCES_PER_REQUEST)


@app.post("/links/{link_id}/translations", name="translate_sentences")
async def translate_sentences(
    request: Request, link_id: str, body: TranslateRequest
) -> JSONResponse:
    """요청한 문장만 번역해서 돌려준다. 이미 번역한 문장은 다시 번역하지 않는다."""
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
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
        result, alignments = await translate_content(link, translator, target_lang, body.indices)
    except TranslationError as exc:
        return _json_error(502, str(exc))
    return JSONResponse(
        {
            "translations": {str(i): t for i, t in result.items()},
            "alignments": {str(i): a for i, a in alignments.items() if i in result and a},
        }
    )


@app.post("/links/{link_id}/title-translation", name="translate_title")
async def translate_title(request: Request, link_id: str) -> JSONResponse:
    """글 제목을 번역해서 돌려준다. 한 번 번역한 제목은 저장해 두고 다시 번역하지 않는다."""
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    title = (link.content.title or "").strip()
    if not title:
        return _json_error(404, "제목이 없어요.")
    translator = app.state.translator
    if translator is None:
        return _json_error(503, "번역 API 키가 설정되지 않았어요.")

    target_lang = app.state.target_lang
    if link.content.lang and link.content.lang == target_lang:
        return JSONResponse({"translation": title})
    saved = await run_in_threadpool(store.translations, link.id, target_lang)
    if TITLE_INDEX in saved:
        return JSONResponse({"translation": saved[TITLE_INDEX]})
    try:
        [result] = await translate_detailed(translator, [title], target_lang)
    except TranslationError as exc:
        return _json_error(502, str(exc))
    await run_in_threadpool(
        store.save_translations, link.id, target_lang, {TITLE_INDEX: result.text}
    )
    return JSONResponse({"translation": result.text})


class AlignRequest(BaseModel):
    index: int


@app.post("/links/{link_id}/alignment", name="align_sentence")
async def align_sentence(request: Request, link_id: str, body: AlignRequest) -> JSONResponse:
    """한 문장의 단어 정렬. 저장된 정렬이 없으면 Azure로 그 문장만 다시 번역해서 정렬을 받는다.

    정렬이 없으면(엔진·언어가 지원하지 않음) alignment는 빈 문자열이고,
    다시 부르지 않게 빈 문자열로 저장해 둔다.
    """
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    sentences = link.content.sentences
    if not 0 <= body.index < len(sentences):
        return _json_error(400, "잘못된 문장 번호예요.")
    target_lang = app.state.target_lang
    saved = await run_in_threadpool(store.alignments, link.id, target_lang)
    translations = await run_in_threadpool(store.translations, link.id, target_lang)
    if body.index in saved:
        return JSONResponse(
            {"translation": translations.get(body.index), "alignment": saved[body.index]}
        )
    aligner = app.state.aligner
    if aligner is None or link.content.lang == target_lang:
        return JSONResponse({"translation": translations.get(body.index), "alignment": ""})
    try:
        [result] = await translate_detailed(aligner, [sentences[body.index]], target_lang)
    except TranslationError:
        return JSONResponse({"translation": translations.get(body.index), "alignment": ""})
    alignment = result.alignment or ""
    await run_in_threadpool(
        store.replace_translation, link.id, target_lang, body.index, result.text, alignment
    )
    return JSONResponse({"translation": result.text, "alignment": alignment})


class LookupRequest(BaseModel):
    word: str = Field(min_length=1, max_length=200)


@app.post("/links/{link_id}/lookup", name="lookup_word")
async def lookup_word(request: Request, link_id: str, body: LookupRequest) -> JSONResponse:
    """번역 화면에서 드래그한 단어의 사전 뜻. 단어장에 저장하지 않아도 보여준다 (비회원도).

    원문 언어는 클라이언트 말을 믿지 않고 본인 링크에서 꺼낸다.
    """
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    try:
        word = clean_word(body.word)
    except VocabError as exc:
        return _json_error(400, str(exc))
    meaning = await find_meaning(
        word,
        link.content.lang,
        app.state.target_lang,
        app.state.dictionary,
        app.state.translator,
    )
    return JSONResponse(
        {
            "word": word,
            "meaning": meaning.as_text(),
            "senses": [{"text": s.text, "pos": s.pos} for s in meaning.senses],
            "source": meaning.source,
        }
    )


# --- 관리자와 유료 권한 ---


def is_admin(user) -> bool:
    return user is not None and user.email in app.state.admin_emails


def has_paid_access(user) -> bool:
    """유료 기능을 쓸 수 있는지. 유료 기능은 모두 이것으로 확인한다."""
    return user is not None and (user.is_paid or is_admin(user))


# --- 읽어주기 (유료 회원 전용) ---

# 원문은 바뀌지 않으니 받은 소리를 브라우저가 기억하게 한다 (다시 들어도 음성 한도를 안 쓴다).
SPEECH_CACHE_CONTROL = f"private, max-age={60 * 60 * 24 * 30}"


def speech_mode(user) -> str | None:
    """듣기 버튼: "on"(유료 회원), "locked"(누르면 유료 안내), None(음성 키 없음)."""
    if app.state.speaker is None:
        return None
    return "on" if has_paid_access(user) else "locked"


def _speech_denied(request: Request) -> JSONResponse | None:
    user = request.state.user
    if user is None:
        return _json_error(401, "로그인한 유료 회원만 들을 수 있어요.")
    if not has_paid_access(user):
        return _json_error(403, "유료 회원만 들을 수 있어요.")
    if app.state.speaker is None:
        return _json_error(503, "음성 API 키가 설정되지 않았어요.")
    return None


async def _speech_response(text: str, lang: str | None) -> Response:
    if not is_speakable(text):
        return _json_error(400, "읽을 글자가 없어요.")
    if len(text) > MAX_SPEECH_CHARS:
        return _json_error(400, f"문장이 너무 길어요. {MAX_SPEECH_CHARS:,}자까지 읽어줄 수 있어요.")
    try:
        sound = await app.state.speaker.synthesize(text, lang)
    except SpeechError as exc:
        return _json_error(502, str(exc))
    return Response(sound, media_type=MEDIA_TYPE, headers={"Cache-Control": SPEECH_CACHE_CONTROL})


@app.get("/links/{link_id}/sentences/{index}/speech", name="sentence_speech")
async def sentence_speech(request: Request, link_id: str, index: int) -> Response:
    """번역 화면의 원문 문장을 읽어준다. 본인 링크만."""
    if denied := _speech_denied(request):
        return denied
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    sentences = link.content.sentences
    if not 0 <= index < len(sentences):
        return _json_error(400, "잘못된 문장 번호예요.")
    return await _speech_response(sentences[index], link.content.lang)


@app.get("/links/{link_id}/speech", name="word_speech")
async def word_speech(request: Request, link_id: str, word: str = "") -> Response:
    """번역 화면에서 드래그한 단어를 읽어준다. 원문 언어는 본인 링크에서 꺼낸다."""
    if denied := _speech_denied(request):
        return denied
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    try:
        word = clean_word(word)
    except VocabError as exc:
        return _json_error(400, str(exc))
    return await _speech_response(word, link.content.lang)


@app.get("/vocab/{word_id}/speech", name="vocab_speech")
async def vocab_speech(request: Request, word_id: int) -> Response:
    """단어장의 단어를 읽어준다. 본인 단어만."""
    if denied := _speech_denied(request):
        return denied
    record = await run_in_threadpool(vocab.get, request.state.user.id, word_id)
    if record is None:
        return _json_error(404, "단어를 찾을 수 없어요.")
    return await _speech_response(record.word, record.lang)


# --- 단어장 (회원 전용) ---

SIGNUP_REQUIRED = "가입하면 단어장을 쓸 수 있어요."


class VocabAddRequest(BaseModel):
    word: str = Field(min_length=1, max_length=200)
    link_id: str | None = Field(default=None, max_length=32)
    sentence_index: int | None = None


@app.post("/vocab", name="vocab_add")
async def vocab_add(request: Request, body: VocabAddRequest) -> JSONResponse:
    """번역 화면에서 고른 단어를 단어장에 넣는다. 뜻은 사전 → 번역 엔진 순서로 채운다.

    원문 문장과 출처는 클라이언트가 보낸 값을 믿지 않고, 본인 링크에서 서버가 꺼낸다.
    """
    user = request.state.user
    if user is None:
        return JSONResponse(
            {"detail": SIGNUP_REQUIRED, "signup_url": str(request.url_for("signup"))},
            status_code=401,
        )
    try:
        word = clean_word(body.word)
    except VocabError as exc:
        return _json_error(400, str(exc))

    existing = await run_in_threadpool(vocab.find, user.id, word)
    if existing is not None:
        return JSONResponse(_vocab_json(existing, created=False))

    lang = sentence = source_url = link_id = sentence_index = None
    if body.link_id:
        link = await run_in_threadpool(store.get, body.link_id, f"user:{user.id}")
        if link is None:
            return _json_error(404, "링크를 찾을 수 없어요.")
        source_url = link.url or None
        link_id = link.id
        if link.content is not None:
            lang = link.content.lang
            sentences = link.content.sentences
            if body.sentence_index is not None and 0 <= body.sentence_index < len(sentences):
                sentence = sentences[body.sentence_index]
                sentence_index = body.sentence_index

    # 번역문 속 의역이 아니라 사전 뜻을 저장한다. 사전에 없으면 단어만 따로 번역한다.
    meaning = await find_meaning(
        word, lang, app.state.target_lang, app.state.dictionary, app.state.translator
    )
    try:
        record, created = await run_in_threadpool(
            vocab.add,
            user.id,
            word,
            meaning.as_text(),
            lang,
            sentence,
            source_url,
            link_id,
            sentence_index,
        )
    except VocabError as exc:
        return _json_error(400, str(exc))
    return JSONResponse(_vocab_json(record, created=created), status_code=201 if created else 200)


def _vocab_json(record, created: bool) -> dict:
    return {"id": record.id, "word": record.word, "meaning": record.meaning, "created": created}


# --- 마이페이지 (계정 정보) ---


@app.get("/me", response_class=HTMLResponse, name="my_page")
def my_page(request: Request):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    context = {
        "user": user,
        "is_admin": is_admin(user),
        "quota": usage.snapshot(app.state.metered_engines) if is_admin(user) else [],
        "word_count": vocab.count(user.id),
        "sentence_count": saved_sentences.count(user.id),
    }
    return templates.TemplateResponse(request, "my_page.html", context)


@app.get("/vocab", response_class=HTMLResponse, name="vocab_page")
def vocab_page(request: Request, q: str = "", page: int = 1, memo: bool = False):
    user = request.state.user
    if user is None:
        return templates.TemplateResponse(request, "vocab.html", {"page": None, "q": ""})
    result = vocab.list(user.id, q[:100], page, memo)
    context = {"page": result, "q": q[:100], "memo": memo, "speech": speech_mode(user)}
    return templates.TemplateResponse(request, "vocab.html", context)


@app.post("/vocab/{word_id}/edit", name="vocab_edit")
def vocab_edit(
    request: Request,
    word_id: int,
    meaning: str = Form(""),
    note: str = Form(""),
    q: str = Form(""),
    page: int = Form(1),
    memo: bool = Form(False),
):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not vocab.update(user.id, word_id, meaning, note):
        raise HTTPException(status_code=404, detail="단어를 찾을 수 없어요.")
    return _back_to(request, "vocab_page", q, page, memo)


@app.post("/vocab/{word_id}/delete", name="vocab_delete")
def vocab_delete(
    request: Request,
    word_id: int,
    q: str = Form(""),
    page: int = Form(1),
    memo: bool = Form(False),
):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not vocab.delete(user.id, word_id):
        raise HTTPException(status_code=404, detail="단어를 찾을 수 없어요.")
    return _back_to(request, "vocab_page", q, page, memo)


# --- 라이브러리 (회원 전용): 저장한 글과 이어 읽기 ---

SIGNUP_REQUIRED_LIBRARY = "가입하면 글을 라이브러리에 모아둘 수 있어요."


class PositionRequest(BaseModel):
    position: int = Field(ge=0, le=1_000_000)


def _library_signup_required(request: Request) -> JSONResponse:
    return JSONResponse(
        {"detail": SIGNUP_REQUIRED_LIBRARY, "signup_url": str(request.url_for("signup"))},
        status_code=401,
    )


@app.get("/library", response_class=HTMLResponse, name="library_page")
def library_page(request: Request, page: int = 1):
    user = request.state.user
    result = library.list(user.id, page) if user is not None else None
    return templates.TemplateResponse(request, "library.html", {"page": result})


@app.post("/library/{link_id}", name="library_item")
def library_add(request: Request, link_id: str, body: PositionRequest) -> JSONResponse:
    """읽던 글을 라이브러리에 저장한다. 지금 읽는 문장도 함께 기록한다. 본인 링크만."""
    user = request.state.user
    if user is None:
        return _library_signup_required(request)
    link = store.get(link_id, f"user:{user.id}")
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    count = link.content.sentence_count
    if body.position >= count:
        return _json_error(400, "잘못된 문장 번호예요.")
    try:
        created = library.add(user.id, link.id, body.position, count)
    except LibraryError as exc:
        return _json_error(400, str(exc))
    item = library.find(user.id, link.id)
    position = item.position if item else body.position
    return JSONResponse(
        {"saved": True, "created": created, "position": position},
        status_code=201 if created else 200,
    )


@app.delete("/library/{link_id}")
def library_remove(request: Request, link_id: str) -> JSONResponse:
    """번역 화면에서 라이브러리 저장을 취소한다. 이미 빠져 있어도 성공이다."""
    user = request.state.user
    if user is None:
        return _library_signup_required(request)
    library.delete(user.id, link_id)
    return JSONResponse({"saved": False})


@app.put("/library/{link_id}/position", name="library_position")
def library_position(request: Request, link_id: str, body: PositionRequest) -> JSONResponse:
    """마지막으로 읽은 문장을 기록한다. 라이브러리에 저장한 글만."""
    user = request.state.user
    if user is None:
        return _library_signup_required(request)
    if not library.set_position(user.id, link_id, body.position):
        return _json_error(404, "라이브러리에 없는 글이에요.")
    return JSONResponse({"position": body.position})


@app.post("/library/{link_id}/delete", name="library_delete")
def library_delete(request: Request, link_id: str, page: int = Form(1)):
    """라이브러리 화면의 "목록에서 빼기"."""
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not library.delete(user.id, link_id):
        raise HTTPException(status_code=404, detail="라이브러리에 없는 글이에요.")
    url = request.url_for("library_page").include_query_params(page=page)
    return RedirectResponse(url, status_code=303)


# --- 문장 저장 (회원 전용) ---

SIGNUP_REQUIRED_SENTENCES = "가입하면 문장을 저장할 수 있어요."


class SentenceSaveRequest(BaseModel):
    link_id: str = Field(min_length=1, max_length=32)
    sentence_index: int


@app.post("/sentences", name="sentence_save")
async def sentence_save(request: Request, body: SentenceSaveRequest) -> JSONResponse:
    """번역 화면의 문장을 저장한다. 원문·번역·출처는 본인 링크에서 서버가 꺼낸다.

    아직 번역하지 않은 문장이면 그 문장만 번역해서 함께 저장한다.
    """
    user = request.state.user
    if user is None:
        return JSONResponse(
            {"detail": SIGNUP_REQUIRED_SENTENCES, "signup_url": str(request.url_for("signup"))},
            status_code=401,
        )
    link = await run_in_threadpool(store.get, body.link_id, f"user:{user.id}")
    if link is None or link.content is None:
        return _json_error(404, "링크를 찾을 수 없어요.")
    sentences = link.content.sentences
    if not 0 <= body.sentence_index < len(sentences):
        return _json_error(400, "잘못된 문장 번호예요.")

    existing = await run_in_threadpool(saved_sentences.find, user.id, link.id, body.sentence_index)
    if existing is not None:
        return JSONResponse(_sentence_json(existing, created=False))

    translation = ""
    translator = app.state.translator
    if translator is not None:
        try:
            result, _ = await translate_content(
                link, translator, app.state.target_lang, [body.sentence_index]
            )
            translation = result[body.sentence_index]
        except TranslationError:
            translation = ""  # 번역이 안 돼도 원문은 저장한다
    try:
        record, created = await run_in_threadpool(
            saved_sentences.add,
            user.id,
            link.id,
            body.sentence_index,
            sentences[body.sentence_index],
            translation,
            link.content.lang,
            link.url or None,
        )
    except SavedError as exc:
        return _json_error(400, str(exc))
    return JSONResponse(
        _sentence_json(record, created=created), status_code=201 if created else 200
    )


@app.delete("/sentences")
def sentence_unsave(
    request: Request, link_id: str, sentence_index: int, with_note: bool = False
) -> JSONResponse:
    """번역 화면에서 ★를 다시 눌러 저장을 취소한다. 이미 지워졌어도 성공이다.

    메모가 있으면 with_note로 확인받기 전에는 지우지 않고 409를 돌려준다.
    """
    user = request.state.user
    if user is None:
        return JSONResponse(
            {"detail": SIGNUP_REQUIRED_SENTENCES, "signup_url": str(request.url_for("signup"))},
            status_code=401,
        )
    if not saved_sentences.unsave(user.id, link_id, sentence_index, with_note):
        return _json_error(409, "써 둔 메모가 있어요. 저장을 취소하면 메모도 지워져요.")
    return JSONResponse({"saved": False})


def _sentence_json(record, created: bool) -> dict:
    return {
        "id": record.id,
        "text": record.text,
        "translation": record.translation,
        "created": created,
    }


@app.get("/sentences", response_class=HTMLResponse, name="sentences_page")
def sentences_page(request: Request, q: str = "", page: int = 1, memo: bool = False):
    user = request.state.user
    if user is None:
        return templates.TemplateResponse(request, "sentences.html", {"page": None, "q": ""})
    result = saved_sentences.list(user.id, q[:100], page, memo)
    context = {"page": result, "q": q[:100], "memo": memo}
    return templates.TemplateResponse(request, "sentences.html", context)


@app.post("/sentences/{sentence_id}/edit", name="sentence_edit")
def sentence_edit(
    request: Request,
    sentence_id: int,
    note: str = Form(""),
    q: str = Form(""),
    page: int = Form(1),
    memo: bool = Form(False),
):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not saved_sentences.update_note(user.id, sentence_id, note):
        raise HTTPException(status_code=404, detail="문장을 찾을 수 없어요.")
    return _back_to(request, "sentences_page", q, page, memo)


@app.post("/sentences/{sentence_id}/delete", name="sentence_delete")
def sentence_delete(
    request: Request,
    sentence_id: int,
    q: str = Form(""),
    page: int = Form(1),
    memo: bool = Form(False),
):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not saved_sentences.delete(user.id, sentence_id):
        raise HTTPException(status_code=404, detail="문장을 찾을 수 없어요.")
    return _back_to(request, "sentences_page", q, page, memo)


def _back_to(request: Request, page_name: str, q: str, page: int, memo: bool) -> RedirectResponse:
    url = request.url_for(page_name).include_query_params(q=q, page=page)
    if memo:
        url = url.include_query_params(memo=1)
    return RedirectResponse(url, status_code=303)


# --- 회원가입 / 로그인 / 로그아웃 ---


@app.get("/signup", response_class=HTMLResponse, name="signup")
def signup_form(request: Request):
    if request.state.user:
        return RedirectResponse(request.url_for("index"), status_code=303)
    return templates.TemplateResponse(request, "signup.html", {"email": "", "error": None})


@app.post("/signup", response_class=HTMLResponse)
def signup(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    password_confirm: str = Form(""),
):
    try:
        if password != password_confirm:
            raise auth.AuthError("비밀번호가 서로 달라요.")
        user = auth.sign_up(app.state.db, email, password, app.state.admin_emails)
    except auth.AuthError as exc:
        context = {"email": email, "error": str(exc)}
        return templates.TemplateResponse(request, "signup.html", context, status_code=400)
    return _start_session(request, user)


@app.get("/login", response_class=HTMLResponse, name="login")
def login_form(request: Request):
    if request.state.user:
        return RedirectResponse(request.url_for("index"), status_code=303)
    return templates.TemplateResponse(request, "login.html", {"email": "", "error": None})


@app.post("/login", response_class=HTMLResponse)
def login(request: Request, email: str = Form(""), password: str = Form("")):
    try:
        user = auth.authenticate(app.state.db, email, password)
    except auth.AuthError as exc:
        context = {"email": email, "error": str(exc)}
        return templates.TemplateResponse(request, "login.html", context, status_code=400)
    return _start_session(request, user)


@app.post("/logout", name="logout")
def logout(request: Request):
    auth.end_session(app.state.db, request.cookies.get(auth.SESSION_COOKIE))
    response = RedirectResponse(request.url_for("index"), status_code=303)
    response.delete_cookie(auth.SESSION_COOKIE)
    return response


def _start_session(request: Request, user) -> RedirectResponse:
    # 비회원일 때 등록한 링크는 계정으로 옮긴다.
    store.transfer(request.cookies.get(VISITOR_COOKIE), f"user:{user.id}")
    token = auth.create_session(app.state.db, user)
    response = RedirectResponse(request.url_for("index"), status_code=303)
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        max_age=auth.SESSION_DAYS * 24 * 60 * 60,
        **_cookie_options(request),
    )
    return response


def _json_error(status: int, message, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        {"detail": message},
        status_code=status,
        headers=headers,
        media_type="application/json; charset=utf-8",
    )


async def load_content(link: Link) -> Content:
    page = await app.state.fetch_html(link.url)
    return await content_from_html(page.html, page.url)


async def content_from_html(html: str, url: str) -> Content:
    # 본문 추출과 문장 분리는 CPU 작업이라 스레드에서 돌린다.
    article = await run_in_threadpool(extract_article, html, url)
    paragraphs = await run_in_threadpool(split_paragraphs, article.paragraphs, article.lang)
    return Content(title=article.title, lang=article.lang, paragraphs=paragraphs)


def _corrected_lang(content: Content) -> str | None:
    return pick_lang(content.lang, " ".join(content.sentences[:200]))


async def translate_content(
    link: Link, translator, target_lang: str, indices: list[int]
) -> tuple[dict[int, str], dict[int, str]]:
    """(문장 번호 → 번역, 문장 번호 → 단어 정렬). 정렬은 있는 문장만."""
    content = link.content
    sentences = content.sentences
    wanted = list(dict.fromkeys(indices))
    if content.lang and content.lang == target_lang:
        # 원문이 이미 대상 언어면 번역하지 않는다 (비용 절약)
        return {i: sentences[i] for i in wanted}, {}

    saved = await run_in_threadpool(store.translations, link.id, target_lang)
    alignments = await run_in_threadpool(store.alignments, link.id, target_lang)
    missing = [i for i in wanted if i not in saved]
    if missing:
        translated = await translate_detailed(
            translator, [sentences[i] for i in missing], target_lang
        )
        new = {i: t.text for i, t in zip(missing, translated, strict=True)}
        new_alignments = {i: t.alignment for i, t in zip(missing, translated, strict=True)}
        await run_in_threadpool(store.save_translations, link.id, target_lang, new, new_alignments)
        saved.update(new)
        alignments.update({i: a for i, a in new_alignments.items() if a})
    return {i: saved[i] for i in wanted}, alignments


def _pair_lines(content: Content | None, translations: dict[int, str], alignments: dict[int, str]):
    """화면용: 문단마다 (문장 번호, 원문, 저장된 번역 또는 None, 단어 정렬 또는 "") 목록."""
    if content is None:
        return []
    result, n = [], 0
    for paragraph in content.paragraphs:
        rows = []
        for original in paragraph:
            rows.append((n, original, translations.get(n), alignments.get(n) or ""))
            n += 1
        result.append(rows)
    return result
