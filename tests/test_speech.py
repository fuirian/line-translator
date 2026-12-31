import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import User
from app.speech import MULTILINGUAL_VOICE, AzureSpeaker, SpeechError, build_ssml, voice_for
from tests.test_sentences import FOX, member, open_link


class FakeSpeaker:
    def __init__(self):
        self.calls = []

    async def synthesize(self, text, lang):
        self.calls.append((text, lang))
        return b"mp3"


@pytest.fixture
def speaker(no_speaker):
    app.state.speaker = FakeSpeaker()
    return app.state.speaker


def set_paid(db, email="me@example.com"):
    with db.session() as s:
        s.query(User).filter_by(email=email).one().is_paid = True
        s.commit()


def paid_member(db, email="me@example.com"):
    c = member(email)
    set_paid(db, email)
    return c


def save_word(c, link_id, word="fox"):
    body = {"word": word, "link_id": link_id, "sentence_index": 1}
    return c.post("/vocab", json=body).json()["id"]


def test_only_paid_members_can_listen(speaker, fresh_db):
    guest = TestClient(app)
    link_id = open_link(guest)
    assert guest.get(f"/links/{link_id}/sentences/1/speech").status_code == 401
    assert guest.get(f"/links/{link_id}/speech?word=fox").status_code == 401
    page = guest.get(f"/links/{link_id}").text
    assert "듣기는 유료 회원 기능이에요" in page and "listen locked" in page
    assert "이미 유료 회원이라면" in page and "data-speech-slow" not in page

    c = member()
    link_id = open_link(c)
    word_id = save_word(c, link_id)
    urls = [
        f"/links/{link_id}/sentences/1/speech",
        f"/links/{link_id}/speech?word=fox",
        f"/vocab/{word_id}/speech",
    ]
    assert [c.get(u).status_code for u in urls] == [403] * 3
    for path in (f"/links/{link_id}", "/vocab"):
        page = c.get(path).text
        assert "듣기는 유료 회원 기능이에요" in page and "listen locked" in page
        assert "이미 유료 회원이라면" not in page and "data-speech-slow" not in page
    assert speaker.calls == []

    set_paid(fresh_db)
    assert [c.get(u).status_code for u in urls] == [200] * 3
    assert speaker.calls == [(FOX, "en"), ("fox", "en"), ("fox", "en")]
    reader = c.get(f"/links/{link_id}").text
    assert f"/links/{link_id}/sentences/1/speech" in reader
    assert "data-word-speech-url" in reader and "speech.js" in reader
    assert "locked" not in reader and "data-speech-slow" in reader
    assert f"/vocab/{word_id}/speech" in c.get("/vocab").text


def test_audio_is_kept_by_the_browser_only(speaker, fresh_db):
    c = paid_member(fresh_db)
    res = c.get(f"/links/{open_link(c)}/sentences/1/speech")
    assert res.content == b"mp3" and res.headers["content-type"] == "audio/mpeg"
    assert res.headers["cache-control"].startswith("private, max-age=")


def test_no_key_hides_buttons(fresh_db):
    c = paid_member(fresh_db)
    link_id = open_link(c)
    assert "speech" not in c.get(f"/links/{link_id}").text
    assert c.get(f"/links/{link_id}/sentences/1/speech").status_code == 503


def test_cannot_listen_to_others(speaker, fresh_db):
    owner = paid_member(fresh_db)
    link_id = open_link(owner)
    word_id = save_word(owner, link_id)
    other = paid_member(fresh_db, "other@example.com")
    assert other.get(f"/links/{link_id}/sentences/1/speech").status_code == 404
    assert other.get(f"/links/{link_id}/speech?word=fox").status_code == 404
    assert other.get(f"/vocab/{word_id}/speech").status_code == 404
    assert speaker.calls == []


def test_bad_requests_do_not_call_the_api(speaker, fresh_db):
    c = paid_member(fresh_db)
    res = c.post("/texts", data={"text": "Hello there.\n" + "a" * 3001})
    link_id = str(res.url).rsplit("/", 1)[-1]
    assert "너무 길어요" in c.get(f"/links/{link_id}/sentences/1/speech").json()["detail"]
    assert c.get(f"/links/{link_id}/sentences/99/speech").status_code == 400
    assert c.get(f"/links/{link_id}/speech?word=").status_code == 400
    assert c.get(f"/links/{link_id}/speech?word=***").status_code == 400
    assert speaker.calls == []


def test_failure_is_shown_and_not_cached(fresh_db, no_speaker):
    class Broken:
        async def synthesize(self, text, lang):
            raise SpeechError("지금은 들을 수 없어요.")

    app.state.speaker = Broken()
    c = paid_member(fresh_db)
    res = c.get(f"/links/{open_link(c)}/sentences/1/speech")
    assert res.status_code == 502 and res.json()["detail"] == "지금은 들을 수 없어요."
    assert "cache-control" not in res.headers


def test_voice_follows_source_language():
    assert voice_for("en") == voice_for("en-US") == "en-US-JennyNeural"
    assert voice_for("en-GB") == "en-GB-SoniaNeural"
    assert voice_for("ja") == "ja-JP-NanamiNeural"
    assert voice_for("zh_TW") == "zh-TW-HsiaoChenNeural"
    assert voice_for(None) == voice_for("sv") == MULTILINGUAL_VOICE


def test_page_text_cannot_inject_ssml():
    ssml = build_ssml("a < b & </voice><audio src='x'/>\x00", "en-US-JennyNeural")
    assert "<audio" not in ssml and ssml.count("</voice>") == 1
    assert "a &lt; b &amp;" in ssml and "\x00" not in ssml


async def test_azure_request_and_errors():
    seen = []
    replies = [
        httpx.Response(200, content=b"mp3"),
        httpx.Response(429),
        httpx.Response(401),
        httpx.Response(200, content=b""),
    ]

    def handler(request):
        seen.append(request)
        return replies[len(seen) - 1]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        speaker = AzureSpeaker("key", "koreacentral", client)
        assert await speaker.synthesize("こんにちは", "ja") == b"mp3"
        for expected in ("잠시 뒤에", "키를 확인", "읽어줄 수 없어요"):
            with pytest.raises(SpeechError, match=expected):
                await speaker.synthesize("hi", "en")
    first = seen[0]
    assert first.url.host == "koreacentral.tts.speech.microsoft.com"
    assert first.headers["ocp-apim-subscription-key"] == "key"
    assert first.headers["x-microsoft-outputformat"].endswith("mp3")
    assert "こんにちは" in first.content.decode() and "ja-JP-NanamiNeural" in first.content.decode()
