import os
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

# Run the suite without any operator credentials, including if a local .env exists.
for key in (
    "GROQ_API_KEY",
    "TAVILY_API_KEY",
    "LINKEDIN_CLIENT_SECRET",
    "LINKEDIN_CLIENT_ID",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "TOKEN_KEY",
):
    os.environ[key] = ""
os.environ["PUBLIC_URL"] = "http://localhost:8000"
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"

import app_ui
import linkedin_api as li
import recruiting
import storage as s


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "DATA", tmp_path / "data")
    monkeypatch.setattr(recruiting, "CONFIG", tmp_path / "apply.json")
    app_ui.attempts.clear()
    real = httpx.Client

    def blocked(req):
        raise AssertionError("Unexpected LinkedIn request")

    replacement = SimpleNamespace(
        Client=lambda **kw: real(transport=httpx.MockTransport(blocked), **kw), HTTPError=httpx.HTTPError
    )
    monkeypatch.setattr(li, "httpx", replacement)
    with TestClient(app_ui.app, headers={"X-Postroom": "1"}) as api:
        yield api


@pytest.fixture
def profile(client):
    assert client.post(
        "/api/login", json={"name": "first", "password": "test-pass-123", "register": True}
    ).is_success
    state = client.get("/api/state").json()
    return state["uid"], state["chats"][0]["id"]


@pytest.fixture
def mock_linkedin(monkeypatch, client):
    def install(handler):
        monkeypatch.setattr(
            li.httpx, "Client", lambda **kw: httpx.Client(transport=httpx.MockTransport(handler), **kw)
        )

    return install


@pytest.fixture
def linked(profile):
    uid, cid = profile
    binding = s.key()
    s.run(
        """INSERT INTO connections(uid,binding,member,name,token,expires,scopes)
          VALUES(?,?,?,?,?,?,?)""",
        uid,
        binding,
        "test-sub",
        "Test member",
        s.cipher().encrypt(b"test-token"),
        s.now() + 3600,
        "w_member_social r_member_postAnalytics r_member_social_feed",
    )
    return uid, cid, binding
