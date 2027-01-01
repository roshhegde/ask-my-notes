"""A small notes agent that follows the AgentCore Runtime container contract.

AgentCore Runtime runs any container that:
  * listens on port 8080 (0.0.0.0),
  * answers GET  /ping         -> {"status": "Healthy"}
  * answers POST /invocations  -> your agent's reply (JSON)
  * is built for linux/arm64.
The session id arrives in the X-Amzn-Bedrock-AgentCore-Runtime-Session-Id header.

This file uses only the Python standard library so every line is visible.
AWS's `bedrock-agentcore` SDK (BedrockAgentCoreApp) wraps the same contract.

The agent loop:
  1. Send the user's message to the model, with one tool: ask_notes.
  2. If the model asks for the tool, call the ask API and give it the result.
  3. Repeat until the model answers in plain text (max MAX_STEPS rounds).

Floci's Runtime never starts this container, so run it yourself with Docker
(see "Step 5" in the README) to watch it work.
"""

import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# OpenAI-compatible chat API. Locally that's Ollama; on AWS you would swap in
# Bedrock Converse (same idea: messages + tools).
MODEL_URL = os.environ.get("MODEL_URL", "http://host.docker.internal:11434/v1/chat/completions")
MODEL = os.environ.get("MODEL", "llama3.2:3b")
ASK_URL = os.environ.get("ASK_URL", "")  # the ask API (terraform output ask_url)
MAX_STEPS = 3  # guardrail: stop runaway tool loops (each step costs tokens)
SESSION_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id"

SYSTEM_PROMPT = (
    "You are a helpful assistant for the user's personal notes. "
    "For any question about their notes, call the ask_notes tool. "
    "Answer briefly and say which source the answer came from."
)

TOOLS = [{
    "type": "function",
    "function": {
        "name": "ask_notes",
        "description": "Answer a question using the user's uploaded notes.",
        "parameters": {
            "type": "object",
            "properties": {"question": {"type": "string", "description": "The question"}},
            "required": ["question"],
        },
    },
}]


def post_json(url, body, timeout=120):
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def call_model(messages):
    reply = post_json(MODEL_URL, {"model": MODEL, "messages": messages, "tools": TOOLS})
    return reply["choices"][0]["message"]


def ask_notes(question, session_id):
    """The tool. In production the agent would call it through the AgentCore
    Gateway (MCP); locally we call the same Lambda through its HTTP API."""
    if not ASK_URL:
        return {"error": "ASK_URL is not set"}
    body = {"question": question}
    if session_id:
        body["session_id"] = session_id  # ask Lambda keeps history in AgentCore Memory
    return post_json(ASK_URL, body)


def run_agent(prompt, session_id, model=call_model, tool=ask_notes):
    """Returns {"answer", "steps"}; steps shows what the agent did, for learning."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
    steps = []
    for _ in range(MAX_STEPS):
        message = model(messages)
        calls = message.get("tool_calls") or []
        if not calls:
            return {"answer": message.get("content", ""), "steps": steps}
        messages.append(message)
        for call in calls:
            args = json.loads(call["function"].get("arguments") or "{}")
            if call["function"]["name"] == "ask_notes":
                result = tool(args.get("question", prompt), session_id)
            else:
                result = {"error": "unknown tool"}
            steps.append({"tool": call["function"]["name"], "input": args, "output": result})
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id", ""),
                "content": json.dumps(result),
            })
    return {"answer": "Stopped after too many tool calls.", "steps": steps}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/ping":
            # "HealthyBusy" tells AgentCore not to stop a session mid-task.
            self._send(200, {"status": "Healthy"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/invocations":
            return self._send(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send(400, {"error": "Body must be JSON"})
        prompt = str(payload.get("prompt", "")).strip()
        if not prompt:
            return self._send(400, {"error": 'Send {"prompt": "..."}'})
        session_id = self.headers.get(SESSION_HEADER, "")
        try:
            self._send(200, run_agent(prompt, session_id))
        except Exception as err:  # noqa: BLE001 - report, don't crash the server
            self._send(500, {"error": str(err)})


if __name__ == "__main__":
    print("Agent listening on :8080 (GET /ping, POST /invocations)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
