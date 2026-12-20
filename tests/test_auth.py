from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app
from app.models import AuthSession


def new_client():
    return TestClient(app)


def signup(client, email="me@example.com", password="password123", confirm=None):
    return client.post(
        "/signup",
        data={"email": email, "password": password, "password_confirm": confirm or password},
        follow_redirects=False,
    )


def test_pages_render():
    c = new_client()
    assert "회원가입" in c.get("/signup").text
    assert "로그인" in c.get("/login").text
    home = c.get("/").text
    assert 'href="http://testserver/login"' in home


def test_signup_logs_in_and_shows_my_page():
    c = new_client()
    res = signup(c)
    assert res.status_code == 303
    assert "lt_session=" in res.headers["set-cookie"]
    assert "httponly" in res.headers["set-cookie"].lower()
    home = c.get("/").text
    assert "마이페이지" in home
    assert "로그아웃" in home
    assert "me@example.com" in c.get("/me").text


def test_password_is_hashed(fresh_db):
    signup(new_client())
    with fresh_db.session() as s:
        from app.models import User

        user = s.query(User).one()
    assert user.password_hash.startswith("$argon2")
    assert "password123" not in user.password_hash


@pytest.mark.parametrize(
    ("email", "password", "confirm", "message"),
    [
        ("not-an-email", "password123", None, "올바른 이메일"),
        ("me@example.com", "short", None, "8자 이상"),
        ("me@example.com", "password123", "different123", "서로 달라요"),
    ],
)
def test_signup_validation(email, password, confirm, message):
    res = signup(new_client(), email, password, confirm)
    assert res.status_code == 400
    assert message in res.text


def test_duplicate_email_is_rejected_case_insensitive():
    signup(new_client(), "Me@Example.com")
    res = signup(new_client(), "me@example.com")
    assert res.status_code == 400
    assert "이미 가입된 이메일" in res.text


def test_login_and_logout():
    signup(new_client())
    c = new_client()
    res = c.post(
        "/login",
        data={"email": "ME@example.com", "password": "password123"},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert "로그아웃" in c.get("/").text

    c.post("/logout", follow_redirects=False)
    home = c.get("/").text
    assert "로그아웃" not in home
    assert "회원가입" in home


def test_logout_invalidates_session_on_server():
    c = new_client()
    signup(c)
    token = c.cookies.get(auth.SESSION_COOKIE)
    c.post("/logout")
    other = new_client()
    other.cookies.set(auth.SESSION_COOKIE, token)
    assert "me@example.com" not in other.get("/").text


@pytest.mark.parametrize(
    ("email", "password"),
    [("me@example.com", "wrongpassword"), ("nobody@example.com", "password123")],
)
def test_login_failure_message_does_not_reveal_which_part(email, password):
    signup(new_client())
    res = new_client().post("/login", data={"email": email, "password": password})
    assert res.status_code == 400
    assert "이메일 또는 비밀번호가 올바르지 않아요" in res.text


def test_expired_session_is_ignored(fresh_db):
    c = new_client()
    signup(c)
    with fresh_db.session() as s:
        session = s.query(AuthSession).one()
        session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    assert "me@example.com" not in c.get("/").text


def test_session_token_is_stored_hashed(fresh_db):
    c = new_client()
    signup(c)
    token = c.cookies.get(auth.SESSION_COOKIE)
    with fresh_db.session() as s:
        stored = s.query(AuthSession).one().token_hash
    assert stored != token and len(stored) == 64


# --- 비회원 링크를 계정으로 옮기기 ---


def register_link(client, url="https://example.com/article"):
    return client.post("/links", data={"url": url}, follow_redirects=False).headers["location"]


def test_guest_links_move_to_account_on_signup():
    c = new_client()
    location = register_link(c)
    signup(c)
    assert c.get(location).status_code == 200
    # 다른 기기(쿠키 없음)에서 같은 계정으로 로그인해도 보인다.
    other = new_client()
    other.post("/login", data={"email": "me@example.com", "password": "password123"})
    assert other.get(location).status_code == 200


def test_account_links_are_hidden_after_logout():
    c = new_client()
    signup(c)
    location = register_link(c)
    assert c.get(location).status_code == 200
    c.post("/logout")
    # 내용은 보이지 않고, 이 브라우저로 가져올지 묻는 화면만 나온다
    res = c.get(location)
    assert "이 브라우저에서 열기" in res.text
    assert "example.com" not in res.text


def test_other_account_cannot_see_my_links():
    me = new_client()
    signup(me)
    location = register_link(me)
    other = new_client()
    signup(other, "other@example.com")
    res = other.get(location)
    assert "이 브라우저에서 열기" in res.text
    assert "https://example.com" not in res.text
