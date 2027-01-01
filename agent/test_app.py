from app import run_agent


def test_agent_calls_tool_then_answers():
    replies = iter([
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "1", "function": {"name": "ask_notes", "arguments": '{"question": "What is S3?"}'}}]},
        {"role": "assistant", "content": "S3 stores objects (source: aws.md)."},
    ])
    seen = []

    def fake_tool(question, session_id):
        seen.append((question, session_id))
        return {"answer": "S3 stores objects.", "sources": ["aws.md"]}

    result = run_agent("what's s3?", "sess-1", model=lambda m: next(replies), tool=fake_tool)
    assert result["answer"].startswith("S3 stores objects")
    assert seen == [("What is S3?", "sess-1")]
    assert result["steps"][0]["tool"] == "ask_notes"


def test_agent_stops_runaway_tool_loops():
    looping = {"role": "assistant", "content": "", "tool_calls": [
        {"id": "1", "function": {"name": "ask_notes", "arguments": "{}"}}]}
    result = run_agent("hi", "", model=lambda m: looping, tool=lambda q, s: {})
    assert result["answer"] == "Stopped after too many tool calls."
    assert len(result["steps"]) == 3
