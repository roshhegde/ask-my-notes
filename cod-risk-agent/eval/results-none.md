# Eval results: `none`

Held-out test set: 400 synthetic COD orders, 127 of them RTO (31.8%). Thresholds were tuned on the dev set only.

| Policy | Precision | Recall | F1 | False positives | FP cost | Total loss | Saved vs allow-all | Per 1,000 orders saved |
|---|---|---|---|---|---|---|---|---|
| Allow all COD (today) | 0.00 | 0.00 | 0.00 | 0 of 273 good (0.0%) | ₹0 | ₹31,750 | ₹0 | ₹0 |
| Pincode blocklist rule | 0.38 | 0.32 | 0.35 | 66 of 273 good (24.2%) | ₹12,721 | ₹34,221 | ₹-2,471 | ₹-6,178 |
| Risk agent (no LLM) | 0.62 | 0.59 | 0.61 | 45 of 273 good (16.5%) | ₹4,416 | ₹20,440 | ₹11,310 | ₹28,276 |

**Actions taken by `Risk agent (no LLM)`:** ALLOW_COD 280, CONFIRM_ADDRESS 54, PREPAID_ONLY 66

## Where it wins and loses, by address type

| Address type | Orders | RTO caught | Good orders flagged |
|---|---|---|---|
| clean | 205 | 5 of 36 | 14 of 169 |
| messy_good | 81 | 3 of 9 | 10 of 72 |
| bad_subtle | 74 | 40 of 51 | 13 of 23 |
| bad_obvious | 40 | 27 of 31 | 8 of 9 |

Cost assumptions are in `src/risk/costs.py`. Data is synthetic; see the README caveat.
