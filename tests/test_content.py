import httpx
import pytest
from fastapi.testclient import TestClient

from app.extract import ExtractionError, extract_article
from app.fetcher import FetchedPage, FetchError, fetch_html
from app.main import app
from app.sentences import split_sentences
from tests.conftest import ARTICLE_HTML

client = TestClient(app)


# --- 화면 ---


def _register(url="https://example.com/article"):
    res = client.post("/links", data={"url": url}, follow_redirects=False)
    return res.headers["location"]


def test_detail_shows_sentences_line_by_line(fake_fetch):
    res = client.get(_register())
    assert res.status_code == 200
    assert "Test Article" in res.text
    assert "The quick brown fox jumps over the lazy dog." in res.text
    assert "Was it really?" in res.text
    # 메뉴와 푸터는 본문이 아니다.
    assert "All rights reserved" not in res.text
    assert "Log in" not in res.text


def test_detail_fetches_only_once(fake_fetch):
    location = _register()
    client.get(location)
    client.get(location)
    assert len(fake_fetch) == 1


def test_detail_shows_friendly_error():
    async def failing(url):
        raise FetchError("페이지를 가져오지 못했어요. (HTTP 404)")

    app.state.fetch_html = failing
    res = client.get(_register())
    assert res.status_code == 200
    assert "HTTP 404" in res.text
    assert "다시 시도" in res.text


def test_detail_shows_not_found_when_no_article():
    async def empty(url):
        return FetchedPage(url=url, html="<html><body><nav>Home</nav></body></html>")

    app.state.fetch_html = empty
    res = client.get(_register())
    assert "본문을 찾지 못했어요" in res.text


# --- 본문 추출 ---


def test_extract_article_strips_boilerplate():
    article = extract_article(ARTICLE_HTML, "https://example.com/article")
    text = " ".join(article.paragraphs)
    assert "quick brown fox" in text
    assert "Copyright" not in text
    assert article.lang == "en"
    assert "Test Article" in article.title


def test_extract_falls_back_to_readability(monkeypatch):
    monkeypatch.setattr("app.extract.trafilatura.extract", lambda *a, **k: None)
    article = extract_article(ARTICLE_HTML)
    assert any("quick brown fox" in p for p in article.paragraphs)


def test_extract_raises_when_both_fail(monkeypatch):
    monkeypatch.setattr("app.extract.trafilatura.extract", lambda *a, **k: None)
    monkeypatch.setattr("app.extract._with_readability", lambda html: [])
    with pytest.raises(ExtractionError):
        extract_article(ARTICLE_HTML)


# --- 문장 분리 ---


def test_split_sentences_handles_abbreviations():
    text = "Dr. Smith went to Washington. He arrived at 3 p.m. on Monday! Did he?"
    assert split_sentences(text, "en") == [
        "Dr. Smith went to Washington.",
        "He arrived at 3 p.m. on Monday!",
        "Did he?",
    ]


def test_split_sentences_unsupported_language_uses_fallback():
    assert split_sentences("하나입니다. 둘입니다! 셋?", "ko") == ["하나입니다.", "둘입니다!", "셋?"]


def test_split_sentences_drops_footnote_only_lines():
    text = "Foxes are mammals. [1] They live everywhere. [citation needed] 123."
    assert split_sentences(text, "en") == ["Foxes are mammals.", "They live everywhere."]


# --- 페이지 가져오기 (네트워크 없이) ---


async def public_resolver(host):
    return ["93.184.216.34"]


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_fetch_html_returns_html():
    def handler(request):
        return httpx.Response(200, html="<html><body>hi</body></html>")

    async with _client(handler) as c:
        page = await fetch_html("https://example.com/a", client=c, resolver=public_resolver)
    assert "hi" in page.html


async def test_fetch_blocks_domain_resolving_to_private_ip():
    async def private_resolver(host):
        return ["10.0.0.7"]

    async with _client(lambda r: httpx.Response(200, html="x")) as c:
        with pytest.raises(FetchError, match="내부 주소"):
            await fetch_html("https://evil.example/", client=c, resolver=private_resolver)


async def test_fetch_blocks_redirect_to_internal_address():
    def handler(request):
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})

    async with _client(handler) as c:
        with pytest.raises(FetchError, match="내부 주소"):
            await fetch_html("https://example.com/a", client=c, resolver=public_resolver)


async def test_fetch_follows_safe_redirect():
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, html="<p>moved</p>")

    async with _client(handler) as c:
        page = await fetch_html("https://example.com/old", client=c, resolver=public_resolver)
    assert page.url == "https://example.com/new"


async def test_fetch_rejects_non_html():
    def handler(request):
        return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})

    async with _client(handler) as c:
        with pytest.raises(FetchError, match="HTML"):
            await fetch_html("https://example.com/a.pdf", client=c, resolver=public_resolver)


async def test_fetch_reports_http_error():
    async with _client(lambda r: httpx.Response(404)) as c:
        with pytest.raises(FetchError, match="404"):
            await fetch_html("https://example.com/missing", client=c, resolver=public_resolver)


# --- 원문 언어 ---

JA_TEXT = "まずは落ち着こう。中途半端にフリーズした身体の状態を、ひとまず正座へと持っていく。" * 3


def test_body_text_beats_viewer_html_lang():
    # 픽시브는 html lang이 보는 사람 화면 언어(ko)라서 본문 글자를 믿어야 한다
    html = f"<html lang='ko'><head><title>小説</title></head><body><p>{JA_TEXT}</p></body></html>"
    assert extract_article(html).lang == "ja"


def test_korean_with_a_little_kana_stays_korean():
    from app.extract import guess_lang

    text = "오늘은 날씨가 좋다. 친구가 「ありがとう」라고 말했다. 우리는 집에 갔다."
    assert guess_lang(text) == "ko"


def test_latin_text_keeps_html_lang():
    from app.extract import pick_lang

    assert pick_lang("fr", "Bonjour tout le monde") == "fr"


def test_detail_page_fixes_wrongly_saved_lang(fake_translator):
    from app.main import store
    from app.store import Content

    link_id = _register().rsplit("/", 1)[-1]
    store.save_content(link_id, Content(title="T", lang="ko", paragraphs=[[JA_TEXT]]))
    res = client.get(f"/links/{link_id}")
    assert "원문 ja" in res.text
    client.post(f"/links/{link_id}/translations", json={"indices": [0]}).json()
    assert fake_translator.calls == [[JA_TEXT]]
