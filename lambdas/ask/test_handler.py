import os

os.environ.setdefault("NOTES_BUCKET", "test-bucket")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

from datetime import datetime, timedelta, timezone  # noqa: E402

import handler as ask  # noqa: E402
from handler import build_prompt, cosine, handler, history_to_messages, top_chunks  # noqa: E402


def test_cosine_identical_and_orthogonal():
    assert cosine([1, 0], [1, 0]) == 1
    assert cosine([1, 0], [0, 1]) == 0


def test_top_chunks_picks_closest():
    chunks = [
        {"source": "a", "text": "far", "vector": [0, 1]},
        {"source": "b", "text": "near", "vector": [1, 0.1]},
        {"source": "c", "text": "mid", "vector": [1, 1]},
    ]
    best = top_chunks([1, 0], chunks, k=2)
    assert [c["text"] for c in best] == ["near", "mid"]


def test_prompt_numbers_chunks_and_names_sources():
    prompt = build_prompt("What is S3?", [{"source": "notes/aws.md", "text": "S3 stores objects."}])
    assert "[1] (source: notes/aws.md)" in prompt
    assert prompt.endswith("Question: What is S3?")


def test_rejects_missing_and_long_questions():
    assert handler({"body": "{}"}, None)["statusCode"] == 400
    assert handler({"body": "not json"}, None)["statusCode"] == 400
    assert handler({"body": '{"question": "' + "x" * 501 + '"}'}, None)["statusCode"] == 400


def test_rejects_bad_session_id():
    resp = handler({"body": '{"question": "hi", "session_id": "../etc"}'}, None)
    assert resp["statusCode"] == 400


def test_gateway_tool_call_gets_plain_json_back():
    # The AgentCore Gateway sends the tool arguments as the event, no "body".
    result = handler({"question": ""}, None)
    assert "statusCode" not in result
    assert "error" in result


def _event(minutes_ago, role, text):
    ts = datetime(2027, 1, 1, tzinfo=timezone.utc) - timedelta(minutes=minutes_ago)
    return {"eventTimestamp": ts, "payload": [{"conversational": {"role": role, "content": {"text": text}}}]}


def test_history_is_oldest_first_and_starts_with_user():
    # AgentCore returns newest first.
    events = [
        _event(1, "ASSISTANT", "A2"),
        _event(2, "USER", "Q2"),
        _event(3, "ASSISTANT", "A1"),
        _event(4, "USER", "Q1"),
        _event(5, "ASSISTANT", "orphan answer"),
    ]
    msgs = history_to_messages(events)
    assert [(m["role"], m["content"][0]["text"]) for m in msgs] == [
        ("user", "Q1"), ("assistant", "A1"), ("user", "Q2"), ("assistant", "A2"),
    ]


class FakeMemory:
    def __init__(self):
        self.events = []

    def create_event(self, **kw):
        self.events.append({"eventTimestamp": kw["eventTimestamp"], "payload": kw["payload"], "sessionId": kw["sessionId"]})

    def list_events(self, **kw):
        mine = [e for e in self.events if e["sessionId"] == kw["sessionId"]]
        return {"events": list(reversed(mine))[: kw["maxResults"]]}


class FakeBedrock:
    def __init__(self):
        self.calls = []

    def converse(self, **kw):
        self.calls.append(kw)
        return {"output": {"message": {"content": [{"text": f"answer {len(self.calls)}"}]}}}


def test_follow_up_question_sees_earlier_turn(monkeypatch):
    memory, model = FakeMemory(), FakeBedrock()
    monkeypatch.setattr(ask, "MEMORY_ID", "mem_123")
    monkeypatch.setattr(ask, "_memory", memory)
    monkeypatch.setattr(ask, "bedrock", model)
    monkeypatch.setattr(ask, "load_index", lambda: [{"source": "n.md", "text": "S3 stores objects.", "vector": [1, 0]}])
    monkeypatch.setattr(ask, "embed", lambda text: [1, 0])

    first = handler({"body": '{"question": "What is S3?"}'}, None)
    session = __import__("json").loads(first["body"])["session_id"]
    handler({"body": '{"question": "Tell me more", "session_id": "%s"}' % session}, None)

    second_call = model.calls[1]["messages"]
    assert [m["role"] for m in second_call] == ["user", "assistant", "user"]
    assert second_call[0]["content"][0]["text"] == "What is S3?"  # plain question, not the notes prompt
    assert len(memory.events) == 2


def test_memory_failure_still_answers(monkeypatch):
    class Broken:
        def list_events(self, **kw):
            raise RuntimeError("AgentCore down")

        def create_event(self, **kw):
            raise RuntimeError("AgentCore down")

    monkeypatch.setattr(ask, "MEMORY_ID", "mem_123")
    monkeypatch.setattr(ask, "_memory", Broken())
    monkeypatch.setattr(ask, "bedrock", FakeBedrock())
    monkeypatch.setattr(ask, "load_index", lambda: [{"source": "n.md", "text": "x", "vector": [1, 0]}])
    monkeypatch.setattr(ask, "embed", lambda text: [1, 0])
    resp = handler({"body": '{"question": "hi", "session_id": "abc"}'}, None)
    assert resp["statusCode"] == 200
