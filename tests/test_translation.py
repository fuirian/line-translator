import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.translation import FallbackTranslator, TranslationError, build_translator
from app.translation.azure import AzureTranslator
from app.translation.base import COOLDOWN_QUOTA, QuotaExceededError, make_batches
from app.translation.deepl import FREE_URL, PRO_URL, DeepLTranslator
from app.translation.google import GoogleTranslator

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
    assert res.json() == {"translations": {"1": f"[ko] {fox}"}, "alignments": {}}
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


def test_title_is_translated_on_request(fake_translator):
    location, _ = _register()
    res = client.get(location)
    assert 'class="title-original"' in res.text
    assert "title-translation" in res.text
    assert fake_translator.calls == []  # 처음에는 번역하지 않는다

    res = client.post(location + "/title-translation")
    assert res.status_code == 200
    assert res.json() == {"translation": "[ko] Test Article"}
    assert fake_translator.calls == [["Test Article"]]

    # 한 번 번역한 제목은 다시 번역하지 않고, 화면에 숨김으로 미리 들어 있다
    assert client.post(location + "/title-translation").json() == {
        "translation": "[ko] Test Article"
    }
    assert len(fake_translator.calls) == 1
    page = client.get(location).text
    assert "[ko] Test Article</p>" in page
    assert 'id="title-translated" lang="ko" hidden' in page


def test_title_translation_does_not_change_sentence_translations(fake_translator):
    location, api = _register()
    client.get(location)
    client.post(location + "/title-translation")
    res = client.post(api, json={"indices": [0]})
    assert res.json()["translations"] == {"0": "[ko] Test Article"}
    assert "-1" not in res.json()["translations"]


def test_title_translation_unknown_link_is_404(fake_translator):
    assert client.post("/links/nope/title-translation").status_code == 404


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


# --- 사용자별 링크 ---


def test_other_visitor_cannot_see_or_translate_my_link():
    location, api = _register()
    client.get(location)
    stranger = TestClient(app)  # 쿠키가 없는 다른 방문자
    page = stranger.get(location)
    assert "이 브라우저에서 열기" in page.text
    assert "quick brown fox" not in page.text
    assert stranger.post(api, json={"indices": [0]}).status_code == 404


def test_same_visitor_keeps_cookie_across_links():
    first = client.post("/links", data={"url": "https://example.com/a"}, follow_redirects=False)
    second = client.post("/links", data={"url": "https://example.com/b"}, follow_redirects=False)
    assert client.get(first.headers["location"]).status_code == 200
    assert client.get(second.headers["location"]).status_code == 200
    cookie = first.headers["set-cookie"]
    assert "lt_visitor=" in cookie and "httponly" in cookie.lower()


# --- 엔진 구성 ---


def test_build_translator_needs_a_key():
    assert build_translator(Settings()) is None


def test_build_translator_orders_azure_first():
    translator = build_translator(
        Settings(deepl_api_key="d:fx", google_translate_api_key="g", azure_translator_key="a")
    )
    assert [e.name for e in translator.engines] == ["azure", "deepl", "google"]


def test_build_translator_skips_engines_without_keys():
    translator = build_translator(Settings(deepl_api_key="d:fx"))
    assert [e.name for e in translator.engines] == ["deepl"]


# --- 예비 엔진으로 넘어가기 ---


class Engine:
    def __init__(self, name, error=None):
        self.name = name
        self.error = error
        self.calls = 0

    async def translate(self, texts, target_lang, source_lang=None):
        self.calls += 1
        if self.error:
            raise self.error
        return [f"{self.name}:{t}" for t in texts]


async def test_fallback_uses_next_engine_when_quota_is_used_up():
    now = [0.0]
    azure = Engine("azure", TranslationError("한도", cooldown=3600))
    deepl = Engine("deepl")
    fallback = FallbackTranslator([azure, deepl], clock=lambda: now[0])

    assert await fallback.translate(["hi"], "ko") == ["deepl:hi"]
    # 쉬는 동안에는 Azure를 다시 부르지 않는다.
    assert await fallback.translate(["yo"], "ko") == ["deepl:yo"]
    assert azure.calls == 1
    # 쉬는 시간이 지나면 다시 Azure부터 시도한다.
    azure.error = None
    now[0] = 3601
    assert await fallback.translate(["hi"], "ko") == ["azure:hi"]


async def test_fallback_raises_when_all_engines_fail():
    fallback = FallbackTranslator(
        [Engine("azure", TranslationError("a")), Engine("deepl", TranslationError("b"))]
    )
    with pytest.raises(TranslationError, match="쓸 수 있는 번역 엔진이 없어요"):
        await fallback.translate(["hi"], "ko")


async def test_single_engine_error_message_is_kept():
    fallback = FallbackTranslator([Engine("deepl", TranslationError("DeepL 오류"))])
    with pytest.raises(TranslationError, match="DeepL 오류"):
        await fallback.translate(["hi"], "ko")


async def test_users_do_not_see_quota_errors():
    fallback = FallbackTranslator([Engine("deepl", QuotaExceededError("DeepL 무료 번역 한도"))])
    with pytest.raises(TranslationError, match="쓸 수 있는 번역 엔진이 없어요"):
        await fallback.translate(["hi"], "ko")


# --- 각 엔진 요청 형식 (가짜 서버) ---


def _mock(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_azure_request_format():
    seen = []

    def handler(request):
        seen.append(request)
        body = json.loads(request.content)
        return httpx.Response(
            200, json=[{"translations": [{"text": f"번역:{b['Text']}", "to": "ko"}]} for b in body]
        )

    async with _mock(handler) as c:
        result = await AzureTranslator("key", "koreacentral", client=c).translate(
            ["你好。", "谢谢。"], "ko"
        )

    assert result == ["번역:你好。", "번역:谢谢。"]
    req = seen[0]
    assert req.url.params["to"] == "ko" and req.url.params["api-version"] == "3.0"
    assert "from" not in req.url.params  # 원문 언어 자동 감지
    assert req.headers["ocp-apim-subscription-key"] == "key"
    assert req.headers["ocp-apim-subscription-region"] == "koreacentral"


async def test_azure_quota_error():
    def handler(request):
        return httpx.Response(403, json={"error": {"code": 403001, "message": "quota"}})

    async with _mock(handler) as c:
        with pytest.raises(TranslationError, match="Azure 무료 번역 한도") as info:
            await AzureTranslator("key", client=c).translate(["hi"], "ko")
    assert info.value.cooldown == COOLDOWN_QUOTA


async def test_google_request_format():
    seen = []

    def handler(request):
        seen.append(request)
        body = json.loads(request.content)
        items = [{"translatedText": f"번역:{q}"} for q in body["q"]]
        return httpx.Response(200, json={"data": {"translations": items}})

    async with _mock(handler) as c:
        result = await GoogleTranslator("gkey", client=c).translate(["Hello."], "ko")

    assert result == ["번역:Hello."]
    assert seen[0].headers["x-goog-api-key"] == "gkey"
    assert "key" not in seen[0].url.params  # 키를 주소에 넣지 않는다
    assert json.loads(seen[0].content) == {"q": ["Hello."], "target": "ko", "format": "text"}


async def test_google_quota_error():
    def handler(request):
        error = {"error": {"code": 403, "errors": [{"reason": "dailyLimitExceeded"}]}}
        return httpx.Response(403, json=error)

    async with _mock(handler) as c:
        with pytest.raises(TranslationError, match="Google 번역 한도"):
            await GoogleTranslator("gkey", client=c).translate(["hi"], "ko")


async def test_deepl_request_format():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((str(request.url), request.headers["authorization"], body))
        items = [{"detected_source_language": "ZH", "text": f"번역:{t}"} for t in body["text"]]
        return httpx.Response(200, json={"translations": items})

    async with _mock(handler) as c:
        result = await DeepLTranslator("abc:fx", client=c).translate(["你好。", "谢谢。"], "ko")

    assert result == ["번역:你好。", "번역:谢谢。"]
    url, auth, body = seen[0]
    assert url == FREE_URL
    assert auth == "DeepL-Auth-Key abc:fx"
    assert body == {"text": ["你好。", "谢谢。"], "target_lang": "KO"}


def test_deepl_pro_key_uses_pro_url():
    assert DeepLTranslator("abc")._url == PRO_URL


@pytest.mark.parametrize(
    ("status", "message"),
    [(403, "키가 올바르지"), (456, "무료 번역 한도"), (429, "너무 많아요"), (500, "deepl 500")],
)
async def test_deepl_errors_are_friendly(status, message):
    async with _mock(lambda r: httpx.Response(status)) as c:
        with pytest.raises(TranslationError, match=message):
            await DeepLTranslator("abc:fx", client=c).translate(["hi"], "ko")


def test_batches_respect_limits():
    assert [len(b) for b in make_batches([f"s{i}" for i in range(120)], 50, 10_000)] == [50, 50, 20]
    assert len(make_batches(["x" * 6_000, "y" * 6_000], 50, 10_000)) == 2
