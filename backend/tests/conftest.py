from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from bantay.api.main import create_app
from bantay.config import Settings
from bantay.database import build_session_factory
from bantay.models import Base
from bantay.synthetic.seed import seed_synthetic_session


@pytest.fixture
def engine():
    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def session_factory(engine) -> sessionmaker[Session]:
    factory = build_session_factory(engine)
    with factory.begin() as session:
        seed_synthetic_session(session)
    return factory


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as session:
        yield session


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    app = create_app(
        settings=Settings(environment="synthetic", database_url="sqlite+pysqlite:///:memory:"),
        session_factory=session_factory,
    )
    with TestClient(app) as test_client:
        yield test_client
