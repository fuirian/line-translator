"""링크로 못 가져오는 사이트용: 북마클릿으로 보내기, 글 붙여넣기."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.fetcher import FetchError, fetch_html
from app.main import app
from app.models import LinkRecord
from tests.conftest import ARTICLE_HTML

client = TestClient(app)


def _import(c: TestClient, url="https://archiveofourown.org/works/1", html=ARTICLE_HTML):
    # 북마클릿은 multipart 폼으로 보낸다. 다른 사이트에서 오므로 쿠키 없이 보낸 것처럼 한다.
    c.cookies.clear()
    return c.post(
        "/import", files={"url": (None, url), "html": (None, html)}, follow_redirects=False
    )


def test_import_then_claim_shows_article():
    c = TestClient(app)
    res = _import(c)
    assert res.status_code == 303
    claim = res.headers["location"]
    assert "/import/" in claim

    res = c.get(claim, follow_redirects=False)
    assert res.status_code == 303
    assert "lt_visitor" in res.cookies
    detail = c.get(res.headers["location"])
    assert detail.status_code == 200
    assert "The quick brown fox jumps over the lazy dog." in detail.text
    assert "https://archiveofourown.org/works/1" in detail.text


def test_import_does_not_fetch_the_site(fake_fetch):
    c = TestClient(app)
    res = _import(c)
    c.get(c.get(res.headers["location"], follow_redirects=False).headers["location"])
    assert fake_fetch == []


def test_import_claim_uses_existing_visitor_cookie():
    c = TestClient(app)
    c.cookies.set("lt_visitor", "visitor-abc")
    res = _import(c)  # 쿠키 없이 도착
    c.cookies.set("lt_visitor", "visitor-abc")  # 우리 사이트로 돌아올 때는 쿠키가 붙는다
    res = c.get(res.headers["location"], follow_redirects=False)
    link_id = res.headers["location"].rsplit("/", 1)[-1]
    with app.state.db.session() as s:
        assert s.get(LinkRecord, link_id).owner == "visitor-abc"


def test_import_claim_only_once():
    c = TestClient(app)
    claim = _import(c).headers["location"]
    assert c.get(claim, follow_redirects=False).status_code == 303
    assert c.get(claim, follow_redirects=False).status_code == 404


def test_import_before_claim_is_not_visible_to_anyone():
    c = TestClient(app)
    _import(c)
    with app.state.db.session() as s:
        record = s.query(LinkRecord).one()
        assert record.owner.startswith("import:")
    assert c.get(f"/links/{record.id}").status_code == 404


def test_old_unclaimed_import_expires():
    c = TestClient(app)
    claim = _import(c).headers["location"]
    with app.state.db.session() as s:
        record = s.query(LinkRecord).one()
        record.created_at = datetime.now(UTC) - timedelta(hours=2)
        s.commit()
    assert c.get(claim, follow_redirects=False).status_code == 404
    # 다음 가져오기 때 오래된 임시 글은 지운다.
    _import(c)
    with app.state.db.session() as s:
        assert s.query(LinkRecord).count() == 1


def test_import_rejects_bad_url():
    res = _import(TestClient(app), url="javascript:alert(1)")
    assert res.status_code == 400


def test_import_without_article_shows_error():
    res = _import(TestClient(app), html="<html><body><p>hi</p></body></html>")
    assert res.status_code == 400
    assert "본문을 찾지 못했어요" in res.text


def test_import_rejects_too_large(monkeypatch):
    monkeypatch.setattr(main, "MAX_IMPORT_BYTES", 1000)
    res = _import(TestClient(app), html="x" * 2000)
    assert res.status_code == 413


def test_bookmarklet_page_posts_to_import():
    res = client.get("/bookmarklet")
    assert res.status_code == 200
    assert "javascript:" in res.text
    assert "http://testserver/import" in res.text
    # 단축키가 안 될 때 메뉴로 즐겨찾기 바를 켜는 방법도 안내한다.
    assert "북마크바 표시" in res.text
    # 글 붙여넣기 안내는 링크 입력이 아니라 붙여넣기 화면으로 간다.
    assert '/?mode=text">번역 화면의 텍스트 칸</a>에' in res.text


@pytest.mark.parametrize("path", ["/bookmarklet", "/links/abc", "/"])
def test_import_of_own_page_shows_guide_instead(path):
    c = TestClient(app)
    res = _import(c, url="http://testserver" + path)
    assert res.status_code == 303
    assert res.headers["location"] == "http://testserver/bookmarklet?own_page=1"
    with app.state.db.session() as s:
        assert s.query(LinkRecord).count() == 0
    assert "번역할 글이 없어요" in c.get(res.headers["location"]).text
    assert "번역할 글이 없어요" not in c.get("/bookmarklet").text


def test_paste_text_shows_sentences():
    c = TestClient(app)
    text = "First line here. Second sentence!\n\nAnother paragraph is here."
    res = c.post("/texts", data={"title": "My story", "text": text}, follow_redirects=False)
    assert res.status_code == 303
    detail = c.get(res.headers["location"])
    assert detail.status_code == 200
    assert "My story" in detail.text
    assert "Second sentence!" in detail.text
    assert "Another paragraph is here." in detail.text
    assert 'class="source-url"' not in detail.text


def test_paste_empty_text_shows_error():
    res = client.post("/texts", data={"text": "   "})
    assert res.status_code == 400
    assert "글을 붙여넣어 주세요" in res.text


def test_paste_too_long(monkeypatch):
    monkeypatch.setattr(main, "MAX_PASTE_CHARS", 10)
    res = client.post("/texts", data={"text": "a" * 20})
    assert res.status_code == 400
    assert "너무 길어요" in res.text


@pytest.mark.parametrize("status", [403, 429])
async def test_fetch_reports_blocked_site(status):
    transport = httpx.MockTransport(lambda req: httpx.Response(status, text="Quick security check"))

    async def public_resolver(host):
        return ["93.184.216.34"]

    async with httpx.AsyncClient(transport=transport) as c:
        with pytest.raises(FetchError, match="접속을 막고"):
            await fetch_html("https://example.com/a", client=c, resolver=public_resolver)


def test_blocked_error_page_suggests_bookmarklet():
    async def blocked(url):
        raise FetchError("이 사이트가 우리 서버의 접속을 막고 있어요. (HTTP 403)")

    original = app.state.fetch_html
    app.state.fetch_html = blocked
    try:
        c = TestClient(app)
        res = c.post("/links", data={"url": "https://example.com/a"})
        assert "/bookmarklet" in res.text
        assert '/?mode=text">글을 붙여넣어</a>' in res.text
    finally:
        app.state.fetch_html = original
