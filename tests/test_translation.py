import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.translation import CachedTranslator, TranslationError, build_translator
from app.translation.deepl import FREE_URL, PRO_URL, DeepLTranslator, _batches

client = TestClient(app)


# --- 화면과 문장별 번역 ---


def _register(url="https://example.com/article"):
    res = client.post("/links", data={"url": url}, follow_redirects=False)
    location = res.headers["location"]
    return location, location + "/translations"


def test_detail_does_not_translate_upfront(fake_translator):
    location, _ = _register()
    res = client.get(location)
    assert "The quick brown fox jumps over the lazy dog." in res.text
    assert "문장을 누르면 번역이 보여요" in res.text
    assert "reader.js" in res.text
    assert fake_translator.calls == []


def test_translate_only_requested_sentences(fake_translator):
    location, api = _register()
    client.get(location)
    fox = "The quick brown fox jumps over the lazy dog."
    res = client.post(api, json={"indices": [1]})  # 0번은 제목 "Test Article"
    assert res.status_code == 200
    assert res.json() == {"translations": {"1": f"[ko] {fox}"}}
    assert fake_translator.calls == [[fox]]


def test_translated_sentences_are_not_translated_again(fake_translator):
    location, api = _register()
    client.get(location)
    client.post(api, json={"indices": [0, 1]})
    res = client.post(api, json={"indices": [1, 2]})
    assert set(res.json()["translations"]) == {"1", "2"}
    assert len(fake_translator.calls) == 2
    assert len(fake_translator.calls[1]) == 1  # 2번만 새로 번역


def test_saved_translations_are_rendered_hidden(fake_translator):
    location, api = _register()
    client.get(location)
    client.post(api, json={"indices": [1]})
    res = client.get(location)
    assert "[ko] The quick brown fox" in res.text  # 숨김 상태로 미리 들어 있다
    assert 'aria-expanded="false"' in res.text


def test_translate_rejects_bad_indices():
    location, api = _register()
    client.get(location)
    assert client.post(api, json={"indices": [999]}).status_code == 400
    assert client.post(api, json={"indices": [-1]}).status_code == 400
    assert client.post(api, json={"indices": []}).status_code == 422
    assert client.post(api, json={"indices": list(range(201))}).status_code == 422


def test_translate_unknown_link_is_404():
    assert client.post("/links/nope/translations", json={"indices": [0]}).status_code == 404


def test_without_api_key_shows_original_only():
    app.state.translator = None
    location, api = _register()
    res = client.get(location)
    assert "The quick brown fox" in res.text
    assert "DEEPL_API_KEY" in res.text
    assert "reader.js" not in res.text
    assert client.post(api, json={"indices": [0]}).status_code == 503


def test_translation_error_is_returned_as_message():
    class Broken:
        name = "broken"

        async def translate(self, texts, target_lang, source_lang=None):
            raise TranslationError("이번 달 무료 번역 한도를 다 썼어요.")

    app.state.translator = Broken()
    location, api = _register()
    client.get(location)
    res = client.post(api, json={"indices": [0]})
    assert res.status_code == 502
    assert res.json()["detail"] == "이번 달 무료 번역 한도를 다 썼어요."


def test_target_language_is_configurable():
    app.state.target_lang = "ja"
    location, api = _register()
    client.get(location)
    assert client.post(api, json={"indices": [0]}).json()["translations"]["0"].startswith("[ja]")


# --- 캐시 ---


async def test_cache_skips_already_translated_sentences(fake_translator):
    cached = CachedTranslator(fake_translator)
    assert await cached.translate(["a", "b", "a"], "ko") == ["[ko] a", "[ko] b", "[ko] a"]
    assert await cached.translate(["b", "c"], "ko") == ["[ko] b", "[ko] c"]
    assert fake_translator.calls == [["a", "b"], ["c"]]
    await cached.translate(["a"], "ja")
    assert fake_translator.calls[-1] == ["a"]


# --- DeepL ---


def test_build_translator_needs_key():
    assert build_translator(Settings(deepl_api_key=None, target_lang="ko")) is None
    assert build_translator(Settings(deepl_api_key="k:fx", target_lang="ko")) is not None


async def test_deepl_request_format():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((str(request.url), request.headers["authorization"], body))
        return httpx.Response(
            200,
            json={
                "translations": [
                    {"detected_source_language": "ZH", "text": f"번역:{t}"} for t in body["text"]
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        result = await DeepLTranslator("abc:fx", client=c).translate(["你好。", "谢谢。"], "ko")

    assert result == ["번역:你好。", "번역:谢谢。"]
    url, auth, body = seen[0]
    assert url == FREE_URL
    assert auth == "DeepL-Auth-Key abc:fx"
    assert body == {"text": ["你好。", "谢谢。"], "target_lang": "KO"}  # 원문 언어는 자동 감지


def test_deepl_pro_key_uses_pro_url():
    assert DeepLTranslator("abc")._url == PRO_URL


@pytest.mark.parametrize(
    ("status", "message"),
    [(403, "키가 올바르지"), (456, "무료 번역 한도"), (429, "너무 많아요"), (500, "DeepL 500")],
)
async def test_deepl_errors_are_friendly(status, message):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(status))
    ) as c:
        with pytest.raises(TranslationError, match=message):
            await DeepLTranslator("abc:fx", client=c).translate(["hi"], "ko")


def test_batches_respect_limits():
    batches = _batches([f"s{i}" for i in range(120)])
    assert [len(b) for b in batches] == [50, 50, 20]
    big = _batches(["x" * 20_000, "y" * 20_000])
    assert len(big) == 2
