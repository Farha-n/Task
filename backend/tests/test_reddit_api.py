import pytest
from fastapi.testclient import TestClient
import httpx
import importlib.util
import sys
from pathlib import Path

# Dynamically load backend/server.py as module
server_path = Path(__file__).parent.parent / "server.py"
spec = importlib.util.spec_from_file_location("backend_server", str(server_path))
mod = importlib.util.module_from_spec(spec)
sys.modules["backend_server"] = mod
spec.loader.exec_module(mod)
client = TestClient(mod.app)

class DummyResponse:
    def __init__(self, data):
        self.status_code = 200
        self._data = data
    def json(self):
        return {"data": self._data}

async def fake_get(self, url, params=None, timeout=None):
    # Return two dummy reddit-like items
    sample = [
        {"id": "t1_1", "title": "New bridge opens near Lahore", "selftext": "bridge over river", "created_utc": 1700000000, "subreddit": "pakistan"},
        {"id": "t1_2", "title": "Road construction update", "selftext": "motorway work", "created_utc": 1700001000, "subreddit": "lahore"},
    ]
    return DummyResponse(sample)

@pytest.fixture(autouse=True)
def patch_httpx(monkeypatch):
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    yield

def test_reddit_by_coords():
    resp = client.get("/api/reddit?lat=31.6&lng=74.57&limit=5")
    assert resp.status_code == 200
    data = resp.json()
    assert "posts" in data
    assert isinstance(data["posts"], list)
    assert len(data["posts"]) <= 5
    # Ensure returned posts contain expected keys
    if data["posts"]:
        p = data["posts"][0]
        assert "title" in p and "subreddit" in p
