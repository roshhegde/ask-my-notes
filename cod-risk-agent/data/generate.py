"""Generate a synthetic, labeled set of COD orders. No real people, merchants or Razorpay data.

    python data/generate.py            # writes data/dev.jsonl (600) and data/test.jsonl (400)

How labels are made: each order gets a hidden "true" address quality and
buyer behaviour; the RTO label is then sampled from a noisy logistic function of
those hidden values. The scorer never sees the hidden values or the label, only
the order fields a merchant would have at checkout.

Honest caveat: the same person wrote this generator and the scorer, so the
features line up better than real data would. Treat the eval numbers as a test
of the pipeline and the cost trade-offs, not as real-world accuracy.
"""

import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PINCODE_FILE = os.path.join(HERE, "..", "src", "risk", "pincode_stats.json")

# Real pincode/city pairs so addresses look plausible; the RTO rates are invented.
PINCODES = {
    "560034": ("Bengaluru", "Koramangala", 0.12),
    "560038": ("Bengaluru", "Indiranagar", 0.10),
    "400053": ("Mumbai", "Andheri West", 0.14),
    "400706": ("Navi Mumbai", "Nerul", 0.16),
    "110024": ("New Delhi", "Lajpat Nagar", 0.15),
    "122001": ("Gurugram", "Sector 14", 0.18),
    "500081": ("Hyderabad", "Madhapur", 0.13),
    "600040": ("Chennai", "Anna Nagar", 0.12),
    "411038": ("Pune", "Kothrud", 0.13),
    "700091": ("Kolkata", "Salt Lake", 0.17),
    "302017": ("Jaipur", "Malviya Nagar", 0.24),
    "226010": ("Lucknow", "Gomti Nagar", 0.27),
    "800001": ("Patna", "Gandhi Maidan", 0.36),
    "831001": ("Jamshedpur", "Bistupur", 0.29),
    "248001": ("Dehradun", "Rajpur Road", 0.25),
    "176215": ("Dharamshala", "Kotwali Bazaar", 0.31),
    "845401": ("Motihari", "Station Road", 0.42),
    "854301": ("Purnia", "Line Bazaar", 0.40),
    "244001": ("Moradabad", "Civil Lines", 0.34),
    "331001": ("Churu", "Main Bazaar", 0.38),
}

BUILDINGS = ["Sunshine Apartments", "Green Park Residency", "Sai Krupa Nilaya", "Lake View Towers",
             "Shanti Niketan", "Royal Enclave", "Gokul Dham Society", "Prestige Heights"]
STREETS = ["12th Main Road", "2nd Cross", "MG Road", "Station Road", "Nehru Marg", "Link Road",
           "Gandhi Chowk Road", "Temple Street"]
SHOPS = ["Sharma Kirana Store", "Balaji Medicals", "Annapurna Sweets", "New Mobile Point"]
LANDMARKS = ["the Hanuman temple", "the bus stand", "the water tank", "the government school",
             "the metro station", "the big peepal tree"]

ADDRESS_CLASSES = [  # (name, share, hidden true quality)
    ("clean", 0.55, 0.95),
    ("messy_good", 0.20, 0.85),   # real Indian addresses a regex mislabels as bad
    ("bad_obvious", 0.10, 0.10),  # junk a regex catches
    ("bad_subtle", 0.15, 0.25),   # vague addresses a regex lets through
]


def make_address(rng, cls, pincode):
    city, area, _ = PINCODES[pincode]
    b, s, shop, lm = rng.choice(BUILDINGS), rng.choice(STREETS), rng.choice(SHOPS), rng.choice(LANDMARKS)
    unit = f"{rng.choice('ABCD')}-{rng.randint(1, 15)}{rng.randint(0, 9):02d}"
    if cls == "clean":
        return rng.choice([
            f"Flat {unit}, {b}, {s}, {area}, {city} {pincode}",
            f"House No. {rng.randint(1, 400)}, {s}, {area}, {city} - {pincode}",
            f"{rng.randint(1, 999)}/{rng.randint(1, 40)}, {s}, {area}, {city}",
        ])
    if cls == "messy_good":
        return rng.choice([
            f"{shop}, {s}, {area}, {city}",
            f"{b} second floor left side door, {area}, {city}",
            f"{rng.choice(['Sharma', 'Reddy', 'Iyer', 'Khan'])} niwas, gali no {rng.randint(1, 9)}, {area} {city}",
            f"upar wala ghar, {shop} ke upar, {s}, {area}",
        ])
    if cls == "bad_obvious":
        return rng.choice([
            "test address",
            "asdf asdf",
            f"near {lm}",
            f"{city}",
            "aaaaaaa",
            f"xyz, {area}",
        ])
    # bad_subtle: passes the regex but a courier would struggle
    wrong_pin = rng.choice([p for p in PINCODES if PINCODES[p][0] != city])
    return rng.choice([
        f"Flat 1, will call when you reach, {area}, {city}",
        f"House no. {rng.randint(1, 50)}, ask anyone near {lm}, {city} {wrong_pin}",
        f"#{rng.randint(1, 99)}, somewhere behind {lm}, {area}, {city}",
        f"Room {rng.randint(1, 9)}, PG, full address on call, {city}",
        f"{rng.randint(1, 99)}, same as last time, {area}",
    ])


def make_phone(rng, invalid):
    if invalid:
        return rng.choice(["9999999999", "12345", "0000000000", "5" + "".join(rng.choices("0123456789", k=9))])
    return rng.choice("6789") + "".join(rng.choices("0123456789", k=9))


def make_order(rng, i, prefix):
    pincode = rng.choice(list(PINCODES))
    city, _, pin_rate = PINCODES[pincode]
    r, acc = rng.random(), 0.0
    for cls, share, quality in ADDRESS_CLASSES:
        acc += share
        if r <= acc:
            break
    shady = cls.startswith("bad")  # bad addresses come with shadier behaviour more often

    prior = rng.choice([0, 0, 0, 1, 2, 3, 5, 8])
    prior_rto = sum(rng.random() < (0.35 if shady else 0.12) for _ in range(prior))
    value = int(math.exp(rng.uniform(math.log(299), math.log(6999))))
    velocity = rng.choice([0, 0, 0, 1, 2, 3]) if shady else rng.choice([0] * 8 + [1])
    phone_invalid = rng.random() < (0.20 if shady else 0.02)
    hour = rng.randint(0, 5) if rng.random() < (0.30 if shady else 0.10) else rng.randint(6, 23)

    cust_rate = (prior_rto + 0.4) / (prior + 2)
    z = (-2.6 + 2.8 * (1 - quality) + 4.0 * (pin_rate - 0.2) + 0.5 * (prior == 0)
         + 3.0 * (cust_rate - 0.2) + 0.5 * (math.log10(value) - 3) + 0.4 * velocity
         + 1.0 * phone_invalid + 0.3 * (hour < 6) + rng.gauss(0, 0.6))
    label = rng.random() < 1 / (1 + math.exp(-z))

    return {
        "order_id": f"{prefix}-{i:04d}",
        "payment_method": "cod",
        "order_value": value,
        "pincode": pincode,
        "city": city,
        "address": make_address(rng, cls, pincode),
        "phone": make_phone(rng, phone_invalid),
        "customer": {"prior_orders": prior, "prior_rto": prior_rto},
        "orders_same_phone_24h": velocity,
        "hour": hour,
        "label_rto": label,           # ground truth: did this COD order come back?
        "address_class": cls,         # for error analysis only; the scorer never reads it
    }


def write(path, rows):
    with open(path, "w") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    # Different seeds: the test set is never seen while fitting or tuning.
    dev = [make_order(random.Random(1000 + i), i, "dev") for i in range(600)]
    test = [make_order(random.Random(9000 + i), i, "test") for i in range(400)]
    write(os.path.join(HERE, "dev.jsonl"), dev)
    write(os.path.join(HERE, "test.jsonl"), test)
    with open(PINCODE_FILE, "w") as f:
        json.dump({p: v[2] for p, v in PINCODES.items()}, f, indent=1)
    for name, rows in (("dev", dev), ("test", test)):
        rate = sum(r["label_rto"] for r in rows) / len(rows)
        print(f"{name}: {len(rows)} orders, RTO rate {rate:.1%}", file=sys.stderr)


if __name__ == "__main__":
    main()
