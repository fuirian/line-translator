"""번역·음성 엔진별 이번 달 사용량.

무료 한도가 바닥나기 전에 알 수 있게 엔진이 처리한 글자 수를 달마다 세고,
엔진이 "한도를 다 썼다"고 답하면 그 시각을 남긴다.
우리가 센 글자 수라서 엔진 쪽 집계와 조금 다를 수 있다 (한도 초과 응답이 더 정확하다).
달은 UTC 기준. DeepL은 가입한 날 기준으로 초기화되어 80% 알림이 어긋날 수 있다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.db import Database
from app.models import ApiUsage

logger = logging.getLogger(__name__)

# 엔진별 월 무료 한도 (글자 수)
MONTHLY_LIMITS = {"azure": 2_000_000, "deepl": 500_000, "google": 500_000, "speech": 500_000}
WARNING_RATIO = 0.8
# 한도 초과 뒤 이만큼 지나서 성공하면 한도가 다시 찬 것으로 본다.
# (동시에 보낸 요청이 바로 뒤에 성공한 것은 무시한다.)
RECOVERY_GAP = timedelta(minutes=10)

OK, WARNING, EXHAUSTED = "ok", "warning", "exhausted"


class Meter(Protocol):
    async def used(self, engine: str, chars: int) -> None:
        """엔진이 chars 글자를 처리했다."""
        ...

    async def exhausted(self, engine: str) -> None:
        """엔진이 한도를 다 썼다고 답했다."""
        ...


class UsageStore:
    """사용량 기록. 기록에 실패해도 번역은 그대로 되게 오류를 삼키고 로그만 남긴다."""

    def __init__(
        self, get_db: Callable[[], Database], clock: Callable[[], datetime] | None = None
    ) -> None:
        self._get_db = get_db
        self._clock = clock or (lambda: datetime.now(UTC))

    async def used(self, engine: str, chars: int) -> None:
        await self._record(engine, chars)

    async def exhausted(self, engine: str) -> None:
        await self._record(engine, 0, exhausted=True)

    async def _record(self, engine: str, chars: int, exhausted: bool = False) -> None:
        try:
            await run_in_threadpool(self.record, engine, chars, exhausted)
        except Exception:
            logger.exception("사용량을 기록하지 못했어요: %s", engine)

    def record(self, engine: str, chars: int, exhausted: bool = False) -> None:
        now = self._clock()
        month = _month(now)
        with self._get_db().session() as db:
            if self._update(db, engine, month, chars, now, exhausted):
                db.commit()
                return
            db.add(
                ApiUsage(
                    engine=engine,
                    month=month,
                    chars=chars,
                    exhausted_at=now if exhausted else None,
                )
            )
            try:
                db.commit()
            except IntegrityError:  # 동시에 다른 요청이 먼저 만들었다
                db.rollback()
                self._update(db, engine, month, chars, now, exhausted)
                db.commit()

    @staticmethod
    def _update(db, engine: str, month: str, chars: int, now: datetime, exhausted: bool) -> bool:
        row = (ApiUsage.engine == engine, ApiUsage.month == month)
        values: dict = {"chars": ApiUsage.chars + chars}
        if exhausted:
            values["exhausted_at"] = now
        found = db.execute(update(ApiUsage).where(*row).values(values)).rowcount > 0
        if found and not exhausted:
            db.execute(
                update(ApiUsage)
                .where(*row, ApiUsage.exhausted_at < now - RECOVERY_GAP)
                .values(exhausted_at=None)
            )
        return found

    def snapshot(self, engines: Iterable[str]) -> list[dict]:
        """이번 달 엔진별 상태(ok, warning: 80% 이상, exhausted: 다 씀)와 사용량."""
        with self._get_db().session() as db:
            rows = db.scalars(select(ApiUsage).where(ApiUsage.month == self.month()))
            found = {row.engine: row for row in rows}
        result = []
        for engine in engines:
            row, limit = found.get(engine), MONTHLY_LIMITS[engine]
            chars = row.chars if row else 0
            result.append(
                {
                    "engine": engine,
                    "level": _level(engine, row),
                    "chars": chars,
                    "limit": limit,
                    "percent": chars * 100 // limit,
                }
            )
        return result

    def month(self) -> str:
        return _month(self._clock())


def _month(now: datetime) -> str:
    return now.strftime("%Y-%m")


def _level(engine: str, row: ApiUsage | None) -> str:
    if row is None:
        return OK
    limit = MONTHLY_LIMITS[engine]
    if row.exhausted_at is not None or row.chars >= limit:
        return EXHAUSTED
    return WARNING if row.chars >= limit * WARNING_RATIO else OK
