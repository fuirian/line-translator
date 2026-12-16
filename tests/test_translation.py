import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.translation import CachedTranslator, TranslationError, build_translator
from app.translation.deepl import FREE_URL, PRO_URL, DeepLTranslator, _batches

client = TestClient(app)


def _open_link():
    res = client.post("/links", data={"url": "https://example.com/article"}, follow_redirects=False)
    return client.get(res.headers["location"])


# --- 화면 ---


def test_detail_shows_original_and_translation_line_by_line(fake_translator):
    res = _open_link()
    assert "The quick brown fox jumps over the lazy dog." in res.text
    assert "[ko] The quick brown fox jumps over the lazy dog." in res.text
    assert len(fake_translator.calls) == 1


def test_detail_translates_only_once_per_link(fake_translator):
    res = client.post("/links", data={"url": "https://example.com/a"}, follow_redirects=False)
    client.get(res.headers["location"])
    client.get(res.headers["location"])
    assert len(fake_translator.calls) == 1


def test_detail_without_api_key_shows_original_only():
    app.state.translator = None
    res = _open_link()
    assert "The quick brown fox" in res.text
    assert "[ko]" not in res.text
    assert "DEEPL_API_KEY" in res.text


def test_detail_shows_translation_error_and_keeps_original():
    class Broken:
        name = "broken"

        async def translate(self, texts, target_lang, source_lang=None):
            raise TranslationError("이번 달 무료 번역 한도를 다 썼어요.")

    app.state.translator = Broken()
    res = _open_link()
    assert "무료 번역 한도" in res.text
    assert "The quick brown fox" in res.text


def test_target_language_is_configurable():
    app.state.target_lang = "ja"
    res = _open_link()
    assert "[ja] The quick brown fox" in res.text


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
