"""Ask: answer a question using the most relevant chunks of your notes.

POST /ask {"question": "...", "session_id": "optional"}
    -> {"answer": "...", "sources": [...], "session_id": "..."}

With a session_id, earlier turns are loaded from AgentCore Memory so
follow-up questions ("tell me more") have context.

The same function is also an MCP tool behind the AgentCore Gateway. The
Gateway calls it directly with the tool arguments ({"question": ...})
instead of an HTTP event, and expects a plain JSON result back.
"""

import json
import math
import os
import re
import urllib.request
import uuid
from datetime import datetime, timezone

import boto3
from botocore.config import Config

s3 = boto3.client("s3")
# Back off instead of failing when a new account's low Bedrock quota is hit.
bedrock = boto3.client(
    "bedrock-runtime",
    config=Config(retries={"max_attempts": 6, "mode": "adaptive"}),
)

BUCKET = os.environ["NOTES_BUCKET"]
# "bedrock" on AWS; "ollama" when running locally on Floci (no Titan there).
EMBED_BACKEND = os.environ.get("EMBED_BACKEND", "bedrock")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://host.docker.internal:11434")
OLLAMA_EMBED_MODEL = os.environ.get("OLLAMA_EMBED_MODEL", "nomic-embed-text")
EMBED_MODEL_ID = os.environ.get("EMBED_MODEL_ID", "amazon.titan-embed-text-v2:0")
EMBED_DIMENSIONS = int(os.environ.get("EMBED_DIMENSIONS", "256"))
CHAT_MODEL_ID = os.environ.get("CHAT_MODEL_ID", "amazon.nova-micro-v1:0")
TOP_K = 4
MAX_QUESTION_CHARS = 500  # cost guard: long prompts cost more tokens

# AgentCore Memory. Empty MEMORY_ID means the feature is off.
MEMORY_ID = os.environ.get("MEMORY_ID", "")
HISTORY_TURNS = 3  # question+answer pairs sent back to the model (cost guard)
ACTOR_ID = "web-user"  # one user for now; with login this becomes the user id
SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}$")

SYSTEM_PROMPT = (
    "You answer questions using only the notes provided. "
    "If the notes don't contain the answer, say you don't know. "
    "Keep answers short and mention which source you used."
)

_memory = None


def memory_client():
    """Created on first use, so the app still works if Memory is off."""
    global _memory
    if _memory is None:
        _memory = boto3.client("bedrock-agentcore")
    return _memory


def load_history(session_id):
    """Return earlier turns as Converse messages, oldest first.

    Memory is a nice-to-have: if it fails, answer without history.
    """
    if not (MEMORY_ID and session_id):
        return []
    try:
        events = memory_client().list_events(
            memoryId=MEMORY_ID,
            actorId=ACTOR_ID,
            sessionId=session_id,
            includePayloads=True,
            maxResults=HISTORY_TURNS * 2,
        )["events"]
    except Exception as err:  # noqa: BLE001 - degrade, don't fail the request
        print(json.dumps({"memory_error": "list_events", "detail": str(err)}))
        return []
    return history_to_messages(events)


def history_to_messages(events):
    """AgentCore returns newest first; Converse wants oldest first, alternating roles."""
    messages = []
    for event in sorted(events, key=lambda e: e["eventTimestamp"]):
        for item in event.get("payload", []):
            turn = item.get("conversational")
            if not turn:
                continue
            role = "user" if turn["role"] == "USER" else "assistant"
            text = turn["content"]["text"]
            if messages and messages[-1]["role"] == role:
                messages[-1]["content"][0]["text"] += "\n" + text
            else:
                messages.append({"role": role, "content": [{"text": text}]})
    # Converse requires the conversation to start with the user.
    while messages and messages[0]["role"] != "user":
        messages.pop(0)
    # ...and we are about to add a user turn, so it must end with the assistant.
    if messages and messages[-1]["role"] == "user":
        messages.pop()
    return messages


def save_turn(session_id, question, answer):
    if not (MEMORY_ID and session_id):
        return
    try:
        memory_client().create_event(
            memoryId=MEMORY_ID,
            actorId=ACTOR_ID,
            sessionId=session_id,
            eventTimestamp=datetime.now(timezone.utc),
            payload=[
                {"conversational": {"role": "USER", "content": {"text": question}}},
                {"conversational": {"role": "ASSISTANT", "content": {"text": answer}}},
            ],
        )
    except Exception as err:  # noqa: BLE001
        print(json.dumps({"memory_error": "create_event", "detail": str(err)}))


# Survives between warm invocations, so we only re-download index files
# whose ETag changed.
_index_cache = {}


def load_index():
    """Return every chunk as {"source", "text", "vector"}, refreshing changed files."""
    seen = set()
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix="index/"):
        for obj in page.get("Contents", []):
            key, etag = obj["Key"], obj["ETag"]
            seen.add(key)
            if _index_cache.get(key, {}).get("etag") != etag:
                doc = json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
                chunks = [{"source": doc["source"], **c} for c in doc["chunks"]]
                _index_cache[key] = {"etag": etag, "chunks": chunks}
    for key in list(_index_cache):
        if key not in seen:
            del _index_cache[key]
    return [c for entry in _index_cache.values() for c in entry["chunks"]]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def top_chunks(query_vector, chunks, k=TOP_K):
    scored = sorted(chunks, key=lambda c: cosine(query_vector, c["vector"]), reverse=True)
    return scored[:k]


def build_prompt(question, chunks):
    context = "\n\n".join(
        f"[{i + 1}] (source: {c['source']})\n{c['text']}" for i, c in enumerate(chunks)
    )
    return f"Notes:\n{context}\n\nQuestion: {question}"


def embed_ollama(text):
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/embed",
        data=json.dumps({"model": OLLAMA_EMBED_MODEL, "input": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())["embeddings"][0]


def embed(text):
    if EMBED_BACKEND == "ollama":
        return embed_ollama(text)
    response = bedrock.invoke_model(
        modelId=EMBED_MODEL_ID,
        body=json.dumps(
            {"inputText": text, "dimensions": EMBED_DIMENSIONS, "normalize": True}
        ),
    )
    return json.loads(response["body"].read())["embedding"]


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def parse_request(event):
    """Return (request dict, is_http). Raises ValueError on a bad body."""
    if "body" in event or "requestContext" in event:
        try:
            return json.loads(event.get("body") or "{}"), True
        except json.JSONDecodeError as err:
            raise ValueError("Body must be JSON") from err
    # AgentCore Gateway (MCP tool call): the event *is* the tool arguments.
    return event, False


def answer_question(question, session_id):
    """Core logic, shared by the HTTP API and the Gateway tool. Returns (status, body)."""
    if not question:
        return 400, {"error": 'Send {"question": "..."}'}
    if len(question) > MAX_QUESTION_CHARS:
        return 400, {"error": f"Keep questions under {MAX_QUESTION_CHARS} characters"}
    if session_id and not SESSION_ID_RE.match(session_id):
        return 400, {"error": "session_id: letters, digits, - and _ only (max 100)"}
    if MEMORY_ID and not session_id:
        session_id = uuid.uuid4().hex  # new conversation

    chunks = load_index()
    if not chunks:
        return 200, {"answer": "No notes indexed yet. Upload a file to notes/ first.", "sources": []}

    history = load_history(session_id)
    best = top_chunks(embed(question), chunks)
    result = bedrock.converse(
        modelId=CHAT_MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=history
        + [{"role": "user", "content": [{"text": build_prompt(question, best)}]}],
        inferenceConfig={"maxTokens": 400, "temperature": 0.2},
    )
    answer = result["output"]["message"]["content"][0]["text"]
    # Save the plain question, not the prompt with notes pasted in: smaller
    # events cost less and the notes are fetched fresh each time anyway.
    save_turn(session_id, question, answer)
    sources = sorted({c["source"] for c in best})
    print(json.dumps({
        "question_chars": len(question),
        "history_messages": len(history),
        "usage": result.get("usage"),
    }))
    body = {"answer": answer, "sources": sources}
    if session_id:
        body["session_id"] = session_id
    return 200, body


def handler(event, context):
    try:
        request, is_http = parse_request(event or {})
    except ValueError as err:
        return respond(400, {"error": str(err)})
    question = str(request.get("question", "")).strip()
    session_id = str(request.get("session_id") or "").strip()

    status, body = answer_question(question, session_id)
    return respond(status, body) if is_http else body
