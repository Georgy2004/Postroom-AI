import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

import chat
import linkedin_api as li
import linkedin_mcp as plugin
import storage as s

URN = "urn:li:share:7654321"


def test_oauth_session_bound_one_use_encrypted(client, profile, monkeypatch, mock_linkedin):
    uid, _ = profile
    monkeypatch.setenv("LINKEDIN_CLIENT_ID", "demo-id")
    monkeypatch.setenv("LINKEDIN_CLIENT_SECRET", "demo-secret")
    calls = []

    def handler(r):
        calls.append(r.url.path)
        if r.url.path.endswith("/accessToken"):
            assert parse_qs(r.content.decode())["code"] == ["one-time-code"]
            return httpx.Response(
                200,
                json={
                    "access_token": "sample-private-token",
                    "expires_in": 600,
                    "scope": "profile,openid,w_member_social",
                },
            )
        assert r.headers["Authorization"] == "Bearer sample-private-token"
        return httpx.Response(200, json={"sub": "123456", "name": "Member"})

    mock_linkedin(handler)
    begin = client.post("/api/linkedin/connect", json={}).json()
    q = parse_qs(urlsplit(begin["url"]).query)
    assert q["redirect_uri"] == [li.CALLBACK]

    def callback(state):
        r = client.get(
            "/oauth/linkedin/callback",
            params={"code": "one-time-code", "state": state},
            follow_redirects=False,
        )
        return r.headers["location"]

    assert "failed" in callback("wrong")
    assert "connected" in callback(q["state"][0])
    assert "failed" in callback(q["state"][0])
    assert len(calls) == 2
    assert (
        b"sample-private-token" not in s.one("SELECT token FROM connections WHERE uid=?", uid)["token"]
    )
    state = client.get("/api/state")
    assert "sample-private-token" not in state.text and "demo-secret" not in state.text
    assert state.json()["account"]["write"] and not state.json()["account"]["stats"]
    assert client.post("/api/linkedin/disconnect", json={}).is_success
    assert not li.account(uid)


def test_private_mcp_tools(profile):
    uid, _ = profile

    async def names():
        async with create_connected_server_and_client_session(plugin.server_for(uid)) as sess:
            return {t.name for t in (await sess.list_tools()).tools}

    assert asyncio.run(names()) == {
        "applicant_counts",
        "refresh_posts",
        "get_post_metrics",
        "account_status",
        "track_post",
    }


def make_approval(linked, image=None):
    uid, cid, binding = linked
    s.save_turn(uid, cid, "test", "review", proposal={"body": "See (today) #Python", "image": image})
    return {
        "binding": binding,
        "draft_id": s.chat(uid, cid)["active"],
        "confirm_public": True,
        "with_image": bool(image),
    }


@pytest.mark.parametrize("image", [None, b"\x89PNG\r\n\x1a\nsample"])
def test_publish_only_reviewed_once(client, linked, mock_linkedin, image):
    uid, cid, binding = linked
    calls = []

    def handler(r):
        calls.append(r.url.path)
        assert r.headers["authorization"] == "Bearer test-token"
        if r.url.path == "/rest/images":
            return httpx.Response(
                200,
                json={
                    "value": {
                        "uploadUrl": "https://www.linkedin.com/dms-uploads/demo",
                        "image": "urn:li:image:1",
                    }
                },
            )
        if r.method == "PUT":
            assert r.content == image
            return httpx.Response(201)
        data = json.loads(r.content)
        assert data["author"] == "urn:li:person:test-sub" and data["visibility"] == "PUBLIC"
        assert data["commentary"] == r"See \(today\) {hashtag|\#|Python}"
        assert ("content" in data) == bool(image)
        return httpx.Response(201, headers={"x-restli-id": URN})

    mock_linkedin(handler)
    approval = make_approval(linked, image)
    path = f"/api/chats/{cid}/publish"
    assert client.post(path, json={**approval, "binding": "wrong"}).is_error
    assert client.post(path, json={**approval, "confirm_public": False}).is_error
    chat.handle(uid, cid, "publish this", {})
    assert not calls
    r = client.post(path, json={**approval, "body": "not reviewed"})
    assert r.is_success, r.text
    assert client.post(path, json=approval).is_error
    assert calls.count("/rest/posts") == 1
    assert plugin.tracked(uid)[0]["urn"] == URN
    assert s.draft(uid, approval["draft_id"])["status"] == "published"


def test_uncertain_write_cannot_be_repeated(client, linked, mock_linkedin):
    uid, cid, binding = linked
    calls = []

    def handler(req):
        calls.append(req)
        raise httpx.ReadTimeout("private details")

    mock_linkedin(handler)
    approval = make_approval(linked)
    path = f"/api/chats/{cid}/publish"
    result = client.post(path, json=approval)
    assert "unknown" in result.text and "private details" not in result.text
    assert client.post(path, json=approval).is_error
    assert len(calls) == 1 and s.draft(uid, approval["draft_id"])["status"] == "unknown"


def test_untrusted_image_url_not_sent(client, linked, mock_linkedin):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(
            200, json={"value": {"uploadUrl": "https://elsewhere.example/upload", "image": "x"}}
        )

    mock_linkedin(handler)
    form = make_approval(linked, b"\xff\xd8\xff")
    assert client.post(f"/api/chats/{linked[1]}/publish", json=form).is_error
    assert len(calls) == 1


def test_member_stats_and_scheduled_refresh(client, linked, mock_linkedin):
    uid, cid, binding = linked
    calls = []

    def handler(r):
        calls.append(r.url)
        if r.url.path.startswith("/rest/socialMetadata"):
            return httpx.Response(
                200,
                json={
                    "reactionSummaries": {"LIKE": {"count": 6}, "PRAISE": {"count": 4}},
                    "commentSummary": {"count": 3},
                },
            )
        if r.url.params["q"] == "entity":
            assert "entity=(share:urn%3Ali%3Ashare%3A7654321)" in str(r.url)
        else:
            assert r.url.params["q"] == "me"
        return httpx.Response(
            200, json={"elements": [{"count": 8 if r.url.params["queryType"] == "REACTION" else 2}]}
        )

    mock_linkedin(handler)
    chat.handle(uid, cid, "/track " + URN, {})
    assert plugin.tracked(uid)[0]["metrics"] == {"reactions": 8, "comments": 2}
    chat.handle(uid, cid, "how many likes did all my posts get?", {})
    reply = s.conversation(uid, cid)["messages"][-1]["text"]
    assert "8 reactions" in reply and "8 likes" not in reply
    assert client.post("/api/linkedin/monitor", json={"enabled": True}).is_success
    plugin.poll_due()
    plugin.poll_due()
    assert len(calls) == 7
    assert plugin.totals(uid)["metrics"] == {"reactions": 8, "comments": 2}
    result = plugin.tracked(uid)[0]
    assert result["metrics"] == {"likes": 6, "reactions": 10, "comments": 3}
    assert result["previous"]["reactions"] == 8
    chat.handle(uid, cid, "how many likes did my latest post get?", {})
    assert "6 likes" in s.conversation(uid, cid)["messages"][-1]["text"]
    s.run("UPDATE connections SET member='a-different-profile' WHERE uid=?", uid)
    assert not plugin.tracked(uid)


def test_expired_token_and_missing_approval(client, linked):
    uid, cid, _ = linked
    s.run("UPDATE connections SET scopes='w_member_social' WHERE uid=?", uid)
    assert client.post("/api/linkedin/monitor", json={"enabled": True}).is_error
    chat.handle(uid, cid, "How many comments across all posts?", {})
    assert "unavailable" in s.conversation(uid, cid)["messages"][-1]["text"]
    s.run("UPDATE connections SET expires=1 WHERE uid=?", uid)
    with pytest.raises(s.Notice, match="Reconnect"):
        plugin.call(uid, "get_post_metrics")


def test_analytics_is_never_zero_filled(linked, mock_linkedin):
    mock_linkedin(lambda r: httpx.Response(200, json={"elements": []}))
    with pytest.raises(s.Notice, match="not returned"):
        plugin.call(linked[0], "get_post_metrics")


def test_tracking_stale_data_on_denial(client, linked, mock_linkedin):
    uid, _, _ = linked
    s.run(
        "INSERT INTO tracked(uid,member,urn,title,created,metrics,checked) VALUES(?,?,?,?,?,?,?)",
        uid,
        "test-sub",
        URN,
        "old",
        1,
        '{"comments":15}',
        2,
    )
    mock_linkedin(lambda r: httpx.Response(403, json={"message": "sensitive-data"}))
    result = client.post("/api/linkedin/refresh", json={}).json()
    assert "denied access" in result["error"]
    assert result["posts"][0]["metrics"]["comments"] == 15 and result["posts"][0]["checked"] == 2


def test_scheduled_totals_before_first_local_post(client, linked, mock_linkedin):
    uid, cid, _ = linked
    mock_linkedin(lambda r: httpx.Response(200, json={"elements": [{"count": 11}]}))
    client.post("/api/linkedin/monitor", json={"enabled": True})
    plugin.poll_due()
    assert not plugin.tracked(uid)
    assert plugin.totals(uid)["metrics"] == {"reactions": 11, "comments": 11}
    chat.handle(uid, cid, "How many likes have I received?", {})
    assert "All member posts" in s.conversation(uid, cid)["messages"][-1]["text"]
    client.post("/api/linkedin/disconnect", json={})
    assert plugin.totals(uid) is None
