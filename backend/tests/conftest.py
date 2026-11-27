"""Each test gets its own uploads directory and a freshly imported app, because
the backend reads its settings (and indexes the notes) at import time."""

import importlib
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

APP_MODULES = (
    "main",
    "db",
    "config",
    "notefields",
    "auth",
    "tagger",
    "frontmatter",
    "titles",
)
PASSWORD = "test-delete-password"


@pytest.fixture
def uploads(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "uploads"
    path.mkdir()
    monkeypatch.setenv("UPLOADS_DIR", str(path))
    # Emptied rather than unset: load_dotenv() fills in anything missing from
    # backend/.env, which would turn on the lock or call the real gateway.
    monkeypatch.setenv("SITE_PASSWORD", "")
    monkeypatch.setenv("GATEWAY_API_KEY", "")
    monkeypatch.setenv("DELETE_PASSWORD", PASSWORD)
    return path


@pytest.fixture
def start(uploads):
    """Boot the app against `uploads`, as a server start would."""

    def boot() -> TestClient:
        for name in APP_MODULES:
            sys.modules.pop(name, None)
        main = importlib.import_module("main")
        assert main.UPLOADS_DIR == uploads  # never touch real notes
        return TestClient(main.app)

    return boot


@pytest.fixture
def client(start) -> TestClient:
    return start()


@pytest.fixture
def upload(client):
    def send(name: str, content: str | bytes) -> dict:
        data = content.encode("utf-8") if isinstance(content, str) else content
        response = client.post("/notes", files={"file": (name, data)})
        assert response.status_code == 200, response.text
        return response.json()

    return send


def tick() -> None:
    """Move the clock past its resolution (about 16ms on Windows)."""
    time.sleep(0.05)
