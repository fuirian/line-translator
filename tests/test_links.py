import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.url_validation import InvalidUrlError, normalize_url

client = TestClient(app)


def test_index_shows_form():
    res = client.get("/")
    assert res.status_code == 200
    assert 'name="url"' in res.text


def test_healthz_ok():
    res = client.get("/healthz")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_register_valid_link_redirects_to_detail():
    res = client.post("/links", data={"url": "https://example.com/article"}, follow_redirects=False)
    assert res.status_code == 303
    detail = client.get(res.headers["location"])
    assert detail.status_code == 200
    assert "https://example.com/article" in detail.text



def test_detail_shows_reading_progress():
    res = client.post("/links", data={"url": "https://example.com/article"}, follow_redirects=False)
    detail = client.get(res.headers["location"])
    assert "data-reading-progress" in detail.text
    assert "progress.js" in detail.text

def test_register_invalid_link_shows_error():
    res = client.post("/links", data={"url": "ftp://example.com"})
    assert res.status_code == 400
    assert "http 또는 https" in res.text


def test_unknown_link_is_404():
    assert client.get("/links/nope").status_code == 404


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("example.com/a", "https://example.com/a"),
        ("  HTTPS://example.com/a#top ", "https://example.com/a"),
        ("http://8.8.8.8/", "http://8.8.8.8/"),
    ],
)
def test_normalize_accepts(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "javascript:alert(1)",
        "http://localhost:8000",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://192.168.0.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://intranet/",
        "http://user:pw@example.com/",
        "http://example.com/a b",
        "https://example.com:99999/",
    ],
)
def test_normalize_rejects(raw):
    with pytest.raises(InvalidUrlError):
        normalize_url(raw)
