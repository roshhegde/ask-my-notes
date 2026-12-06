"""Fit the risk model on data/dev.jsonl, then pick the action thresholds that
minimise rupee loss on dev. Writes src/risk/model.json. The test set is not touched.

    python eval/train.py
"""

import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from risk import address, costs, scorer  # noqa: E402

MODEL_FILE = os.path.join(HERE, "..", "src", "risk", "model.json")


def load(name):
    with open(os.path.join(HERE, "..", "data", f"{name}.jsonl")) as f:
        return [json.loads(line) for line in f]


def fit_logistic(X, y, l2=0.01, lr=0.5, steps=3000):
    """Plain batch gradient descent. Nine features, 600 rows: no library needed."""
    w = {name: 0.0 for name in scorer.FEATURES}
    n = len(X)
    for _ in range(steps):
        grad = {name: 0.0 for name in scorer.FEATURES}
        for x, label in zip(X, y):
            p = scorer.probability(x, w)
            for name in scorer.FEATURES:
                grad[name] += (p - label) * x[name] / n
        for name in scorer.FEATURES:
            penalty = 0.0 if name == "bias" else l2 * w[name]
            w[name] -= lr * (grad[name] + penalty)
    return {k: round(v, 3) for k, v in w.items()}


def tune_thresholds(probs, rows):
    """Grid search the two cut-offs for the lowest total expected loss."""
    best = None
    grid = [i / 100 for i in range(5, 96)]
    for t1 in grid:
        for t2 in grid:
            if t2 < t1:
                continue
            thresholds = {"confirm_address": t1, "prepaid_only": t2}
            total = sum(
                costs.cost(scorer.decide(p, thresholds), r["label_rto"], r["order_value"])
                for p, r in zip(probs, rows)
            )
            if best is None or total < best[0]:
                best = (total, thresholds)
    return best


def main():
    rows = load("dev")
    X = [scorer.features(r, address.heuristic_judge(r["address"], r["pincode"])["score"]) for r in rows]
    y = [1.0 if r["label_rto"] else 0.0 for r in rows]

    weights = fit_logistic(X, y)
    probs = [scorer.probability(x, weights) for x in X]
    loss = -sum(math.log(p if t else 1 - p) for p, t in zip(probs, y)) / len(y)
    total, thresholds = tune_thresholds(probs, rows)

    # The LLM re-reads the address only near the decision boundaries.
    band = [round(max(0.0, thresholds["confirm_address"] - 0.12), 2),
            round(min(1.0, thresholds["prepaid_only"] + 0.08), 2)]
    model = {"version": "v1-dev600", "weights": weights, "thresholds": thresholds, "llm_band": band}
    with open(MODEL_FILE, "w") as f:
        json.dump(model, f, indent=2)
        f.write("\n")
    print(json.dumps(model, indent=2))
    print(f"dev log-loss {loss:.3f}, dev expected loss ₹{total:,.0f}", file=sys.stderr)


if __name__ == "__main__":
    main()
