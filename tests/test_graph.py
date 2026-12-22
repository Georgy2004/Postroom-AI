"""Run the actual chat model adapter and LangGraph with simulated provider responses."""

import json

from langchain_openai._compat import httpx

import chat
import github_mcp as gh
import linkedin_agent as writer
import storage as s


def test_live_pipeline_using_mock_transport(profile, monkeypatch):
    uid, cid = profile
    calls = []

    def send(self, request, **kwargs):
        data = json.loads(request.content)
        tool = data["tools"][0]["function"]["name"] if data.get("tools") else "write"
        calls.append((tool, data["messages"][-1]["content"]))
        answers = {
            "Intent": {"action": "answer", "text": "Your audience is new developers."},
            "IntakeResult": {
                "post_type": "event_announcement",
                "missing_numbers": [] if "Friday" in calls[-1][1] else [1],
            },
            "FactSheet": {"facts": [{"statement": "Python workshop on Friday", "kind": "event"}]},
            "ProjectFindings": {
                "findings": [
                    {
                        "file_id": 1,
                        "statement": "A Python workshop is offered on Friday.",
                        "quote": "Python workshop on Friday",
                    },
                    {
                        "file_id": 1,
                        "statement": "An invented metric of 700 participants.",
                        "quote": "Python workshop on Friday",
                    },
                    {"file_id": 1, "statement": "Invented quote.", "quote": "no such line exists"},
                    {"file_id": 9, "statement": "Wrong file.", "quote": "Python workshop on Friday"},
                ]
            },
            "Plan": {
                "post_type": "event_announcement",
                "audience": "Students",
                "angles": [
                    {"title": title, "hook_style": "question", "fact_ids": [1]}
                    for title in ("One", "Two", "Three")
                ],
            },
            "CriticReport": {
                "scores": [
                    {
                        "index": i,
                        "hook": 9,
                        "specificity": 9,
                        "clarity": 9,
                        "authenticity": 9,
                        "call_to_action": 9,
                        "feedback": "Good",
                    }
                    for i in range(3)
                ]
            },
            "ClaimReport": {
                "claims": [{"claim": "Python workshop on Friday", "supported": True, "fact_id": 1}]
            },
        }
        msg = {"role": "assistant", "content": "Python workshop on Friday\n\n#Python #Study #Learn"}
        if tool != "write":
            msg.update(
                content=None,
                tool_calls=[
                    {
                        "id": "mock",
                        "type": "function",
                        "function": {"name": tool, "arguments": json.dumps(answers[tool])},
                    }
                ],
            )
        return httpx.Response(
            200,
            request=request,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 123,
                "model": "mock",
                "choices": [
                    {
                        "message": msg,
                        "index": 0,
                        "finish_reason": "stop" if tool == "write" else "tool_calls",
                    }
                ],
            },
        )

    monkeypatch.setenv("GROQ_API_KEY", "mock-value")
    monkeypatch.setattr(httpx.Client, "send", send)
    monkeypatch.setattr(writer, "llm", writer.make_llm(writer.MAIN_MODEL, 0.3))
    monkeypatch.setattr(writer, "llm_fast", writer.make_llm(writer.FAST_MODEL, 0))
    chat.handle(uid, cid, "Remember I prefer short posts", {})
    chat.handle(uid, cid, "Draft a post about my Python workshop", {})
    assert s.chat(uid, cid)["pending"]
    chat.handle(uid, cid, "Friday at 11 am", {})
    assert not s.chat(uid, cid)["pending"]
    d = s.conversation(uid, cid)["messages"][-1]
    assert d["details"]["score"] == 9 and len(d["details"]["alternatives"]) == 2
    assert len([a for a, b in calls if a == "write" and "short posts" in b]) == 3
    chat.handle(uid, cid, "Who is my audience?", {})
    assert s.conversation(uid, cid)["messages"][-1]["text"] == "Your audience is new developers."
    assert "Python workshop" in calls[-1][1] and "short posts" in calls[-1][1]
    chat.handle(uid, cid, "Make it friendlier", {"full": False})
    assert "friendlier" in calls[-1][1] and "Python workshop" in calls[-1][1]

    # Send a project through the same graph with the real structured-output adapter.
    calls.clear()

    def fake_study(user, selection):
        assert user == uid
        meta = selection.model_dump(exclude={"consent", "binding"})
        meta["skipped"] = []
        return meta, [{"path": "README.md", "text": "A Python workshop on Friday. RawExcerptMarker."}]

    monkeypatch.setattr(gh, "study", fake_study)
    selection = gh.Selection(
        repo="demo/workshops",
        sha="c" * 40,
        binding="public",
        paths=["README.md"],
        private=False,
        include_link=True,
    )
    chat.handle(
        uid,
        cid,
        "Draft a post about this project for students",
        {"full": False, "web": True, "image": True},
        selection=selection,
    )
    d = s.conversation(uid, cid)["messages"][-1]
    assert d["details"]["facts"][-1] == {
        "text": "A Python workshop is offered on Friday.",
        "source": "README.md",
    }
    assert len(d["details"]["facts"]) == 2
    assert d["details"]["github"]["sha"] == "c" * 40 and d["details"]["score"] == 9
    assert d["body"].endswith("https://github.com/demo/workshops")
    assert all(
        a["text"].endswith("https://github.com/demo/workshops") for a in d["details"]["alternatives"]
    )
    assert "RawExcerptMarker" not in json.dumps(d)
    assert [tool for tool, text in calls if "RawExcerptMarker" in text] == ["ProjectFindings"]
    assert not any(t in {"IntakeResult", "FactSheet", "SearchQueries"} for t, _ in calls)
    assert any("offered on Friday" in m for t, m in calls if t == "Plan")
    chat.handle(uid, cid, "Make it shorter", {})
    revised = s.conversation(uid, cid)["messages"][-1]
    assert d["details"]["github"] == revised["details"]["github"]
    assert sum(t == "ProjectFindings" for t, _ in calls) == 1
