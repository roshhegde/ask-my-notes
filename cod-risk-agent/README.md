# COD Risk Agent: stop losing money on cash-on-delivery orders that come back

An AI risk agent that scores each cash-on-delivery (COD) order at checkout and,
when it looks likely to come back undelivered, takes one small defensive step:
ask the buyer to confirm their address, or offer prepaid instead of COD.

Built as a practice entry for the **AI Risk Manager** track of
[Razorpay's AI Buildathon](https://razorpay.com/buildathon) ("reduce merchant
losses from fraud, returns and chargebacks", judged on honest precision, recall
and false-positive cost, defense-only). It is an independent project: it uses
only synthetic data and calls no Razorpay API.

## Why this problem

- **COD is still a large share of Indian e-commerce orders, and a big slice of COD orders return to origin (RTO)**: the buyer refuses, isn't home, or the courier can't find the address. Every RTO costs the merchant two-way shipping and handling and ties up stock, with no sale.
- **It's a "returns" loss that is cheap to defend against.** The fixes are gentle and reversible: confirm the address, or switch that one order to prepaid. No order is cancelled and no money moves.
- **The LLM does work a rule can't.** Indian addresses are informal: "Sharma Kirana Store, 12th Main" is fine, while "Flat 1, will call when you reach" passes every regex but no courier can find it. An LLM reads an address the way a delivery agent would.
- **The false-positive cost is easy to price.** Turning off COD for a good buyer loses some sales. That trade-off is measured in rupees below, not hidden.

I picked RTO over card fraud (crowded, and the AI adds less) and over a chargeback evidence responder (hard to measure precision and recall honestly on synthetic data).

## How it works

```
 merchant checkout ──POST /score──► API Gateway (HTTP API, throttled, token header)
                                         │
                                         ▼
                                   Lambda: score order
                     ┌───────────────────┼────────────────────────┐
                     │ 1. features: pincode RTO rate, buyer       │
                     │    history, order value, phone check,      │
                     │    orders from same phone in 24h, hour     │
                     │ 2. regex address check (free, instant)     │
                     │ 3. logistic risk score                     │
                     │ 4. grey zone only ──► LLM re-reads address │──► Bedrock Nova Micro
                     │    and the score is recomputed             │    (or Ollama locally)
                     │ 5. cost-tuned thresholds pick an action    │
                     └───────────────────┼────────────────────────┘
                                         ▼
           { action, risk, reasons }  +  one JSON audit line in CloudWatch Logs
                                          (phone and address hashed, no raw PII)
```

| Action | When | What the merchant does |
|---|---|---|
| `ALLOW_COD` | low risk | ship as normal |
| `CONFIRM_ADDRESS` | medium risk | send a WhatsApp/SMS link to confirm or fix the address before shipping |
| `PREPAID_ONLY` | high risk | show UPI/card for this order instead of COD |

Design choices worth calling out:

- **LLM only in the grey zone.** Clear-cut orders are decided by the cheap model in milliseconds. The LLM is called only when the score is near a decision line, so cost and latency stay low, and a failed or slow LLM call falls back to the regex result instead of blocking checkout.
- **Thresholds are set by money, not accuracy.** `eval/train.py` fits the model on the dev set, then grid-searches the two cut-offs for the lowest total rupee loss using the cost table in `src/risk/costs.py`.
- **Defense-only by construction.** The agent can only return one of three reversible actions. It never cancels, refunds, blacklists or contacts anyone but the buyer.
- **Explainable.** Every decision comes with the top reasons ("address looks incomplete or vague", "several orders from this phone in 24h").
- **No database.** The merchant sends the buyer's order history with the request, so the stack is just API Gateway + Lambda + logs.

## Results (held-out test set, no LLM)

400 synthetic COD orders the model never saw while training or tuning, 31.8% of them RTO.
Full table: [`eval/results-none.md`](eval/results-none.md).

| Policy | Precision | Recall | Good orders flagged | Total loss | Saved per 1,000 orders |
|---|---|---|---|---|---|
| Allow all COD (today) | – | 0.00 | 0% | ₹31,750 | – |
| Pincode blocklist rule | 0.38 | 0.32 | 24.2% | ₹34,221 | **–₹6,178** (worse) |
| **Risk agent (no LLM)** | **0.62** | **0.59** | 16.5% | ₹20,440 | **₹28,276** |

The false-positive cost (sales lost from good buyers who were asked to confirm or pay upfront) is ₹4,416 of the agent's ₹20,440 total, and it's already counted in "saved".

The common merchant rule of switching off COD for bad pincodes loses money here: it annoys too many good buyers in those pincodes and misses bad addresses everywhere else.

**With the LLM:** run `python eval/evaluate.py --llm ollama` on a Mac with Ollama (see below). It writes `eval/results-ollama.md` with the same table plus how many orders needed an LLM call. Where to look: the `messy_good` row (good addresses a regex wrongly flags) and the `bad_subtle` row (vague addresses a regex lets through).

### Honest caveats

- **The data is synthetic, and I wrote both the generator and the scorer.** Features line up better than real data would. These numbers test the pipeline and the cost trade-offs; they are not a claim about real-world accuracy. The label is noisy on purpose (a random term in the generator), so no model can get near 100%.
- **The costs are assumptions** (₹250 per RTO, 30% margin, 30% of good buyers abandon when COD is removed, 5% when asked to confirm). They're all in `src/risk/costs.py`; change them and re-run.
- **On real data** the next step would be: train on the merchant's own past COD orders, and A/B test `CONFIRM_ADDRESS` on a small share of traffic to measure the real abandon and save rates.

## Run it ($0, on your laptop)

Everything below needs only Python 3.10+. No AWS, no packages.

```bash
cd cod-risk-agent
python -m unittest discover -s tests      # 17 unit tests
python data/generate.py                   # (re)build the synthetic dev and test sets
python eval/train.py                      # fit the model and tune thresholds on dev
python eval/evaluate.py                   # score the test set -> eval/results-none.md
```

With a local LLM (Ollama is already installed from the ask-my-notes local mode):

```bash
ollama pull llama3.2:3b
python eval/evaluate.py --llm ollama
```

## Deploy (AWS or free on Floci)

Same pattern as the parent ask-my-notes project. Terraform state for this folder is separate.

```bash
cd cod-risk-agent/infra
cp terraform.tfvars.example terraform.tfvars    # set your email and a long random api_token
export AWS_PROFILE=ask-my-notes
terraform init
terraform apply
```

Try it (replace the URL and token with yours):

```bash
curl -s -X POST "$(terraform output -raw score_url)" -H "content-type: application/json" -H "x-api-token: YOUR_TOKEN" --data @../data/sample_order.json
```

**Free local mode:** start Floci with `docker compose -f ../../local/compose.yaml up -d`, then `terraform workspace new local` (or `select local`) and `terraform apply`. Floci forwards the Lambda's Bedrock call to Ollama on your Mac.

**Tear down:** `terraform destroy`.

### Cost

| Service | Est. / month at 10,000 COD orders |
|---|---|
| Lambda (256 MB, arm64) | $0 (free tier) |
| API Gateway HTTP API | $0.01 |
| Bedrock Nova Micro (~half of orders, ~350 tokens each) | about $0.10 |
| CloudWatch Logs (30-day retention) | < $0.05 |
| AWS Budgets alarm | $0 |

Nothing runs when no orders come in.

## Files

```
cod-risk-agent/
  src/handler.py          Lambda entry: validate, score, write audit log
  src/risk/scorer.py      features, logistic score, grey-zone LLM call, action
  src/risk/address.py     regex address judge + LLM address judge
  src/risk/llm.py         Bedrock Converse / Ollama / none
  src/risk/costs.py       rupee cost of each action and outcome (assumptions)
  src/risk/model.json     trained weights, thresholds, LLM band
  data/generate.py        synthetic labeled orders (dev 600, test 400)
  eval/train.py           fit + cost-based threshold tuning (dev only)
  eval/evaluate.py        precision, recall, false-positive cost on test
  infra/                  Terraform: Lambda, HTTP API, logs, budget
  PITCH.md                5-minute pitch outline
```
