"""원문 읽어주기(TTS): Azure Speech 뉴럴 음성.

문서: https://learn.microsoft.com/azure/ai-services/speech-service/rest-text-to-speech
무료 등급(F0)은 월 50만 자, 1분에 20번까지. 한자는 한 글자를 두 글자로 센다.
느리게 듣기는 브라우저가 재생 속도만 바꾸므로 글자 수를 더 쓰지 않는다.
"""

from __future__ import annotations

import logging
import re
from typing import Protocol
from xml.sax.saxutils import escape

import httpx

from app.translation.azure import is_quota_exceeded
from app.usage import Meter

logger = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(30.0, connect=5.0)
AUDIO_FORMAT = "audio-24khz-48kbitrate-mono-mp3"
MEDIA_TYPE = "audio/mpeg"
MAX_SPEECH_CHARS = 3000

# 언어별 목소리. 원문 언어를 알면 그 언어의 목소리를 쓴다.
VOICES = {
    "en": "en-US-JennyNeural",
    "en-gb": "en-GB-SoniaNeural",
    "ja": "ja-JP-NanamiNeural",
    "zh": "zh-CN-XiaoxiaoNeural",
    "zh-tw": "zh-TW-HsiaoChenNeural",
    "zh-hant": "zh-TW-HsiaoChenNeural",
    "zh-hk": "zh-HK-HiuMaanNeural",
    "ko": "ko-KR-SunHiNeural",
    "fr": "fr-FR-DeniseNeural",
    "de": "de-DE-KatjaNeural",
    "es": "es-ES-ElviraNeural",
    "it": "it-IT-ElsaNeural",
    "pt": "pt-BR-FranciscaNeural",
    "ru": "ru-RU-SvetlanaNeural",
    "vi": "vi-VN-HoaiMyNeural",
    "th": "th-TH-PremwadeeNeural",
    "id": "id-ID-GadisNeural",
}
# 원문 언어를 모르거나(붙여넣은 영어 글 등) 위에 없으면, 언어를 스스로 알아내는 목소리를 쓴다.
MULTILINGUAL_VOICE = "en-US-AvaMultilingualNeural"

# XML에 넣을 수 없는 글자 (제어 문자, 짝 없는 서로게이트 등)
_INVALID_XML = re.compile(r"[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


class SpeechError(Exception):
    """사용자에게 그대로 보여줄 수 있는 메시지를 담는다."""


class Speaker(Protocol):
    async def synthesize(self, text: str, lang: str | None) -> bytes:
        """text를 읽은 MP3를 돌려준다. lang이 None이면 언어를 자동으로 알아낸다."""
        ...


def is_speakable(text: str) -> bool:
    """읽을 글자가 있는지. "***" 같은 구분선은 읽지 않는다."""
    return any(ch.isalnum() for ch in text)


def billed_chars(text: str) -> int:
    """요금 기준 글자 수: 한자는 두 글자로 센다."""
    return len(text) + len(_HAN.findall(text))


def voice_for(lang: str | None) -> str:
    lang = (lang or "").lower().replace("_", "-")
    return VOICES.get(lang) or VOICES.get(lang.split("-")[0]) or MULTILINGUAL_VOICE


def build_ssml(text: str, voice: str) -> str:
    # 가져온 글은 데이터다. 태그처럼 생긴 글자가 SSML로 동작하지 않게 이스케이프한다.
    body = escape(_INVALID_XML.sub(" ", text))
    locale = "-".join(voice.split("-")[:2])
    return (
        '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
        f'xml:lang="{locale}"><voice name="{voice}">{body}</voice></speak>'
    )


class AzureSpeaker:
    def __init__(
        self,
        api_key: str,
        region: str,
        client: httpx.AsyncClient | None = None,
        meter: Meter | None = None,
    ) -> None:
        self._api_key = api_key
        self._url = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
        self._client = client
        self._meter = meter

    async def synthesize(self, text: str, lang: str | None) -> bytes:
        headers = {
            "Ocp-Apim-Subscription-Key": self._api_key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": AUDIO_FORMAT,
            "User-Agent": "line-translator",
        }
        content = build_ssml(text, voice_for(lang)).encode()
        client = self._client or httpx.AsyncClient(timeout=TIMEOUT)
        try:
            res = await client.post(self._url, headers=headers, content=content)
        except httpx.HTTPError as exc:
            raise SpeechError("음성 서버에 연결하지 못했어요.") from exc
        finally:
            if self._client is None:
                await client.aclose()
        if res.status_code != 200:
            logger.warning("음성 만들기 실패: azure %s %s", res.status_code, res.text[:200])
            if self._meter and is_quota_exceeded(res):
                await self._meter.exhausted("speech")
            raise SpeechError(_message_for(res.status_code))
        if self._meter:
            await self._meter.used("speech", billed_chars(text))
        if not res.content:  # 목소리가 읽을 수 없는 언어면 빈 소리가 온다
            raise SpeechError("이 글은 읽어줄 수 없어요.")
        return res.content


def _message_for(status: int) -> str:
    if status == 429:
        return "지금은 들을 수 없어요. 잠시 뒤에 다시 시도해 주세요."
    if status in (401, 403):
        return "음성 API 키를 확인해 주세요."
    return f"소리를 만들지 못했어요. (azure {status})"
