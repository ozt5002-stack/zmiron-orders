import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=tmp_path / "data" / "test.db", llm_mode="off", password="test-password", export_path=tmp_path / "exports",
                    upload_path=tmp_path / "uploads")


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as c:
        yield c
