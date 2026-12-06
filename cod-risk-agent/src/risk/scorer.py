"""Score a cash-on-delivery order for return-to-origin (RTO) risk and pick a defensive action.

Actions are defense-only and reversible. Nothing here cancels an order, refunds,
contacts anyone but the buyer, or touches money:

  ALLOW_COD         ship as normal
  CONFIRM_ADDRESS   ask the buyer to confirm or fix the address before shipping
  PREPAID_ONLY      offer prepaid (UPI/card) for this order instead of COD

Flow: cheap features + heuristic address check -> logistic risk score.
Only if that score lands in the grey band does the LLM re-read the address,
and the score is recomputed with its judgement.
"""

import json
import math
import os

from . import address

_HERE = os.path.dirname(__file__)
with open(os.path.join(_HERE, "model.json")) as f:
    MODEL = json.load(f)
with open(os.path.join(_HERE, "pincode_stats.json")) as f:
    PINCODE_RTO = json.load(f)  # the merchant's own historical RTO rate per pincode

DEFAULT_PINCODE_RTO = 0.22
FEATURES = [
    "bias",
    "address_bad",
    "pincode_rto",
    "first_order",
    "customer_rto_rate",
    "log_value",
    "velocity_24h",
    "phone_invalid",
    "night_order",
]
REASON_TEXT = {
    "address_bad": "address looks incomplete or vague",
    "pincode_rto": "high past RTO rate in this pincode",
    "first_order": "first order from this buyer",
    "customer_rto_rate": "buyer has refused COD orders before",
    "log_value": "high order value",
    "velocity_24h": "several orders from this phone in 24h",
    "phone_invalid": "phone number is not a valid Indian mobile",
    "night_order": "placed between midnight and 6 AM",
}


def phone_is_valid(phone):
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return len(digits) == 10 and digits[0] in "6789" and len(set(digits)) > 2


def features(order, address_score):
    customer = order.get("customer") or {}
    prior = int(customer.get("prior_orders", 0))
    prior_rto = int(customer.get("prior_rto", 0))
    value = max(1.0, float(order.get("order_value", 1)))
    hour = int(order.get("hour", 12))
    return {
        "bias": 1.0,
        "address_bad": 1.0 - address_score,
        "pincode_rto": PINCODE_RTO.get(str(order.get("pincode")), DEFAULT_PINCODE_RTO),
        "first_order": 1.0 if prior == 0 else 0.0,
        # Smoothed toward 20% so one refusal out of one order isn't treated as certainty.
        "customer_rto_rate": (prior_rto + 0.4) / (prior + 2),
        "log_value": math.log10(value) - 3.0,  # 0 at ₹1,000
        "velocity_24h": float(min(int(order.get("orders_same_phone_24h", 0)), 5)),
        "phone_invalid": 0.0 if phone_is_valid(order.get("phone")) else 1.0,
        "night_order": 1.0 if 0 <= hour < 6 else 0.0,
    }


def probability(feats, weights=None):
    weights = weights or MODEL["weights"]
    z = sum(weights[name] * feats[name] for name in FEATURES)
    return 1.0 / (1.0 + math.exp(-z))


def decide(p, thresholds=None):
    t = thresholds or MODEL["thresholds"]
    if p >= t["prepaid_only"]:
        return "PREPAID_ONLY"
    if p >= t["confirm_address"]:
        return "CONFIRM_ADDRESS"
    return "ALLOW_COD"


def reasons(feats, weights=None, top=3):
    weights = weights or MODEL["weights"]
    contributions = [
        (weights[name] * feats[name], name) for name in FEATURES if name != "bias"
    ]
    contributions.sort(reverse=True)
    return [REASON_TEXT[name] for value, name in contributions[:top] if value > 0.15]


def score_order(order, use_llm=True):
    if str(order.get("payment_method", "cod")).lower() != "cod":
        return {
            "order_id": order.get("order_id"),
            "action": "ALLOW",
            "risk": 0.0,
            "reasons": ["prepaid order: no RTO cash risk"],
            "llm_used": False,
        }

    addr = address.heuristic_judge(order.get("address"), order.get("pincode"))
    feats = features(order, addr["score"])
    p = probability(feats)

    low, high = MODEL["llm_band"]
    llm_used = False
    if use_llm and low <= p <= high:
        addr = address.llm_judge(order.get("address"), order.get("pincode"), order.get("city"))
        llm_used = addr["judge"] == "llm"
        feats = features(order, addr["score"])
        p = probability(feats)

    return {
        "order_id": order.get("order_id"),
        "action": decide(p),
        "risk": round(p, 3),
        "reasons": reasons(feats),
        "address": addr,
        "llm_used": llm_used,
        "model_version": MODEL["version"],
    }
