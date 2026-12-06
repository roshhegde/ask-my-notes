"""One tiny function, complete(system, user) -> text, with swappable backends.

LLM_BACKEND:
  bedrock  Bedrock Converse (Nova Micro by default). Used in Lambda on AWS, and
           on Floci, which forwards Converse calls to Ollama on your Mac.
  ollama   Ollama's HTTP API directly. Used by the eval script on your Mac.
  none     No LLM. address.llm_judge then falls back to the heuristic.
"""

import json
import os
import urllib.request

BACKEND = os.environ.get("LLM_BACKEND", "bedrock")
MODEL_ID = os.environ.get("CHAT_MODEL_ID", "amazon.nova-micro-v1:0")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
MAX_TOKENS = 150  # the reply is a short JSON object; capping it caps the cost

_bedrock = None


def complete(system, user):
    if BACKEND == "none":
        raise RuntimeError("LLM disabled (LLM_BACKEND=none)")
    if BACKEND == "ollama":
        return _ollama(system, user)
    return _bedrock_converse(system, user)


def _bedrock_converse(system, user):
    global _bedrock
    if _bedrock is None:
        import boto3  # imported lazily so the eval and tests run without boto3
        from botocore.config import Config

        # New accounts have tiny Bedrock quotas: back off instead of failing.
        _bedrock = boto3.client(
            "bedrock-runtime",
            config=Config(retries={"max_attempts": 4, "mode": "adaptive"}, read_timeout=10),
        )
    response = _bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": user}]}],
        inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0},
    )
    return response["output"]["message"]["content"][0]["text"]


def _ollama(system, user):
    body = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "num_predict": MAX_TOKENS},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())["message"]["content"]
