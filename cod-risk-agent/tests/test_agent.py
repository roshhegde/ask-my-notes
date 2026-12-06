"""Run with:  python -m unittest discover -s tests   (from the cod-risk-agent folder)"""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import handler  # noqa: E402
from risk import address, costs, llm, scorer  # noqa: E402

GOOD = {
    "order_id": "t-1",
    "payment_method": "cod",
    "order_value": 899,
    "pincode": "560034",
    "city": "Bengaluru",
    "address": "Flat B-204, Lake View Towers, 12th Main Road, Koramangala, Bengaluru 560034",
    "phone": "9876543210",
    "customer": {"prior_orders": 4, "prior_rto": 0},
    "orders_same_phone_24h": 0,
    "hour": 14,
}
RISKY = {
    **GOOD,
    "order_id": "t-2",
    "order_value": 5999,
    "pincode": "845401",
    "address": "near the bus stand",
    "phone": "12345",
    "customer": {"prior_orders": 0, "prior_rto": 0},
    "orders_same_phone_24h": 3,
    "hour": 2,
}


class AddressTests(unittest.TestCase):
    def test_clean_address_scores_high(self):
        self.assertGreaterEqual(address.heuristic_judge(GOOD["address"], "560034")["score"], 0.9)

    def test_junk_address_scores_low(self):
        result = address.heuristic_judge("test address", "560034")
        self.assertLess(result["score"], 0.3)
        self.assertIn("looks like junk or test text", result["issues"])

    def test_pincode_mismatch_flagged(self):
        result = address.heuristic_judge("House No. 4, MG Road, Pune 411038", "560034")
        self.assertIn("pincode in text does not match order pincode", result["issues"])

    def test_llm_reply_with_prose_is_parsed(self):
        with mock.patch.object(llm, "complete", return_value='Sure! {"score": 0.2, "issues": ["only a landmark"]}'):
            result = address.llm_judge("near temple", "560034", "Bengaluru")
        self.assertEqual(result, {"score": 0.2, "issues": ["only a landmark"], "judge": "llm"})

    def test_llm_failure_falls_back_to_heuristic(self):
        with mock.patch.object(llm, "complete", side_effect=TimeoutError):
            result = address.llm_judge(GOOD["address"], "560034", "Bengaluru")
        self.assertTrue(result["judge"].startswith("heuristic"))


class ScorerTests(unittest.TestCase):
    def test_good_order_allowed(self):
        self.assertEqual(scorer.score_order(GOOD, use_llm=False)["action"], "ALLOW_COD")

    def test_risky_order_goes_prepaid(self):
        decision = scorer.score_order(RISKY, use_llm=False)
        self.assertEqual(decision["action"], "PREPAID_ONLY")
        self.assertTrue(decision["reasons"])

    def test_prepaid_orders_pass_through(self):
        self.assertEqual(scorer.score_order({**RISKY, "payment_method": "upi"})["action"], "ALLOW")

    def test_llm_only_called_in_grey_band(self):
        with mock.patch.object(address, "llm_judge") as judge:
            scorer.score_order(GOOD)  # clearly safe: no LLM call
            judge.assert_not_called()

    def test_phone_validation(self):
        self.assertTrue(scorer.phone_is_valid("+91 98765 43210"))
        self.assertFalse(scorer.phone_is_valid("9999999999"))
        self.assertFalse(scorer.phone_is_valid("5123456789"))

    def test_actions_are_defense_only(self):
        allowed = {"ALLOW", "ALLOW_COD", "CONFIRM_ADDRESS", "PREPAID_ONLY"}
        for p in (0.0, 0.3, 0.5, 0.99):
            self.assertIn(scorer.decide(p), allowed)


class CostTests(unittest.TestCase):
    def test_missed_rto_costs_full_loss(self):
        self.assertEqual(costs.cost("ALLOW_COD", True, 1000), costs.RTO_LOSS)

    def test_false_positive_has_a_price(self):
        self.assertGreater(costs.cost("PREPAID_ONLY", False, 1000), 0)


class HandlerTests(unittest.TestCase):
    def test_scores_an_order(self):
        with mock.patch("builtins.print"):
            response = handler.handler({"body": json.dumps(GOOD)}, None)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"])["action"], "ALLOW_COD")

    def test_rejects_missing_fields(self):
        response = handler.handler({"body": json.dumps({"order_id": "x"})}, None)
        self.assertEqual(response["statusCode"], 400)

    def test_token_required_when_configured(self):
        with mock.patch.object(handler, "API_TOKEN", "s3cret"):
            denied = handler.handler({"body": json.dumps(GOOD), "headers": {}}, None)
            with mock.patch("builtins.print"):
                allowed = handler.handler(
                    {"body": json.dumps(GOOD), "headers": {"x-api-token": "s3cret"}}, None
                )
        self.assertEqual(denied["statusCode"], 401)
        self.assertEqual(allowed["statusCode"], 200)

    def test_audit_log_has_no_raw_pii(self):
        with mock.patch("builtins.print") as printed:
            handler.handler({"body": json.dumps(GOOD)}, None)
        line = printed.call_args[0][0]
        self.assertNotIn(GOOD["phone"], line)
        self.assertNotIn("Koramangala", line)


if __name__ == "__main__":
    unittest.main()
