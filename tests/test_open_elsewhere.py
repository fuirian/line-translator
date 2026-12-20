"""다른 브라우저(쿠키가 다른 곳)에서 번역 화면 주소를 열 때."""

from fastapi.testclient import TestClient

from app.main import app


def _paste(client: TestClient) -> str:
    res = client.post(
        "/texts",
        data={"title": "My story", "text": "The fox jumps. The dog sleeps."},
        follow_redirects=False,
    )
    assert res.status_code == 303
    return res.headers["location"]


def test_other_browser_sees_open_here_page_not_json():
    kakao, safari = TestClient(app), TestClient(app)
    url = _paste(kakao)
    kakao.post(url + "/translations", json={"indices": [0]})

    res = safari.get(url, headers={"accept": "text/html"})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert "이 브라우저에서 열기" in res.text
    assert "The fox jumps." not in res.text


def test_open_here_copies_text_but_not_translations(fake_translator):
    kakao, safari = TestClient(app), TestClient(app)
    url = _paste(kakao)
    kakao.post(url + "/translations", json={"indices": [0, 1]})
    calls_before = len(fake_translator.calls)

    res = safari.post(url + "/copy", follow_redirects=False)
    assert res.status_code == 303
    copy_url = res.headers["location"]
    assert copy_url != url
    page = safari.get(copy_url)
    assert page.status_code == 200
    assert "The fox jumps." in page.text
    # 번역은 공유하지 않는다: 화면에 번역이 없고, 다시 번역을 요청하면 새로 번역한다
    assert "[ko]" not in page.text
    safari.post(copy_url + "/translations", json={"indices": [0]})
    assert len(fake_translator.calls) == calls_before + 1

    # 원래 브라우저의 글은 그대로
    assert "The fox jumps." in kakao.get(url).text


def test_reopening_original_url_goes_to_existing_copy():
    kakao, safari = TestClient(app), TestClient(app)
    url = _paste(kakao)
    copy_url = safari.post(url + "/copy", follow_redirects=False).headers["location"]

    res = safari.get(url, follow_redirects=False)
    assert res.status_code in (302, 307)
    assert res.headers["location"].endswith(copy_url)
    # 다시 눌러도 복사본을 또 만들지 않는다
    assert safari.post(url + "/copy", follow_redirects=False).headers["location"] == copy_url


def test_copy_of_link_without_content_keeps_url(fake_fetch):
    kakao, safari = TestClient(app), TestClient(app)
    res = kakao.post("/links", data={"url": "https://example.com/a"}, follow_redirects=False)
    url = res.headers["location"]
    copy_url = safari.post(url + "/copy", follow_redirects=False).headers["location"]
    page = safari.get(copy_url)
    assert "https://example.com/a" in page.text


def test_unknown_link_shows_korean_html_page():
    res = TestClient(app).get("/links/nope", headers={"accept": "text/html"})
    assert res.status_code == 404
    assert res.headers["content-type"].startswith("text/html")
    assert "링크를 찾을 수 없어요." in res.text


def test_copy_unknown_link_is_404():
    assert TestClient(app).post("/links/nope/copy").status_code == 404


def test_api_errors_are_utf8_json():
    res = TestClient(app).post("/links/nope/translations", json={"indices": [0]})
    assert res.status_code == 404
    assert "charset=utf-8" in res.headers["content-type"]
    assert res.json() == {"detail": "링크를 찾을 수 없어요."}
