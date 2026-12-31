import hashlib
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.dictionary import AzureDictionary
from app.main import app
from app.speech import AzureSpeaker, SpeechError
from app.translation import TranslationError
from app.translation.azure import AzureTranslator
from app.translation.deepl import DeepLTranslator
from app.translation.google import GoogleTranslator
from app.usage import UsageStore
from tests.test_admin import set_admins  # noqa: F401
from tests.test_sentences import member

client = TestClient(app)

OUT_OF_QUOTA = {
    "error": {
        "code": "403",
        "message": "Out of call volume quota for TextTranslation F0 pricing tier. "
        "Please retry after 3 days.",
    }
}


class Clock:
    def __init__(self):
        self.now = datetime(2027, 1, 10, tzinfo=UTC)

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def usage(fresh_db, clock):
    return UsageStore(lambda: fresh_db, clock)


class FakeMeter:
    def __init__(self):
        self.events = []

    async def used(self, engine, chars):
        self.events.append((engine, chars))

    async def exhausted(self, engine):
        self.events.append((engine, "exhausted"))


def _mock(*responses):
    queue = list(responses)
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: queue.pop(0)))


def _azure_ok(*texts):
    return httpx.Response(200, json=[{"translations": [{"text": t}]} for t in texts])


def levels(usage, engines):
    return {item["engine"]: item["level"] for item in usage.snapshot(engines)}


def test_levels_by_monthly_chars(usage):
    assert levels(usage, ["azure"]) == {"azure": "ok"}
    usage.record("azure", 1_000_000)
    usage.record("azure", 599_999)
    assert levels(usage, ["azure"]) == {"azure": "ok"}
    usage.record("azure", 1)
    assert levels(usage, ["azure", "deepl"]) == {"azure": "warning", "deepl": "ok"}
    usage.record("azure", 400_000)
    assert levels(usage, ["azure"]) == {"azure": "exhausted"}


def test_new_month_starts_from_zero(usage, clock):
    usage.record("deepl", 500_000)
    clock.now = datetime(2027, 2, 1, tzinfo=UTC)
    assert usage.month() == "2027-02"
    assert levels(usage, ["deepl"]) == {"deepl": "ok"}


def test_exhausted_answer_wins_and_clears_after_recovery(usage, clock):
    usage.record("deepl", 10)
    usage.record("deepl", 0, exhausted=True)
    usage.record("deepl", 10)  # 동시에 보낸 요청이 뒤늦게 성공해도 그대로
    assert levels(usage, ["deepl"]) == {"deepl": "exhausted"}
    clock.now += timedelta(hours=1)
    usage.record("deepl", 10)
    assert levels(usage, ["deepl"]) == {"deepl": "ok"}


async def test_translation_still_works_when_recording_fails():
    def broken():
        raise RuntimeError("DB 없음")

    async with _mock(_azure_ok("안녕")) as c:
        engine = AzureTranslator("key", client=c, meter=UsageStore(broken))
        assert await engine.translate(["hi"], "ko") == ["안녕"]


async def test_translators_report_chars():
    meter = FakeMeter()
    async with _mock(
        _azure_ok("가", "나"),
        httpx.Response(200, json={"translations": [{"text": "가"}]}),
        httpx.Response(200, json={"data": {"translations": [{"translatedText": "가"}]}}),
    ) as c:
        await AzureTranslator("key", client=c, meter=meter).translate(["abc", "de"], "ko")
        await DeepLTranslator("key", client=c, meter=meter).translate(["abc"], "ko")
        await GoogleTranslator("key", client=c, meter=meter).translate(["ab"], "ko")
    assert meter.events == [("azure", 5), ("deepl", 3), ("google", 2)]


@pytest.mark.parametrize(
    ("make", "response", "exhausted"),
    [
        (AzureTranslator, httpx.Response(403, json=OUT_OF_QUOTA), True),
        (AzureTranslator, httpx.Response(429, json=OUT_OF_QUOTA), True),
        (AzureTranslator, httpx.Response(403, json={"error": {"code": 403001}}), True),
        (AzureTranslator, httpx.Response(429, json={"error": {"code": 429001}}), False),
        (AzureTranslator, httpx.Response(401, json={"error": {"code": 401000}}), False),
        (DeepLTranslator, httpx.Response(456), True),
        (DeepLTranslator, httpx.Response(429), False),
        (
            GoogleTranslator,
            httpx.Response(403, json={"error": {"errors": [{"reason": "dailyLimitExceeded"}]}}),
            True,
        ),
        (
            GoogleTranslator,
            httpx.Response(403, json={"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}),
            False,
        ),
    ],
)
async def test_only_quota_errors_are_reported(make, response, exhausted):
    meter = FakeMeter()
    async with _mock(response) as c:
        engine = make("key", client=c, meter=meter)
        with pytest.raises(TranslationError):
            await engine.translate(["hi"], "ko")
    assert meter.events == ([(engine.name, "exhausted")] if exhausted else [])


async def test_dictionary_counts_as_azure():
    meter = FakeMeter()
    async with _mock(
        httpx.Response(200, json=[{"translations": []}]), httpx.Response(403, json=OUT_OF_QUOTA)
    ) as c:
        dictionary = AzureDictionary("key", client=c, meter=meter)
        await dictionary.lookup("fly", "en", "ko")
        with pytest.raises(TranslationError):
            await dictionary.lookup("fly", "en", "ko")
    assert meter.events == [("azure", 3), ("azure", "exhausted")]


async def test_speech_counts_han_twice():
    meter = FakeMeter()
    async with _mock(
        httpx.Response(200, content=b"mp3"),
        httpx.Response(429, text="Too many requests"),
        httpx.Response(429, json=OUT_OF_QUOTA),
    ) as c:
        speaker = AzureSpeaker("key", "koreacentral", client=c, meter=meter)
        await speaker.synthesize("猫がいる", "ja")
        for _ in range(2):
            with pytest.raises(SpeechError):
                await speaker.synthesize("猫", "ja")
    assert meter.events == [("speech", 5), ("speech", "exhausted")]


@pytest.fixture
def quota_page(fresh_db):
    # monkeypatch는 되돌릴 때 app.state의 값을 지워서 직접 되돌린다.
    names = ("metered_engines", "quota_token_sha256")
    original = {name: getattr(app.state, name) for name in names}
    app.state.metered_engines = ["azure", "deepl"]
    app.state.quota_token_sha256 = hashlib.sha256(b"secret").hexdigest()
    UsageStore(lambda: fresh_db).record("azure", 1_700_000)
    yield
    for name, value in original.items():
        setattr(app.state, name, value)


def test_quota_status_needs_token(quota_page):
    good = {"Authorization": "Bearer secret"}
    res = client.get("/status/quota", headers=good)
    assert res.status_code == 200
    azure, deepl = res.json()["engines"]
    assert (azure["level"], azure["percent"]) == ("warning", 85)
    assert (deepl["level"], deepl["percent"]) == ("ok", 0)

    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer "}):
        assert client.get("/status/quota", headers=headers).status_code == 404
    app.state.quota_token_sha256 = None
    assert client.get("/status/quota", headers=good).status_code == 404


def test_only_admin_sees_quota_on_site(quota_page, set_admins):  # noqa: F811
    set_admins()
    admin, other = member("admin@example.com"), member("other@example.com")
    set_admins("admin@example.com")
    assert admin.get("/status/quota").status_code == 200
    assert other.get("/status/quota").status_code == 404
    assert "85% 사용" in admin.get("/me").text
    assert "한도" not in other.get("/me").text
