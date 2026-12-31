from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.main import app, host, kst_date
from app.models import LibraryItem
from tests.test_sentences import member, open_link

COUNT = 6  # conftest 기사의 문장 수 (제목 포함)


def save(client, link_id, position=0):
    return client.post(f"/library/{link_id}", json={"position": position})


def test_guest_gets_signup_notice(fresh_db):
    c = TestClient(app)
    link_id = open_link(c)
    assert "라이브러리에 저장" in c.get(f"/links/{link_id}").text  # 버튼은 보인다
    res = save(c, link_id)
    assert res.status_code == 401 and "가입" in res.json()["detail"]
    assert c.put(f"/library/{link_id}/position", json={"position": 1}).status_code == 401
    assert c.delete(f"/library/{link_id}").status_code == 401
    page = c.get("/library").text
    assert "가입하면" in page
    assert ">라이브러리</a>" not in page  # 메뉴는 회원만
    with fresh_db.session() as s:
        assert s.query(LibraryItem).count() == 0


def test_save_list_and_open():
    c = member()
    link_id = open_link(c)
    res = save(c, link_id, 1)
    assert res.status_code == 201
    assert res.json() == {"saved": True, "created": True, "position": 1}

    page = c.get("/library").text
    assert "글 1개" in page and "Test Article" in page and "example.com" in page
    assert f'href="http://testserver/links/{link_id}"' in page
    assert f"2 / {COUNT} 문장" in page
    assert 'aria-current="page">라이브러리' in page

    reader = c.get(f"/links/{link_id}").text
    assert "라이브러리에 저장됨" in reader and 'data-position="1"' in reader


def test_saving_again_keeps_position(fresh_db):
    c = member()
    link_id = open_link(c)
    save(c, link_id, 3)
    again = save(c, link_id, 0)
    assert again.status_code == 200
    assert again.json() == {"saved": True, "created": False, "position": 3}
    with fresh_db.session() as s:
        assert s.query(LibraryItem).count() == 1


def test_position_is_remembered_and_validated():
    c = member()
    link_id = open_link(c)
    url = f"/library/{link_id}/position"
    assert c.put(url, json={"position": 1}).status_code == 404  # 저장하지 않은 글
    save(c, link_id)
    assert c.put(url, json={"position": COUNT - 1}).status_code == 200
    assert f'data-position="{COUNT - 1}"' in c.get(f"/links/{link_id}").text
    assert c.put(url, json={"position": COUNT}).status_code == 404
    assert c.put(url, json={"position": -1}).status_code == 422
    assert save(c, open_link(c), COUNT).status_code == 400


def test_recently_read_comes_first():
    c = member()
    first, second = open_link(c), open_link(c)
    save(c, first)
    save(c, second)
    page = c.get("/library").text
    assert page.index(second) < page.index(first)
    c.put(f"/library/{first}/position", json={"position": 2})
    page = c.get("/library").text
    assert page.index(first) < page.index(second)


def test_remove_from_reader_and_from_list():
    c = member()
    link_id = open_link(c)
    save(c, link_id)
    assert c.delete(f"/library/{link_id}").json() == {"saved": False}
    assert "글 0개" in c.get("/library").text

    save(c, link_id)
    assert c.post(f"/library/{link_id}/delete", follow_redirects=False).status_code == 303
    assert "글 0개" in c.get("/library").text
    assert c.get(f"/links/{link_id}").status_code == 200  # 글은 그대로 남는다


def test_users_cannot_touch_others_library():
    a = member("a@example.com")
    link_id = open_link(a)
    save(a, link_id, 2)
    b = member("b@example.com")
    assert save(b, link_id).status_code == 404
    assert b.put(f"/library/{link_id}/position", json={"position": 0}).status_code == 404
    assert b.post(f"/library/{link_id}/delete").status_code == 404
    b.delete(f"/library/{link_id}")
    assert "글 0개" in b.get("/library").text
    assert f"3 / {COUNT} 문장" in a.get("/library").text


def test_pasted_text_has_no_source_link():
    c = member()
    res = c.post("/texts", data={"title": "메모", "text": "Hello. Bye."}, follow_redirects=False)
    save(c, res.headers["location"].rsplit("/", 1)[-1])
    page = c.get("/library").text
    assert "붙여넣은 글" in page and "출처" not in page


def test_display_helpers():
    assert kst_date(datetime(2026, 12, 31, 15, 0, tzinfo=UTC)) == "2027년 1월 1일"
    assert kst_date(datetime(2026, 12, 31, 14, 59)) == "2026년 12월 31일"  # SQLite
    assert host("https://www.example.com/a") == "example.com"
