import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=tmp_path / "data" / "test.db", llm_mode="off")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c
