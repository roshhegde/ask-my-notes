# 5-minute pitch: COD Risk Agent

Target: about 650 spoken words. Record screen + voice. Times are cumulative.

## 0:00–0:40 The problem (hook)

- "A D2C merchant ships a ₹1,600 COD order to Lucknow. Four days later it comes back: nobody at that address. The merchant just paid shipping twice and sold nothing."
- That's return-to-origin. A big share of COD orders in India end this way, and most merchants fight it with a blunt tool: turn off COD for whole pincodes.
- One line: "I built an agent that decides, order by order, whether to ship COD, confirm the address, or ask for prepaid, and I measured what it saves in rupees."

## 0:40–1:30 What it does (the defensive actions)

- Show the three actions table from the README. Stress: defense-only, reversible, nothing cancelled, no money moved.
- Every decision returns reasons a support person can read, and leaves a hashed audit line.

## 1:30–2:45 Live demo

1. `curl` a clean Bengaluru order: `ALLOW_COD`, risk low, LLM not called.
2. `curl` `data/sample_order.json` ("Flat 1, will call when you reach, Gomti Nagar"): the regex rates the address 1.0, the score lands in the grey zone, the LLM reads it and flags "no specific unit / will call". Show the action change.
3. `curl` a junk order (invalid phone, "near the bus stand", 3 orders in 24h, 2 AM): `PREPAID_ONLY` with no LLM call needed.
4. Flash the CloudWatch audit line: hashed phone and address, action, reasons, model version.

## 2:45–3:45 Results, honestly

- Show the held-out table: agent vs allow-all vs pincode blocklist.
- Say the numbers out loud: precision, recall, share of good buyers flagged, and the false-positive cost in rupees.
- The surprise: the pincode blocklist loses money. It punishes good buyers and misses bad addresses everywhere else.
- Show the LLM run: which rows moved (`messy_good` false positives down, `bad_subtle` caught up) and what share of orders needed an LLM call.
- Caveat in one sentence: synthetic data, my own generator, so this proves the method and the trade-off, not real-world accuracy.

## 3:45–4:30 How it's built and why it's cheap

- Architecture diagram from the README.
- Cheap model on every order, LLM only in the grey zone, falls back to regex if the LLM is slow or down, so checkout never waits.
- Thresholds are chosen by rupee loss on a dev set, not by accuracy.
- Serverless: API Gateway + Lambda + Bedrock Nova Micro, about 10 cents a month at 10k orders, $0 locally with Floci + Ollama.

## 4:30–5:00 What's next and close

- On real data: train on a merchant's past COD orders, A/B test address confirmation on 5% of traffic to measure the real save and abandon rates.
- Extensions: an abuse-ring check across many merchants (same phone, many addresses), and a WhatsApp confirmation flow.
- Close: "Fewer parcels coming back, fewer good buyers turned away, and every decision explained."

## Before recording

- Run `python eval/evaluate.py --llm ollama` and paste its numbers into the results slide.
- Have three curl commands ready in a terminal with a large font.
- Keep the repo README open as your backup slide deck.
