import httpx
import pytest
from fastapi.testclient import TestClient

from app.dictionary import AzureDictionary, Meaning, Sense, find_meaning
from app.main import app
from app.models import VocabWord
from app.translation.base import TranslationError
from tests.test_auth import signup


class FakeDictionary:
    def __init__(self, senses=None, error=False):
        self.senses = senses or []
        self.error = error
        self.calls = []

    async def lookup(self, word, source_lang, target_lang):
        self.calls.append((word, source_lang, target_lang))
        if self.error:
            raise TranslationError("boom")
        return self.senses


@pytest.fixture(autouse=True)
def fake_dictionary():
    dictionary = FakeDictionary([Sense("여우", "명사")])
    original = app.state.dictionary
    app.state.dictionary = dictionary
    yield dictionary
    app.state.dictionary = original


def member(email="me@example.com"):
    c = TestClient(app)
    signup(c, email=email)
    return c


def open_link(client):
    res = client.post("/links", data={"url": "https://example.com/a"}, follow_redirects=False)
    link_id = res.headers["location"].rsplit("/", 1)[-1]
    client.get(f"/links/{link_id}")  # 본문을 가져와 저장
    return link_id


# --- 권한 ---


def test_guest_cannot_add_word(fresh_db):
    c = TestClient(app)
    res = c.post("/vocab", json={"word": "fox"})
    assert res.status_code == 401
    assert "가입" in res.json()["detail"]
    assert "/signup" in res.json()["signup_url"]
    with fresh_db.session() as s:
        assert s.query(VocabWord).count() == 0


def test_guest_vocab_page_shows_signup_prompt():
    res = TestClient(app).get("/vocab")
    assert res.status_code == 200
    assert "가입하면 단어장을 쓸 수 있어요" in res.text


def test_guest_cannot_edit_or_delete():
    c = TestClient(app)
    assert c.post("/vocab/1/delete", follow_redirects=False).status_code == 303
    assert c.post("/vocab/1/edit", data={"meaning": "x"}, follow_redirects=False).status_code == 303


def test_users_only_see_their_own_words():
    a = member("a@example.com")
    a.post("/vocab", json={"word": "fox"})
    b = member("b@example.com")
    assert "fox" not in b.get("/vocab").text
    word_id = a.post("/vocab", json={"word": "fox"}).json()["id"]
    assert b.post(f"/vocab/{word_id}/delete").status_code == 404
    assert b.post(f"/vocab/{word_id}/edit", data={"meaning": "x"}).status_code == 404
    assert "fox" in a.get("/vocab").text


def test_cannot_attach_someone_elses_link():
    a = member("a@example.com")
    link_id = open_link(a)
    b = member("b@example.com")
    res = b.post("/vocab", json={"word": "fox", "link_id": link_id, "sentence_index": 0})
    assert res.status_code == 404


# --- 저장 ---


def test_add_word_with_sentence_from_link(fresh_db, fake_dictionary):
    c = member()
    link_id = open_link(c)
    res = c.post("/vocab", json={"word": " Fox, ", "link_id": link_id, "sentence_index": 1})
    assert res.status_code == 201
    data = res.json()
    assert data == {"id": data["id"], "word": "Fox", "meaning": "여우 (명사)", "created": True}
    assert fake_dictionary.calls == [("Fox", "en", "ko")]
    with fresh_db.session() as s:
        word = s.query(VocabWord).one()
    assert word.sentence == "The quick brown fox jumps over the lazy dog."
    assert word.source_url == "https://example.com/a"
    assert word.lang == "en"


def test_same_word_is_saved_once(fake_dictionary):
    c = member()
    first = c.post("/vocab", json={"word": "fox"})
    again = c.post("/vocab", json={"word": "FOX"})
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json()["created"] is False
    assert again.json()["id"] == first.json()["id"]
    # 이미 있는 단어는 사전을 다시 부르지 않는다 (비용)
    assert len(fake_dictionary.calls) <= 1


def test_empty_or_long_word_is_rejected():
    c = member()
    assert c.post("/vocab", json={"word": " ... "}).status_code == 400
    assert c.post("/vocab", json={"word": "a" * 150}).status_code == 400


def test_falls_back_to_translator_when_not_in_dictionary(fake_dictionary, fake_translator):
    fake_dictionary.senses = []
    c = member()
    link_id = open_link(c)
    res = c.post("/vocab", json={"word": "remarkable", "link_id": link_id})
    assert res.json()["meaning"] == "[ko] remarkable"


def test_meaning_empty_when_nothing_available():
    app.state.dictionary = None
    original = app.state.translator
    app.state.translator = None
    try:
        res = member().post("/vocab", json={"word": "fox"})
    finally:
        app.state.translator = original
    assert res.status_code == 201
    assert res.json()["meaning"] == ""


# --- 목록·검색·수정·삭제 ---


def test_list_search_edit_delete():
    c = member()
    fox = c.post("/vocab", json={"word": "fox"}).json()["id"]
    c.post("/vocab", json={"word": "dog"})

    page = c.get("/vocab").text
    assert "fox" in page and "dog" in page
    assert "단어 2개" in page

    found = c.get("/vocab", params={"q": "여우"}).text  # 뜻으로도 찾는다
    assert "단어 2개" not in found and "검색 결과" in found

    res = c.post(
        f"/vocab/{fox}/edit",
        data={"meaning": "여우, 교활한 사람", "note": "소설 1장", "q": "", "page": 1},
        follow_redirects=False,
    )
    assert res.status_code == 303
    page = c.get("/vocab", params={"q": "소설"}).text
    assert "여우, 교활한 사람" in page and "소설 1장" in page

    memo = c.get("/vocab", params={"memo": 1}).text  # "메모 있음" 필터
    assert "단어 1개" in memo and ">fox<" in memo and ">dog<" not in memo

    assert c.post(f"/vocab/{fox}/delete", follow_redirects=False).status_code == 303
    assert "단어 1개" in c.get("/vocab").text


def test_search_escapes_like_wildcards():
    c = member()
    c.post("/vocab", json={"word": "fox"})
    assert "단어 0개" in c.get("/vocab", params={"q": "%"}).text


def test_pagination():
    from app import vocab as vocab_module

    c = member()
    original = vocab_module.PAGE_SIZE
    vocab_module.PAGE_SIZE = 2
    try:
        for w in ["one", "two", "three"]:
            c.post("/vocab", json={"word": w})
        first = c.get("/vocab").text
        second = c.get("/vocab", params={"page": 2}).text
    finally:
        vocab_module.PAGE_SIZE = original
    assert "1 / 2" in first and "three" in first and "one" not in first
    assert "one" in second


def test_reader_page_has_vocab_hooks():
    c = member()
    link_id = open_link(c)
    page = c.get(f"/links/{link_id}").text
    assert 'data-logged-in="true"' in page
    assert "vocab.js" in page
    assert 'href="http://testserver/vocab"' in page  # 상단 메뉴바


def test_guest_reader_page_marks_not_logged_in():
    c = TestClient(app)
    res = c.post("/links", data={"url": "https://example.com/a"})
    assert 'data-logged-in="false"' in res.text


# --- 사전 ---


def test_meaning_text_groups_by_part_of_speech():
    meaning = Meaning([Sense("날다", "동사"), Sense("비행하다", "동사"), Sense("파리", "명사")])
    assert meaning.as_text() == "날다, 비행하다 (동사) · 파리 (명사)"


async def test_find_meaning_prefers_dictionary(fake_translator):
    dictionary = FakeDictionary([Sense("여우", "명사")])
    meaning = await find_meaning("fox", "en", "ko", dictionary, fake_translator)
    assert meaning.source == "dictionary"
    assert fake_translator.calls == []


async def test_find_meaning_survives_dictionary_error(fake_translator):
    meaning = await find_meaning("fox", "en", "ko", FakeDictionary(error=True), fake_translator)
    assert meaning.source == "translation"


async def test_azure_dictionary_parses_response():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["from"] == "en"
        assert request.url.params["to"] == "ko"
        return httpx.Response(
            200,
            json=[
                {
                    "translations": [
                        {"displayTarget": "파리", "posTag": "NOUN", "confidence": 0.3},
                        {"displayTarget": "날다", "posTag": "VERB", "confidence": 0.6},
                        {"displayTarget": "날다", "posTag": "OTHER", "confidence": 0.1},
                    ]
                }
            ],
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    senses = await AzureDictionary("key", "koreacentral", client).lookup("fly", "en", "ko")
    assert senses == [Sense("날다", "동사"), Sense("파리", "명사")]


async def test_azure_dictionary_skips_non_english_pairs():
    def handler(request):  # 불리면 안 된다
        raise AssertionError

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await AzureDictionary("key", None, client).lookup("chat", "fr", "ko") == []


def test_vocab_page_links_back_to_sentence():
    c = member()
    link_id = open_link(c)
    c.post("/vocab", json={"word": "fox", "link_id": link_id, "sentence_index": 1})
    page = c.get("/vocab").text
    assert f'href="http://testserver/links/{link_id}#s2"' in page
    assert "원문에서 보기" in page


def test_word_without_link_has_no_back_button():
    c = member()
    c.post("/vocab", json={"word": "fox"})
    assert "원문에서 보기" not in c.get("/vocab").text


async def test_find_meaning_normalizes_curly_apostrophe(fake_translator):
    dictionary = FakeDictionary([])
    meaning = await find_meaning("Australia’s", "en", "ko", dictionary, fake_translator)
    assert dictionary.calls[0][0] == "Australia's"
    assert fake_translator.calls == [["Australia's"]]  # 사전에 없으면 단어만 번역
    assert meaning.as_text() == "[ko] Australia's"


async def test_find_meaning_tries_lowercase_for_sentence_start():
    class LowercaseOnly(FakeDictionary):
        async def lookup(self, word, source_lang, target_lang):
            self.calls.append(word)
            return [Sense("십대", "명사")] if word == "teenagers" else []

    dictionary = LowercaseOnly()
    meaning = await find_meaning("Teenagers", "en", "ko", dictionary, None)
    assert dictionary.calls == ["Teenagers", "teenagers"]
    assert meaning.source == "dictionary"


# --- 드래그하면 바로 보는 사전 뜻 (저장 없이) ---


def test_guest_can_look_up_word_without_saving(fresh_db, fake_dictionary):
    c = TestClient(app)
    link_id = open_link(c)
    res = c.post(f"/links/{link_id}/lookup", json={"word": " Fox, "})
    assert res.status_code == 200
    data = res.json()
    assert data["word"] == "Fox"
    assert data["senses"] == [{"text": "여우", "pos": "명사"}]
    assert data["meaning"] == "여우 (명사)"
    assert data["source"] == "dictionary"
    assert fake_dictionary.calls[0] == ("Fox", "en", "ko")
    with fresh_db.session() as s:
        assert s.query(VocabWord).count() == 0


def test_lookup_needs_own_link():
    owner = TestClient(app)
    link_id = open_link(owner)
    res = TestClient(app).post(f"/links/{link_id}/lookup", json={"word": "fox"})
    assert res.status_code == 404


def test_lookup_result_is_reused_when_saving(fake_dictionary):
    c = member()
    link_id = open_link(c)
    c.post(f"/links/{link_id}/lookup", json={"word": "fox"})
    c.post("/vocab", json={"word": "fox", "link_id": link_id, "sentence_index": 0})
    assert len(fake_dictionary.calls) == 1


@pytest.mark.anyio
async def test_failed_lookup_is_not_cached(fake_translator):
    dictionary = FakeDictionary([])
    assert (await find_meaning("zzz", "en", "ko", dictionary, None)).senses == []
    dictionary.senses = [Sense("뜻")]
    assert (await find_meaning("zzz", "en", "ko", dictionary, None)).senses == [Sense("뜻")]


def test_reader_page_has_lookup_url():
    c = TestClient(app)
    link_id = open_link(c)
    assert f"/links/{link_id}/lookup" in c.get(f"/links/{link_id}").text
