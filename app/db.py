"""데이터베이스 연결.

기본은 로컬 PostgreSQL(docker compose)이고, DATABASE_URL로 바꾼다.
테스트는 SQLite 메모리 DB를 쓴다.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

PROJECT_DIR = Path(__file__).resolve().parent.parent


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str) -> None:
        kwargs: dict = {}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
            if ":memory:" in url or url in ("sqlite://", "sqlite:///"):
                kwargs["poolclass"] = StaticPool  # 테스트용 메모리 DB를 한 연결로 공유
            else:
                _ensure_sqlite_dir(url)
        self.url = url
        self.in_memory = "poolclass" in kwargs
        self.engine = create_engine(url, pool_pre_ping=True, **kwargs)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    def create_tables(self) -> None:
        # 모델을 불러와야 테이블이 등록된다.
        from app import models  # noqa: F401

        Base.metadata.create_all(self.engine)

    def migrate(self) -> None:
        """마이그레이션을 최신으로 적용한다. 메모리 DB(테스트)는 테이블만 만든다."""
        if self.in_memory:
            self.create_tables()
            return
        config = Config(str(PROJECT_DIR / "alembic.ini"))
        config.attributes["configure_logger"] = False
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

    def session(self) -> Session:
        return self._sessions()


def _ensure_sqlite_dir(url: str) -> None:
    path = url.split("///", 1)[-1]
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
