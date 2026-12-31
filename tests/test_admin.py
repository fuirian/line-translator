import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from tests.test_auth import signup
from tests.test_sentences import member, open_link
from tests.test_speech import speaker  # noqa: F401

ADMIN = "admin@example.com"


@pytest.fixture
def set_admins():
    original = app.state.admin_emails

    def _set(*emails):
        app.state.admin_emails = frozenset(emails)

    yield _set
    app.state.admin_emails = original


def test_admin_emails_setting(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", " Admin@Example.com, ,two@example.com ")
    assert get_settings().admin_emails == {ADMIN, "two@example.com"}
    monkeypatch.setenv("ADMIN_EMAILS", "")
    assert get_settings().admin_emails == frozenset()


def test_admin_uses_paid_features_without_paying(speaker, set_admins):  # noqa: F811
    admin, other = member(ADMIN), member("other@example.com")
    set_admins(ADMIN)
    for c, status in ((admin, 200), (other, 403)):
        link_id = open_link(c)
        assert c.get(f"/links/{link_id}/sentences/1/speech").status_code == status
        assert ("listen locked" in c.get(f"/links/{link_id}").text) == (status == 403)
        assert ("관리자" in c.get("/me").text) == (status == 200)


def test_nobody_can_sign_up_with_admin_email(set_admins):
    set_admins(ADMIN)
    c = TestClient(app)
    res = signup(c, " ADMIN@example.com ")
    assert res.status_code == 400
    assert "이미 가입된 이메일이에요." in res.text
    assert c.get("/me", follow_redirects=False).status_code == 303
