import os

os.environ["CP_LLM_PROVIDER"] = "mock"
os.environ["CP_DATABASE_URL"] = "sqlite:///:memory:"
os.environ["CP_ADMIN_KEY"] = "test-admin"
os.environ["CP_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["CP_JOBS_INLINE"] = "true"
os.environ["CP_MCP_SERVERS"] = "[]"
os.environ["CP_OUTBOUND_PROXY"] = ""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base, get_db
from app.main import create_app


@pytest.fixture()
def client():
    from app.db import models  # noqa: F401

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def auth(client):
    r = client.post("/api/v1/sessions", json={"consent": True})
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['token']}"}
