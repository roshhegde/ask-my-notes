"""POST /score  {order JSON}  ->  {"action", "risk", "reasons", ...}

Called by the merchant's checkout before COD is offered. Every decision is
written to CloudWatch Logs as one JSON line: that is the audit trail.
Phone and address are hashed in the log, so the audit trail holds no raw PII.
"""

import hashlib
import hmac
import json
import os
import time

from risk import scorer

MAX_BODY_BYTES = 4096  # an order is small; refuse anything bigger (cost and abuse guard)
REQUIRED = ("order_id", "order_value", "pincode", "address", "phone")
API_TOKEN = os.environ.get("API_TOKEN", "")  # shared secret with the merchant's checkout


def respond(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def _hash(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:12]


def handler(event, context):
    if API_TOKEN:
        sent = (event.get("headers") or {}).get("x-api-token", "")
        if not hmac.compare_digest(sent, API_TOKEN):
            return respond(401, {"error": "missing or wrong x-api-token"})
    raw = event.get("body") or ""
    if len(raw) > MAX_BODY_BYTES:
        return respond(413, {"error": "order too large"})
    try:
        order = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return respond(400, {"error": "body must be JSON"})
    missing = [k for k in REQUIRED if k not in order]
    if missing:
        return respond(400, {"error": f"missing fields: {', '.join(missing)}"})

    start = time.time()
    try:
        decision = scorer.score_order(order)
    except (TypeError, ValueError) as exc:
        return respond(400, {"error": f"bad field value: {exc}"})

    print(json.dumps({
        "audit": "rto_decision",
        "order_id": order["order_id"],
        "phone_hash": _hash(order["phone"]),
        "address_hash": _hash(order["address"]),
        "action": decision["action"],
        "risk": decision["risk"],
        "reasons": decision["reasons"],
        "llm_used": decision["llm_used"],
        "model_version": decision.get("model_version"),
        "ms": int((time.time() - start) * 1000),
    }))
    return respond(200, decision)
