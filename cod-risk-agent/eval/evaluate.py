"""Score the held-out test set and report precision, recall and rupee cost.

    python eval/evaluate.py                     # no LLM: heuristic address check only ($0, runs anywhere)
    python eval/evaluate.py --llm ollama        # + local LLM on grey-zone orders (Ollama on your Mac)
    python eval/evaluate.py --llm bedrock       # + Bedrock Nova Micro (needs AWS credentials + quota)

Writes eval/results-<mode>.md. "Flagged" means any action other than ALLOW_COD.
"""

import argparse
import json
import os
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

from risk import costs, llm, scorer  # noqa: E402


def load(name):
    with open(os.path.join(HERE, "..", "data", f"{name}.jsonl")) as f:
        return [json.loads(line) for line in f]


def allow_all(order):
    return "ALLOW_COD"


def pincode_rule(order):
    """What many merchants do today: switch off COD for historically bad pincodes."""
    rate = scorer.PINCODE_RTO.get(order["pincode"], scorer.DEFAULT_PINCODE_RTO)
    return "PREPAID_ONLY" if rate >= 0.30 else "ALLOW_COD"


def summarise(name, rows, actions, llm_calls=None, seconds=None):
    tp = fp = fn = tn = 0
    total = fp_cost = 0.0
    for row, action in zip(rows, actions):
        flagged = action != "ALLOW_COD"
        rto = row["label_rto"]
        c = costs.cost(action, rto, row["order_value"])
        total += c
        if flagged and rto:
            tp += 1
        elif flagged and not rto:
            fp += 1
            fp_cost += c
        elif rto:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "name": name,
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "fp_rate": fp / (fp + tn) if fp + tn else 0.0,
        "fp_cost": fp_cost,
        "total_cost": total,
        "actions": Counter(actions),
        "llm_calls": llm_calls,
        "seconds": seconds,
    }


def by_class(rows, actions):
    out = {}
    for row, action in zip(rows, actions):
        c = out.setdefault(row["address_class"], {"n": 0, "rto": 0, "caught": 0, "good_flagged": 0, "good": 0})
        c["n"] += 1
        flagged = action != "ALLOW_COD"
        if row["label_rto"]:
            c["rto"] += 1
            c["caught"] += flagged
        else:
            c["good"] += 1
            c["good_flagged"] += flagged
    return out


def money(x):
    return f"₹{x:,.0f}"


def report(mode, rows, results, classes):
    baseline = results[0]["total_cost"]
    n = len(rows)
    lines = [
        f"# Eval results: `{mode}`",
        "",
        f"Held-out test set: {n} synthetic COD orders, {sum(r['label_rto'] for r in rows)} "
        f"of them RTO ({sum(r['label_rto'] for r in rows) / n:.1%}). Thresholds were tuned on the dev set only.",
        "",
        "| Policy | Precision | Recall | F1 | False positives | FP cost | Total loss | Saved vs allow-all | Per 1,000 orders saved |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        saved = baseline - r["total_cost"]
        lines.append(
            f"| {r['name']} | {r['precision']:.2f} | {r['recall']:.2f} | {r['f1']:.2f} | "
            f"{r['fp']} of {r['fp'] + r['tn']} good ({r['fp_rate']:.1%}) | {money(r['fp_cost'])} | "
            f"{money(r['total_cost'])} | {money(saved)} | {money(saved / n * 1000)} |"
        )
    agent = results[-1]
    lines += ["", f"**Actions taken by `{agent['name']}`:** "
              + ", ".join(f"{k} {v}" for k, v in sorted(agent["actions"].items()))]
    if agent["llm_calls"] is not None:
        lines.append(f"\n**LLM calls:** {agent['llm_calls']} of {n} orders "
                     f"({agent['llm_calls'] / n:.0%}), the rest decided without an LLM. "
                     f"Wall time {agent['seconds']:.0f}s.")
    lines += ["", "## Where it wins and loses, by address type", "",
              "| Address type | Orders | RTO caught | Good orders flagged |", "|---|---|---|---|"]
    for cls in ("clean", "messy_good", "bad_subtle", "bad_obvious"):
        c = classes.get(cls)
        if c:
            lines.append(f"| {cls} | {c['n']} | {c['caught']} of {c['rto']} | {c['good_flagged']} of {c['good']} |")
    lines += ["", "Cost assumptions are in `src/risk/costs.py`. Data is synthetic; see the README caveat."]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", choices=["none", "ollama", "bedrock"], default="none")
    args = parser.parse_args()
    llm.BACKEND = args.llm

    rows = load("test")
    results = [
        summarise("Allow all COD (today)", rows, [allow_all(r) for r in rows]),
        summarise("Pincode blocklist rule", rows, [pincode_rule(r) for r in rows]),
    ]

    start = time.time()
    decisions = [scorer.score_order(r, use_llm=args.llm != "none") for r in rows]
    elapsed = time.time() - start
    actions = [d["action"] for d in decisions]
    calls = sum(d["llm_used"] for d in decisions) if args.llm != "none" else None
    name = "Risk agent (no LLM)" if args.llm == "none" else f"Risk agent + LLM ({args.llm})"
    results.append(summarise(name, rows, actions, calls, elapsed))

    text = report(args.llm, rows, results, by_class(rows, actions))
    out = os.path.join(HERE, f"results-{args.llm}.md")
    with open(out, "w") as f:
        f.write(text)
    with open(os.path.join(HERE, f"decisions-{args.llm}.jsonl"), "w") as f:
        for row, d in zip(rows, decisions):
            f.write(json.dumps({**d, "label_rto": row["label_rto"]}, ensure_ascii=False) + "\n")
    print(text)


if __name__ == "__main__":
    main()
