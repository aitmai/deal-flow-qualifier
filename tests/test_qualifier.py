import json
import os
import unittest
from unittest.mock import Mock, patch

with patch.dict(os.environ, ANTHROPIC_API_KEY="test-only"):
    from agents import qualifier


def scores(value):
    return dict.fromkeys(
        ("market_size", "team", "traction", "moat", "business_model",
         "capital_efficiency", "risk"), value
    )


class QualificationTests(unittest.TestCase):
    def qualify(self, **payload):
        with patch.object(qualifier, "client") as client:
            response = client.messages.create.return_value
            response.content = [Mock(text=json.dumps(payload))]
            return qualifier.qualify_deal({"company": "Example"})

    def test_missing_criterion_never_becomes_a_verdict(self):
        for name in scores(8):
            with self.subTest(name=name):
                partial = scores(8)
                del partial[name]
                result = self.qualify(scores=partial)
                self.assertEqual(result["verdict"], "ERROR")
                self.assertIn(name, result["concerns"])
                self.assertEqual(result["scores"], {})

    def test_invalid_scores_container(self):
        for payload in ({}, {"scores": None}, {"scores": []}):
            with self.subTest(payload=payload):
                self.assertEqual(self.qualify(**payload)["verdict"], "ERROR")

    def test_invalid_values(self):
        for value in (0, 11, True, "8", None, [], {}, float("nan"), float("inf")):
            with self.subTest(value=value):
                result = self.qualify(scores={**scores(8), "team": value})
                self.assertEqual(result["verdict"], "ERROR")
                self.assertIn("team", result["concerns"])

    def test_server_overrides_model_at_verdict_boundaries(self):
        cases = [
            (scores(1), 10, "NO"),
            ({**scores(6), "risk": 5}, 59.5, "NO"),
            (scores(6), 60, "WATCH"),
            ({**scores(8), "risk": 7}, 79.5, "WATCH"),
            (scores(8), 80, "PASS"),
            (scores(10), 100, "PASS"),
            ({**scores(8), "moat": 7.4}, 79.1, "WATCH"),
        ]
        for card, total, verdict in cases:
            with self.subTest(total=total):
                result = self.qualify(scores=card, total_score=0, verdict="wrong")
                self.assertEqual(result["total_score"], total)
                self.assertEqual(result["verdict"], verdict)
