import httpx
from fastapi.testclient import TestClient

from app.main import app
from app.translation import FallbackTranslator, Translated
from app.translation.azure import AzureTranslator
from tests.test_auth import signup

FOX = "The quick brown fox jumps over the lazy dog."
# "fox"(16~18) → "여우"(0~1)
FOX_ALIGNMENT = "16:18-0:1"


class AligningTranslator:
    """Azure처럼 번역과 단어 정렬을 함께 주는 가짜 엔진."""

    name = "azure"

    def __init__(self, alignment=FOX_ALIGNMENT):
        self.alignment = alignment
        self.calls = []

    async def translate_detailed(self, texts, target_lang, source_lang=None):
        self.calls.append(list(texts))
        return [Translated(f"여우 {t}", self.alignment) for t in texts]

    async def translate(self, texts, target_lang, source_lang=None):
        return [t.text for t in await self.translate_detailed(texts, target_lang, source_lang)]


def open_link(client):
    res = client.post("/links", data={"url": "https://example.com/a"}, follow_redirects=False)
    link_id = res.headers["location"].rsplit("/", 1)[-1]
    client.get(f"/links/{link_id}")
    return link_id


def test_static_files_have_version_query():
    page = TestClient(app).get("/").text
    assert "style.css?v=" in page


def test_translations_return_and_store_alignment():
    app.state.translator = FallbackTranslator([AligningTranslator()])
    c = TestClient(app)
    link_id = open_link(c)
    res = c.post(f"/links/{link_id}/translations", json={"indices": [1]})
    assert res.json()["alignments"] == {"1": FOX_ALIGNMENT}
    page = c.get(f"/links/{link_id}").text
    assert f'data-alignment="{FOX_ALIGNMENT}"' in page


def test_engine_without_alignment_returns_none(fake_translator):
    c = TestClient(app)
    link_id = open_link(c)
    res = c.post(f"/links/{link_id}/translations", json={"indices": [1]})
    assert res.json()["alignments"] == {}


def test_alignment_endpoint_uses_saved_alignment():
    aligner = AligningTranslator()
    app.state.translator = aligner
    c = TestClient(app)
    link_id = open_link(c)
    c.post(f"/links/{link_id}/translations", json={"indices": [1]})
    app.state.aligner = aligner
    res = c.post(f"/links/{link_id}/alignment", json={"index": 1})
    assert res.json() == {"translation": f"여우 {FOX}", "alignment": FOX_ALIGNMENT}
    assert len(aligner.calls) == 1  # 다시 번역하지 않는다


def test_alignment_endpoint_retranslates_old_translation_once(fake_translator):
    c = TestClient(app)
    link_id = open_link(c)
    c.post(f"/links/{link_id}/translations", json={"indices": [1]})  # 정렬 없는 번역
    aligner = AligningTranslator()
    app.state.aligner = aligner
    first = c.post(f"/links/{link_id}/alignment", json={"index": 1}).json()
    assert first == {"translation": f"여우 {FOX}", "alignment": FOX_ALIGNMENT}
    again = c.post(f"/links/{link_id}/alignment", json={"index": 1}).json()
    assert again == first
    assert aligner.calls == [[FOX]]


def test_alignment_endpoint_remembers_when_engine_gives_none():
    aligner = AligningTranslator(alignment=None)
    app.state.aligner = aligner
    c = TestClient(app)
    link_id = open_link(c)
    assert c.post(f"/links/{link_id}/alignment", json={"index": 1}).json()["alignment"] == ""
    c.post(f"/links/{link_id}/alignment", json={"index": 1})
    assert len(aligner.calls) == 1


def test_alignment_endpoint_without_azure():
    c = TestClient(app)
    link_id = open_link(c)
    res = c.post(f"/links/{link_id}/alignment", json={"index": 1})
    assert res.json() == {"translation": None, "alignment": ""}


def test_alignment_endpoint_checks_owner_and_index():
    app.state.aligner = AligningTranslator()
    owner = TestClient(app)
    link_id = open_link(owner)
    assert owner.post(f"/links/{link_id}/alignment", json={"index": 99}).status_code == 400
    other = TestClient(app)
    assert other.post(f"/links/{link_id}/alignment", json={"index": 1}).status_code == 404


async def test_azure_requests_and_parses_alignment():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["includeAlignment"] == "true"
        return httpx.Response(
            200,
            json=[
                {"translations": [{"text": "여우", "alignment": {"proj": "0:2-0:1"}}]},
                {"translations": [{"text": "안녕"}]},
            ],
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await AzureTranslator("key", client=client).translate_detailed(["fox", "hi"], "ko")
    assert result == [Translated("여우", "0:2-0:1"), Translated("안녕", None)]


def test_vocab_ignores_translated_sentence_and_translates_word_alone(fake_translator):
    """번역문 속 의역 대신, 사전에 없으면 단어만 따로 번역한 뜻을 저장한다."""
    app.state.dictionary = None
    c = TestClient(app)
    signup(c)
    link_id = open_link(c)
    res = c.post(
        "/vocab",
        json={"word": "fox", "link_id": link_id, "sentence_index": 1, "context_meaning": "여우가"},
    )
    assert res.json()["meaning"] == "[ko] fox"
    assert fake_translator.calls[-1] == ["fox"]
