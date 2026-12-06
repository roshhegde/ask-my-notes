"""Address quality: how likely is a courier to find this address?

Incomplete or vague addresses are one of the biggest causes of COD
return-to-origin (RTO). Two judges share one output shape,
{"score": 0.0-1.0, "issues": [...]} where 1.0 means "deliverable":

- heuristic_judge: fast regex checks, free, runs on every order.
- llm_judge: an LLM reads the address like a delivery agent would. Only
  called for orders in the grey zone (see scorer.py), to keep cost down.
"""

import json
import re

from . import llm

# A house, flat, plot or shop number, e.g. "B-204", "#12", "H.No 5", "Plot 7A".
_UNIT = re.compile(
    r"(\b(flat|house|h\.?\s?no|plot|door|shop|room|qtr|quarter|block|bldg)\b[\s.:#-]*\w+)"
    r"|(#\s?\d+)|(\b[a-z]?-?\d{1,4}[a-z]?\s*[,/-])|(^\s*\d{1,4}[a-z]?\b)",
    re.IGNORECASE,
)
_PINCODE = re.compile(r"\b[1-9]\d{5}\b")
_JUNK = re.compile(r"\b(test|asdf|xyz|abc|na|n/a|qwerty|dummy)\b", re.IGNORECASE)
_REPEAT = re.compile(r"(.)\1{4,}")
_LANDMARK_ONLY = re.compile(r"^\s*(near|opp|opposite|behind|beside)\b", re.IGNORECASE)


def heuristic_judge(address, pincode=None):
    text = (address or "").strip()
    issues = []
    score = 1.0
    if len(text) < 15:
        issues.append("too short")
        score -= 0.4
    if not _UNIT.search(text):
        issues.append("no house/flat number")
        score -= 0.3
    if _JUNK.search(text) or _REPEAT.search(text):
        issues.append("looks like junk or test text")
        score -= 0.5
    if _LANDMARK_ONLY.search(text):
        issues.append("starts with a landmark instead of an address")
        score -= 0.2
    found = _PINCODE.findall(text)
    if pincode and found and str(pincode) not in found:
        issues.append("pincode in text does not match order pincode")
        score -= 0.3
    return {"score": round(max(0.0, min(1.0, score)), 2), "issues": issues, "judge": "heuristic"}


SYSTEM_PROMPT = """You check Indian delivery addresses for an e-commerce merchant.
Judge only whether a courier could find this address on the first attempt.
Indian addresses are often informal: flat numbers like "B-204", building names,
landmarks and Hinglish are normal and fine when a specific unit is still given.
Bad signs: no specific house/flat/shop, only a landmark, "will call" or "ask anyone",
placeholder or junk text, a pincode that contradicts the city, or contradictory parts.
Reply with JSON only: {"score": <0.0 to 1.0, 1.0 = clearly deliverable>, "issues": [<short strings>]}"""


def llm_judge(address, pincode=None, city=None):
    """Ask the LLM; fall back to the heuristic if the call or the JSON fails."""
    user = json.dumps({"address": address, "pincode": pincode, "city": city}, ensure_ascii=False)
    try:
        raw = llm.complete(SYSTEM_PROMPT, user)
        parsed = _parse_json(raw)
        score = float(parsed["score"])
        issues = [str(i)[:80] for i in parsed.get("issues", [])][:5]
        return {"score": round(max(0.0, min(1.0, score)), 2), "issues": issues, "judge": "llm"}
    except Exception as exc:  # any LLM failure must not block checkout
        result = heuristic_judge(address, pincode)
        result["judge"] = f"heuristic (llm failed: {type(exc).__name__})"
        return result


def _parse_json(raw):
    """Small models sometimes wrap JSON in prose or ``` fences; take the first object."""
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return json.loads(raw[start : end + 1])
