import pytest

from app.fetcher import FetchedPage
from app.main import app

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
