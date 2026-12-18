from __future__ import annotations

import hashlib
import secrets
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app import auth
from app.config import get_settings
from app.db import Database
from app.dictionary import AzureDictionary, find_meaning
from app.extract import ExtractionError, extract_article
from app.fetcher import FetchError, fetch_html
from app.saved import SavedError, SavedSentenceStore
from app.sentences import split_paragraphs
from app.store import Content, Link, LinkStore
from app.translation import TranslationError, build_translator, translate_detailed
from app.translation.azure import AzureTranslator
from app.url_validation import InvalidUrlError, normalize_url
from app.vocab import VocabError, VocabStore, clean_word

BASE_DIR = Path(__file__).resolve().parent
VISITOR_COOKIE = "lt_visitor"
VISITOR_COOKIE_MAX_AGE = 60 * 60 * 24 * 365
MAX_SENTENCES_PER_REQUEST = 200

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
settings = get_settings()
# 테스트에서 바꿔 끼울 수 있게 앱 상태에 둔다.
app.state.fetch_html = fetch_html
app.state.translator = build_translator(settings)
app.state.target_lang = settings.target_lang
# 단어 정렬(원문 단어 ↔ 번역문 위치)은 Azure만 준다. 정렬 없는 예전 번역을 다시 번역할 때 쓴다.
app.state.aligner = (
    AzureTranslator(settings.azure_translator_key, settings.azure_translator_region)
    if settings.azure_translator_key
    else None
)
# 단어 뜻 사전 조회는 Azure 키가 있을 때만 (없으면 번역 엔진으로 단어를 번역한다)
app.state.dictionary = (
    AzureDictionary(settings.azure_translator_key, settings.azure_translator_region)
    if settings.azure_translator_key
    else None
)
app.state.db = Database(settings.database_url)
app.state.db.migrate()
store = LinkStore(lambda: app.state.db)
vocab = VocabStore(lambda: app.state.db)
saved_sentences = SavedSentenceStore(lambda: app.state.db)


def _cookie_options(request: Request) -> dict:
    return {"httponly": True, "samesite": "lax", "secure": request.url.scheme == "https"}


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
    user = request.state.user
    owner = f"user:{user.id}" if user else visitor
    link = store.add(normalized, owner=owner)
    response = RedirectResponse(request.url_for("link_detail", link_id=link.id), status_code=303)
    if user is None:
        response.set_cookie(
            VISITOR_COOKIE, visitor, max_age=VISITOR_COOKIE_MAX_AGE, **_cookie_options(request)
        )
    return response


@app.get("/links/{link_id}", response_class=HTMLResponse, name="link_detail")
async def link_detail(request: Request, link_id: str) -> HTMLResponse:
    link = await run_in_threadpool(store.get, link_id, owner_of(request))
    if link is None:
        raise HTTPException(status_code=404, detail="링크를 찾을 수 없어요.")

    error = None
    if link.content is None:
        try:
            link.content = await load_content(link)
        except (FetchError, ExtractionError) as exc:
            error = str(exc)
        else:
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
    return templates.TemplateResponse(
        request,
        "link_detail.html",
        {
            "link": link,
            "content": link.content,
            "error": error,
            "lines": _pair_lines(link.content, translations, alignments),
            "translations_enabled": app.state.translator is not None,
            "target_lang": target_lang,
            "logged_in": request.state.user is not None,
            "saved": saved,
        },
    )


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
        source_url = link.url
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


# --- 마이페이지: 단어장·저장 문장 탭 ---


@app.get("/me", name="my_page")
def my_page(request: Request):
    return RedirectResponse(request.url_for("vocab_page"), status_code=303)


@app.get("/vocab")
def old_vocab_page(request: Request):
    """예전 주소. 마이페이지 단어장 탭으로 보낸다."""
    url = request.url_for("vocab_page").include_query_params(**request.query_params)
    return RedirectResponse(url, status_code=301)


@app.get("/sentences")
def old_sentences_page(request: Request):
    """예전 주소. 마이페이지 저장 문장 탭으로 보낸다."""
    url = request.url_for("sentences_page").include_query_params(**request.query_params)
    return RedirectResponse(url, status_code=301)


@app.get("/me/vocab", response_class=HTMLResponse, name="vocab_page")
def vocab_page(request: Request, q: str = "", page: int = 1):
    user = request.state.user
    if user is None:
        return templates.TemplateResponse(
            request, "vocab.html", {"page": None, "q": "", "tab": "vocab"}
        )
    result = vocab.list(user.id, q[:100], page)
    return templates.TemplateResponse(
        request, "vocab.html", {"page": result, "q": q[:100], "tab": "vocab"}
    )


@app.post("/vocab/{word_id}/edit", name="vocab_edit")
def vocab_edit(
    request: Request,
    word_id: int,
    meaning: str = Form(""),
    note: str = Form(""),
    q: str = Form(""),
    page: int = Form(1),
):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not vocab.update(user.id, word_id, meaning, note):
        raise HTTPException(status_code=404, detail="단어를 찾을 수 없어요.")
    return _back_to_vocab(request, q, page)


@app.post("/vocab/{word_id}/delete", name="vocab_delete")
def vocab_delete(request: Request, word_id: int, q: str = Form(""), page: int = Form(1)):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not vocab.delete(user.id, word_id):
        raise HTTPException(status_code=404, detail="단어를 찾을 수 없어요.")
    return _back_to_vocab(request, q, page)


def _back_to_vocab(request: Request, q: str, page: int) -> RedirectResponse:
    url = request.url_for("vocab_page").include_query_params(q=q, page=page)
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
            link.url,
        )
    except SavedError as exc:
        return _json_error(400, str(exc))
    return JSONResponse(
        _sentence_json(record, created=created), status_code=201 if created else 200
    )


def _sentence_json(record, created: bool) -> dict:
    return {
        "id": record.id,
        "text": record.text,
        "translation": record.translation,
        "created": created,
    }


@app.get("/me/sentences", response_class=HTMLResponse, name="sentences_page")
def sentences_page(request: Request, q: str = "", page: int = 1):
    user = request.state.user
    if user is None:
        return templates.TemplateResponse(
            request, "sentences.html", {"page": None, "q": "", "tab": "sentences"}
        )
    result = saved_sentences.list(user.id, q[:100], page)
    return templates.TemplateResponse(
        request, "sentences.html", {"page": result, "q": q[:100], "tab": "sentences"}
    )


@app.post("/sentences/{sentence_id}/edit", name="sentence_edit")
def sentence_edit(
    request: Request,
    sentence_id: int,
    note: str = Form(""),
    q: str = Form(""),
    page: int = Form(1),
):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not saved_sentences.update_note(user.id, sentence_id, note):
        raise HTTPException(status_code=404, detail="문장을 찾을 수 없어요.")
    return _back_to(request, "sentences_page", q, page)


@app.post("/sentences/{sentence_id}/delete", name="sentence_delete")
def sentence_delete(request: Request, sentence_id: int, q: str = Form(""), page: int = Form(1)):
    user = request.state.user
    if user is None:
        return RedirectResponse(request.url_for("login"), status_code=303)
    if not saved_sentences.delete(user.id, sentence_id):
        raise HTTPException(status_code=404, detail="문장을 찾을 수 없어요.")
    return _back_to(request, "sentences_page", q, page)


def _back_to(request: Request, page_name: str, q: str, page: int) -> RedirectResponse:
    url = request.url_for(page_name).include_query_params(q=q, page=page)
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
        user = auth.sign_up(app.state.db, email, password)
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


def _json_error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


async def load_content(link: Link) -> Content:
    page = await app.state.fetch_html(link.url)
    # 본문 추출과 문장 분리는 CPU 작업이라 스레드에서 돌린다.
    article = await run_in_threadpool(extract_article, page.html, page.url)
    paragraphs = await run_in_threadpool(split_paragraphs, article.paragraphs, article.lang)
    return Content(title=article.title, lang=article.lang, paragraphs=paragraphs)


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
