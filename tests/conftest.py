import os

# 기본은 SQLite 메모리 DB. TEST_DATABASE_URL을 주면 그 PostgreSQL로 테스트한다 (CI).
# 앱을 불러오기 전에 설정해야 한다.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
os.environ["DATABASE_URL"] = TEST_DATABASE_URL or "sqlite://"

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db import Base, Database  # noqa: E402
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
def clear_meaning_cache():
    """단어 뜻 캐시가 다른 테스트에 새지 않게 비운다."""
    from app.dictionary import clear_cache

    clear_cache()
    yield
    clear_cache()


@pytest.fixture(autouse=True)
def no_aligner():
    """단어 정렬용 Azure 엔진은 기본으로 끈다. 필요한 테스트에서 가짜를 넣는다."""
    original = app.state.aligner
    app.state.aligner = None
    yield
    app.state.aligner = original


@pytest.fixture(autouse=True)
def no_speaker():
    """음성 API는 기본으로 끈다. 필요한 테스트에서 가짜를 넣는다."""
    original = app.state.speaker
    app.state.speaker = None
    yield
    app.state.speaker = original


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


@pytest.fixture(scope="session")
def postgres_db():
    """PostgreSQL은 테스트 시작 때 한 번만 비우고 마이그레이션을 적용한다."""
    if not TEST_DATABASE_URL:
        yield None
        return
    db = Database(TEST_DATABASE_URL)
    with db.engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    db.migrate()
    yield db
    db.engine.dispose()


@pytest.fixture(autouse=True)
def fresh_db(postgres_db):
    """테스트마다 빈 DB. PostgreSQL이면 모든 테이블을 비운다."""
    if postgres_db is not None:
        db = postgres_db
        tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
        with db.engine.begin() as conn:
            conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    else:
        db = Database("sqlite://")
        db.create_tables()
    original = app.state.db
    app.state.db = db
    yield db
    app.state.db = original
