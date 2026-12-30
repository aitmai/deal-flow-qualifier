import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# The existing module constructs its SDK client on import. Use a dummy key;
# every model call below is mocked, so these tests need no API credentials.
with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key-not-real"}):
    from agents import qualifier


CRITERIA = (
    "market_size", "team", "traction", "moat", "business_model",
    "capital_efficiency", "risk",
)
DEAL = {"company": "Example", "sector": "Software", "stage": "Seed"}


def scorecard(score=8):
    return {
        "scores": dict.fromkeys(CRITERIA, score),
        # Deliberately wrong: the server must remain the authority here.
        "total_score": -1,
        "verdict": "NO",
        "strengths": "Promising traction.",
        "concerns": "Limited history.",
        "next_step": "Meet the founders.",
    }


def model_response(payload):
    return SimpleNamespace(content=[SimpleNamespace(text=payload)])


class QualifierTests(unittest.TestCase):
    def setUp(self):
        self.create = self.enterContext(
            patch.object(qualifier.client.messages, "create")
        )

    def qualify(self, payload, log_fn=None):
        self.create.reset_mock()
        self.create.return_value = model_response(json.dumps(payload))
        return qualifier.qualify_deal(DEAL, log_fn)

    def assert_review(self, result, detail=None):
        self.assertEqual(result["verdict"], "NEEDS_REVIEW")
        self.assertIsNone(result["total_score"])
        for value in result["scores"].values():
            self.assertNotIsInstance(value, bool)
            self.assertTrue(1 <= value <= 10)
        self.assertEqual(self.create.call_count, 2)
        self.assertEqual(result["company"], DEAL["company"])
        self.assertTrue(result["review_reason"])
        if detail is not None:
            self.assertIn(detail, result["review_reason"])
        # Partial results must also be safe for Flask/SSE and Google Sheets.
        json.dumps(result, allow_nan=False)

    def test_each_required_criterion_must_be_present(self):
        for criterion in CRITERIA:
            with self.subTest(criterion=criterion):
                payload = scorecard(10)
                del payload["scores"][criterion]
                self.assert_review(self.qualify(payload), criterion)

    def test_scores_object_is_required(self):
        payload = scorecard()
        del payload["scores"]
        self.assert_review(self.qualify(payload), "market_size")

    def test_scores_must_be_an_object(self):
        for value in (None, [], "invalid", 8, True):
            with self.subTest(value=value):
                payload = scorecard()
                payload["scores"] = value
                self.assert_review(self.qualify(payload), "market_size")

    def test_response_must_be_an_object(self):
        for payload in (None, [], "invalid", 8, True):
            with self.subTest(payload=payload):
                self.assert_review(self.qualify(payload), "object")

    def test_each_score_must_be_in_range(self):
        for criterion in CRITERIA:
            for value in (-1, 0, 0.999, 10.001, 11, 10**400):
                with self.subTest(criterion=criterion, value=value):
                    payload = scorecard()
                    payload["scores"][criterion] = value
                    self.assert_review(self.qualify(payload), criterion)

    def test_each_score_must_be_a_number_not_a_boolean(self):
        for criterion in CRITERIA:
            for value in (True, False, None, "8", [], {}):
                with self.subTest(criterion=criterion, value=value):
                    payload = scorecard()
                    payload["scores"][criterion] = value
                    self.assert_review(self.qualify(payload), criterion)

    def test_nonfinite_scores_cannot_escape_into_output(self):
        # Python's JSON decoder accepts these non-standard constants and
        # overflowing exponents, so parsing alone is insufficient.
        for token in ("NaN", "Infinity", "-Infinity", "1e309"):
            with self.subTest(token=token):
                payload = scorecard()
                payload["scores"]["risk"] = "replace-me"
                raw = json.dumps(payload).replace('"replace-me"', token)
                self.create.reset_mock()
                self.create.return_value = model_response(raw)
                self.assert_review(qualifier.qualify_deal(DEAL), "risk")

    def test_range_endpoints_are_valid(self):
        for score, total, verdict in ((1, 10, "NO"), (10, 100, "PASS")):
            with self.subTest(score=score):
                result = self.qualify(scorecard(score))
                self.assertEqual(result["total_score"], total)
                self.assertEqual(result["verdict"], verdict)

    def test_fractional_scores_are_preserved(self):
        result = self.qualify(scorecard(7.25))
        self.assertEqual(result["scores"], dict.fromkeys(CRITERIA, 7.25))
        self.assertEqual(result["total_score"], 72.5)
        self.assertEqual(result["verdict"], "WATCH")

    def test_uses_all_seven_existing_weights(self):
        payload = scorecard()
        payload["scores"] = dict(zip(CRITERIA, (1, 2, 3, 4, 5, 6, 7)))
        result = self.qualify(payload)
        self.assertEqual(result["total_score"], 32.0)
        self.assertEqual(result["verdict"], "NO")

    def test_verdict_boundaries_use_recalculated_total(self):
        for score, total, verdict in (
            (5.99, 59.9, "NO"), (6, 60, "WATCH"),
            (7.99, 79.9, "WATCH"), (8, 80, "PASS"),
        ):
            with self.subTest(score=score):
                result = self.qualify(scorecard(score))
                self.assertEqual(result["total_score"], total)
                self.assertEqual(result["verdict"], verdict)

    def test_rounding_still_precedes_verdict(self):
        result = self.qualify(scorecard(7.996))
        self.assertEqual(result["total_score"], 80.0)
        self.assertEqual(result["verdict"], "PASS")

    def test_metadata_and_analysis_are_preserved(self):
        payload = scorecard()
        payload.update(company="Wrong company", sector="Wrong", stage="Wrong")
        result = self.qualify(payload)
        for key, value in DEAL.items():
            self.assertEqual(result[key], value)
        for key in ("strengths", "concerns", "next_step"):
            self.assertEqual(result[key], payload[key])

    def test_unknown_fields_do_not_affect_scoring(self):
        payload = scorecard()
        payload["scores"]["extra_criterion"] = 1000
        payload["extra_note"] = "For future use."
        result = self.qualify(payload)
        self.assertEqual(result["total_score"], 80.0)
        self.assertEqual(result["verdict"], "PASS")

    def test_markdown_wrapped_json_remains_supported(self):
        for fence in ("```json", "```"):
            with self.subTest(fence=fence):
                raw = f"{fence}\n{json.dumps(scorecard())}\n```"
                self.create.return_value = model_response(raw)
                self.assertEqual(qualifier.qualify_deal(DEAL)["verdict"], "PASS")

    def test_invalid_json_is_retried_then_needs_review(self):
        self.create.return_value = model_response("not JSON")
        self.assert_review(qualifier.qualify_deal(DEAL))

    def test_api_failure_uses_existing_error_result(self):
        self.create.side_effect = RuntimeError("Provider unavailable")
        result = qualifier.qualify_deal(DEAL)
        self.assertEqual(result["verdict"], "ERROR")
        self.assertIsNone(result["total_score"])
        self.assertIn("Provider unavailable", result["concerns"])
        self.assertEqual(self.create.call_count, 1)

    def test_validation_error_is_logged(self):
        messages = []
        payload = scorecard()
        del payload["scores"]["risk"]
        self.assert_review(self.qualify(payload, messages.append), "risk")
        self.assertEqual(len(messages), 2)
        self.assertIn("Retrying Example once", messages[0])
        self.assertIn("NEEDS_REVIEW", messages[1])
        self.assertIn("risk", messages[0])


    def test_valid_response_does_not_retry(self):
        result = self.qualify(scorecard())
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(self.create.call_count, 1)

    def test_targeted_repair_completes_scorecard_without_changing_valid_scores(self):
        initial = scorecard(8)
        del initial["scores"]["risk"]
        self.create.side_effect = [
            model_response(json.dumps(initial)),
            model_response(json.dumps({"scores": {"risk": 6, "team": 1}})),
        ]
        result = qualifier.qualify_deal(DEAL)
        self.assertEqual(result["verdict"], "WATCH")
        self.assertEqual(result["total_score"], 79.0)
        self.assertEqual(result["scores"]["team"], 8)
        self.assertEqual(result["scores"]["risk"], 6)
        self.assertEqual(result["strengths"], initial["strengths"])
        self.assertNotIn("review_reason", result)
        self.assertEqual(self.create.call_count, 2)
        first, second = self.create.call_args_list
        self.assertEqual(len(first.kwargs["messages"]), 1)
        conversation = second.kwargs["messages"]
        self.assertEqual(len(conversation), 3)
        self.assertEqual(conversation[0], first.kwargs["messages"][0])
        self.assertEqual(conversation[1]["role"], "assistant")
        self.assertIn("risk", conversation[2]["content"])
        self.assertIn("preserved unchanged", conversation[2]["content"])

    def test_partial_repair_keeps_original_and_new_valid_scores(self):
        initial = scorecard()
        del initial["scores"]["risk"]
        del initial["scores"]["team"]
        self.create.side_effect = [
            model_response(json.dumps(initial)),
            model_response(json.dumps({"scores": {"team": 7, "risk": True}})),
        ]
        result = qualifier.qualify_deal(DEAL)
        self.assert_review(result, "risk")
        self.assertEqual(len(result["scores"]), 6)
        self.assertEqual(result["scores"]["team"], 7)
        self.assertNotIn("risk", result["scores"])

    def test_repair_failure_preserves_analysis_and_partial_scores(self):
        for failure in (RuntimeError("Provider unavailable"), model_response("not JSON")):
            with self.subTest(failure=failure):
                initial = scorecard()
                del initial["scores"]["risk"]
                self.create.reset_mock()
                self.create.side_effect = [model_response(json.dumps(initial)), failure]
                result = qualifier.qualify_deal(DEAL)
                self.assert_review(result, "risk")
                self.assertEqual(result["scores"], initial["scores"])
                self.assertEqual(result["concerns"], initial["concerns"])

    def test_invalid_json_can_recover_on_second_attempt(self):
        self.create.side_effect = [model_response("not JSON"), model_response(json.dumps(scorecard()))]
        result = qualifier.qualify_deal(DEAL)
        self.assertEqual(result["total_score"], 80.0)
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(self.create.call_count, 2)

    def test_empty_response_is_retried_and_safe(self):
        self.create.return_value = SimpleNamespace(content=[])
        self.assert_review(qualifier.qualify_deal(DEAL), "market_size")

    def test_unknown_nonfinite_fields_are_not_exposed(self):
        payload = scorecard()
        payload["extra"] = float("nan")
        payload["scores"]["extra"] = float("inf")
        result = self.qualify(payload)
        json.dumps(result, allow_nan=False)
        self.assertEqual(set(result["scores"]), set(CRITERIA))

    def test_sdk_automatic_retries_are_disabled(self):
        self.assertEqual(qualifier.client.max_retries, 0)


class PipelineTests(unittest.TestCase):
    def test_invalid_deal_is_recorded_and_next_deal_still_runs(self):
        import app as dashboard

        invalid = scorecard(10)
        del invalid["scores"]["risk"]
        deals = [dict(DEAL, company="Incomplete"), dict(DEAL, company="Valid")]
        with (
            patch.object(dashboard, "state", copy.deepcopy(dashboard.state)),
            patch.object(dashboard, "read_deals", return_value=deals),
            patch("sheets.sheets_writer.get_client") as sheets_client,
            patch.object(qualifier.client.messages, "create") as create,
        ):
            create.side_effect = [
                model_response(json.dumps(invalid)),
                model_response(json.dumps(invalid)),
                model_response(json.dumps(scorecard())),
            ]
            dashboard.run_pipeline()

            # Exercise the real pipeline, qualifier, row conversion, and writer;
            # only the two external services are replaced.
            worksheet = sheets_client.return_value.open.return_value.worksheet.return_value
            rows, output_range = worksheet.update.call_args.args
            self.assertEqual(output_range, "A2:P3")
            self.assertEqual([row[1] for row in rows], ["Incomplete", "Valid"])
            self.assertEqual([row[12] for row in rows], ["NEEDS_REVIEW", "PASS"])
            self.assertEqual(rows[0][4:11], [10] * 6 + [""])
            self.assertEqual(rows[0][11], "")
            self.assertIn("risk", rows[0][14])
            self.assertEqual(rows[1][11], 80.0)
            self.assertEqual(create.call_count, 3)

            with dashboard.app.test_client() as client:
                status = client.get("/status").get_json()
                self.assertEqual(status["status"], "done")
                self.assertEqual(status["progress"], 2)
                self.assertEqual(status["total"], 2)
                self.assertEqual(
                    [r["verdict"] for r in status["results"]], ["NEEDS_REVIEW", "PASS"]
                )
                json.dumps(status, allow_nan=False)
                self.assertIsNone(status["results"][0]["total_score"])
                self.assertEqual(status["results"][0]["scores"], invalid["scores"])
                stream = client.get("/stream").get_data(as_text=True)
                events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")]
                final_state = [event for event in events if event["type"] == "state"][-1]
                self.assertEqual(final_state["results"], status["results"])
                self.assertEqual(client.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
