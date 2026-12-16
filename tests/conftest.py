import os

# 테스트는 파일 DB를 만들지 않고 메모리 DB를 쓴다 (앱을 불러오기 전에 설정).
os.environ["DATABASE_URL"] = "sqlite://"

import pytest  # noqa: E402

from app.db import Database  # noqa: E402
from app.fetcher import FetchedPage  # noqa: E402
from app.main import app  # noqa: E402

ARTICLE_HTML = """<!DOCTYPE html>
<html lang="en"><head><title>Test Article | Example News</title></head>
<body>
<nav><a href="/">Home</a> <a href="/world">World</a> <a href="/login">Log in</a></nav>
<article>
<h1>Test Article</h1>
<p>The quick brown fox jumps over the lazy dog. Dr. Smith said it was remarkable!
Was it really? Nobody knows for sure.</p>
<p>Scientists observed the fox for three weeks in the forest near the village,
and they recorded every jump in a notebook.</p>
</article>
<footer>Copyright 2026 Example News. All rights reserved.</footer>
</body></html>"""


class FakeTranslator:
    name = "fake"

    def __init__(self):
        self.calls = []

    async def translate(self, texts, target_lang, source_lang=None):
        self.calls.append(list(texts))
        return [f"[{target_lang}] {t}" for t in texts]


@pytest.fixture(autouse=True)
def fake_translator():
    """기본은 가짜 번역기. 실제 DeepL을 부르지 않는다."""
    translator = FakeTranslator()
    original = (app.state.translator, app.state.target_lang)
    app.state.translator = translator
    app.state.target_lang = "ko"
    yield translator
    app.state.translator, app.state.target_lang = original


@pytest.fixture(autouse=True)
def fake_fetch():
    """테스트에서는 실제 인터넷에 접속하지 않는다."""
    calls = []

    async def _fetch(url):
        calls.append(url)
        return FetchedPage(url=url, html=ARTICLE_HTML)

    original = app.state.fetch_html
    app.state.fetch_html = _fetch
    yield calls
    app.state.fetch_html = original


@pytest.fixture(autouse=True)
def fresh_db():
    """테스트마다 빈 메모리 DB."""
    db = Database("sqlite://")
    db.create_tables()
    original = app.state.db
    app.state.db = db
    yield db
    app.state.db = original
