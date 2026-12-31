import re

from fastapi.testclient import TestClient

from app.main import app
from app.models import SavedSentence
from app.translation.base import TranslationError
from tests.test_auth import signup

FOX = "The quick brown fox jumps over the lazy dog."


def member(email="me@example.com"):
    c = TestClient(app)
    signup(c, email=email)
    return c


def open_link(client):
    res = client.post("/links", data={"url": "https://example.com/a"}, follow_redirects=False)
    link_id = res.headers["location"].rsplit("/", 1)[-1]
    client.get(f"/links/{link_id}")
    return link_id


def test_guest_cannot_save(fresh_db):
    c = TestClient(app)
    link_id = open_link(c)
    res = c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    assert res.status_code == 401
    assert "가입" in res.json()["detail"]
    with fresh_db.session() as s:
        assert s.query(SavedSentence).count() == 0


def test_guest_page_shows_signup_prompt():
    assert "가입하면 문장을 저장할 수 있어요" in TestClient(app).get("/sentences").text


def test_save_sentence_translates_and_stores(fresh_db, fake_translator):
    c = member()
    link_id = open_link(c)
    res = c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    assert res.status_code == 201
    assert res.json()["text"] == FOX
    assert res.json()["translation"] == f"[ko] {FOX}"
    assert fake_translator.calls == [[FOX]]
    with fresh_db.session() as s:
        row = s.query(SavedSentence).one()
    assert row.source_url == "https://example.com/a"
    assert row.lang == "en"
    assert row.sentence_index == 1


def test_uses_existing_translation_and_saves_once(fake_translator):
    c = member()
    link_id = open_link(c)
    c.post(f"/links/{link_id}/translations", json={"indices": [1]})
    first = c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    again = c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["created"] is False
    assert len(fake_translator.calls) == 1  # 저장할 때 다시 번역하지 않는다


def test_saves_original_even_if_translation_fails(fake_translator):
    async def broken(*args, **kwargs):
        raise TranslationError("boom")

    fake_translator.translate = broken
    c = member()
    link_id = open_link(c)
    res = c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    assert res.status_code == 201
    assert res.json()["translation"] == ""


def test_rejects_bad_index_and_other_users_link():
    a = member("a@example.com")
    link_id = open_link(a)
    assert a.post("/sentences", json={"link_id": link_id, "sentence_index": 99}).status_code == 400
    b = member("b@example.com")
    assert b.post("/sentences", json={"link_id": link_id, "sentence_index": 1}).status_code == 404


def test_reader_marks_saved_sentences():
    c = member()
    link_id = open_link(c)
    page = c.get(f"/links/{link_id}").text
    assert page.count('aria-pressed="false"') >= 2 and "sentences.js" in page
    c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    page = c.get(f"/links/{link_id}").text
    assert 'class="line-save saved" aria-pressed="true"' in page


def test_unsave_from_reader_asks_only_when_note_exists():
    c = member()
    link_id = open_link(c)
    body = {"link_id": link_id, "sentence_index": 1}
    c.post("/sentences", json=body)
    c.post("/sentences", json={**body, "sentence_index": 3})

    # 메모가 없으면 바로 취소, 이미 취소했어도 성공. 다른 문장은 그대로
    assert c.delete("/sentences", params=body).json() == {"saved": False}
    assert c.delete("/sentences", params=body).status_code == 200
    assert "문장 1개" in c.get("/sentences").text
    assert c.get(f"/links/{link_id}").text.count("line-save saved") == 1

    # 메모가 있으면 확인하기 전에는 지우지 않는다
    sid = c.post("/sentences", json=body).json()["id"]
    c.post(f"/sentences/{sid}/edit", data={"note": "좋은 표현"})
    res = c.delete("/sentences", params=body)
    assert res.status_code == 409 and "메모" in res.json()["detail"]
    assert "좋은 표현" in c.get("/sentences").text
    assert c.delete("/sentences", params={**body, "with_note": True}).status_code == 200
    assert "좋은 표현" not in c.get("/sentences").text


def test_unsave_is_members_own_only():
    a = member("a@example.com")
    link_id = open_link(a)
    body = {"link_id": link_id, "sentence_index": 1}
    a.post("/sentences", json=body)
    assert TestClient(app).delete("/sentences", params=body).status_code == 401
    member("b@example.com").delete("/sentences", params={**body, "with_note": True})
    assert "문장 1개" in a.get("/sentences").text


def test_list_search_note_delete_and_back_link():
    c = member()
    link_id = open_link(c)
    first = c.post("/sentences", json={"link_id": link_id, "sentence_index": 1}).json()["id"]
    c.post("/sentences", json={"link_id": link_id, "sentence_index": 3})

    page = c.get("/sentences").text
    assert "문장 2개" in page
    assert f'href="http://testserver/links/{link_id}#s2"' in page

    assert "문장 1개" in c.get("/sentences", params={"q": "lazy dog"}).text
    assert "문장 1개" in c.get("/sentences", params={"q": "[ko] the quick"}).text  # 번역으로도

    c.post(f"/sentences/{first}/edit", data={"note": "좋은 표현"})
    assert "좋은 표현" in c.get("/sentences", params={"q": "좋은"}).text

    # "메모 있음" 필터: 메모를 쓴 문장만, 삭제·수정 뒤에도 필터를 유지한다
    memo = c.get("/sentences", params={"memo": 1}).text
    assert "문장 1개" in memo and "좋은 표현" in memo and 'name="memo" value="1"' in memo
    assert "문장 0개" in c.get("/sentences", params={"memo": 1, "q": "없는말"}).text
    res = c.post(
        f"/sentences/{first}/edit", data={"note": " ", "memo": "1"}, follow_redirects=False
    )
    assert "memo=1" in res.headers["location"]
    assert "메모가 있는 문장이 없어요" in c.get("/sentences", params={"memo": 1}).text

    assert c.post(f"/sentences/{first}/delete", follow_redirects=False).status_code == 303
    assert "문장 1개" in c.get("/sentences").text


def test_users_cannot_touch_others_sentences():
    a = member("a@example.com")
    link_id = open_link(a)
    sid = a.post("/sentences", json={"link_id": link_id, "sentence_index": 1}).json()["id"]
    b = member("b@example.com")
    assert "lazy dog" not in b.get("/sentences").text
    assert b.post(f"/sentences/{sid}/delete").status_code == 404
    assert b.post(f"/sentences/{sid}/edit", data={"note": "x"}).status_code == 404


def test_menu_bar_and_my_page(fresh_db):
    c = member()
    link_id = open_link(c)
    c.post("/sentences", json={"link_id": link_id, "sentence_index": 1})
    c.post("/vocab", json={"word": "fox"})

    home = c.get("/").text
    for href in ("/vocab", "/sentences", "/me"):
        assert f'href="http://testserver{href}"' in home

    vocab_page = c.get("/vocab").text
    assert 'class="active" aria-current="page">단어장' in vocab_page
    assert 'class="active" aria-current="page">저장한 문장' in c.get("/sentences").text

    me = c.get("/me").text
    assert 'aria-current="page">마이페이지' in me
    assert "me@example.com" in me
    # 아이디(이메일)는 상단에 띄우지 않는다.
    assert "me@example.com" not in home
    assert '<span class="my-stat-number">1</span>' in me


def test_guest_menu_and_my_page_needs_login():
    c = TestClient(app)
    home = c.get("/").text
    assert 'class="active" aria-current="page">번역<' in home
    assert 'href="http://testserver/sentences"' in home
    # 단어장·마이페이지는 회원만 메뉴에 보인다.
    assert 'href="http://testserver/vocab"' not in home
    assert 'href="http://testserver/me"' not in home
    res = c.get("/me", follow_redirects=False)
    assert res.headers["location"] == "http://testserver/login"


def _panel_tag(html: str, name: str) -> str:
    return re.search(rf'<div id="panel-{name}"[^>]*>', html).group()


def test_translate_page_has_link_and_text_panels():
    """두 입력칸을 모두 보내고, 주소에 맞는 쪽만 보인다."""
    c = TestClient(app)
    home = c.get("/").text
    assert "hidden" not in _panel_tag(home, "link")
    assert "hidden" in _panel_tag(home, "text")

    text_mode = c.get("/?mode=text").text
    assert 'class="active" aria-current="page">번역<' in text_mode
    assert "hidden" in _panel_tag(text_mode, "link")
    assert "hidden" not in _panel_tag(text_mode, "text")

    # 붙여넣기 오류는 텍스트 쪽을 연 채로 보여준다.
    error = c.post("/texts", data={"text": " "}).text
    assert "hidden" not in _panel_tag(error, "text")
    assert "hidden" in _panel_tag(error, "link")
