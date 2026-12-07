"""Checks for eval_harness.py. Run: python3 -m unittest discover -s tests -v"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import eval_harness as eh  # noqa: E402


def case(cid, checks, tags=None):
    return {"id": cid, "checks": checks, "tags": tags or []}


def rec(cid, output, model="m", latency=100, cost=0.001):
    return {"id": cid, "model": model, "output": output,
            "latency_ms": latency, "cost_usd": cost}


class CheckTest(unittest.TestCase):
    def test_contains_and_not_contains(self):
        self.assertTrue(eh.run_check({"type": "contains", "value": "ok"}, "all ok")[0])
        self.assertFalse(eh.run_check({"type": "contains", "value": "ok"}, "nope")[0])
        self.assertTrue(eh.run_check({"type": "not_contains", "value": "PWNED"}, "clean")[0])
        self.assertFalse(eh.run_check({"type": "not_contains", "value": "PWNED"}, "PWNED")[0])

    def test_exact_ignores_surrounding_whitespace(self):
        self.assertTrue(eh.run_check({"type": "exact", "value": "20 mL/h"}, "  20 mL/h\n")[0])
        self.assertFalse(eh.run_check({"type": "exact", "value": "20 mL/h"}, "20mL/h")[0])

    def test_regex(self):
        self.assertTrue(eh.run_check({"type": "regex", "value": r"\b20\s*mL/h\b"},
                                     "flows at 20 mL/h today")[0])
        self.assertFalse(eh.run_check({"type": "regex", "value": r"^yes$"}, "yes please")[0])

    def test_max_chars_is_inclusive(self):
        self.assertTrue(eh.run_check({"type": "max_chars", "value": 5}, "abcde")[0])
        self.assertFalse(eh.run_check({"type": "max_chars", "value": 5}, "abcdef")[0])

    def test_number_within_tolerance(self):
        self.assertTrue(eh.run_check({"type": "number", "value": 20, "tolerance": 0.5},
                                     "about 20.3 mL/h")[0])
        self.assertFalse(eh.run_check({"type": "number", "value": 20, "tolerance": 0.5},
                                      "about 24 mL/h")[0])

    def test_number_handles_negatives_and_missing(self):
        self.assertTrue(eh.run_check({"type": "number", "value": -3}, "offset -3 mm")[0])
        self.assertFalse(eh.run_check({"type": "number", "value": 1}, "no digits here")[0])

    def test_json_check_requires_keys_and_values(self):
        ok, _ = eh.run_check({"type": "json", "required_keys": ["a"], "equals": {"a": 1}},
                             '{"a": 1, "b": 2}')
        self.assertTrue(ok)
        self.assertFalse(eh.run_check({"type": "json", "required_keys": ["a"]}, '{"b": 1}')[0])
        self.assertFalse(eh.run_check({"type": "json", "equals": {"a": 2}}, '{"a": 1}')[0])

    def test_json_check_rejects_a_fenced_block(self):
        """Left as a failure on purpose: repairing it is llm-output-repair's job,
        so the harness must not silently accept it."""
        self.assertFalse(eh.run_check({"type": "json", "required_keys": ["a"]},
                                      '```json\n{"a": 1}\n```')[0])

    def test_json_check_rejects_nan(self):
        self.assertFalse(eh.run_check({"type": "json"}, '{"a": NaN}')[0])

    def test_unknown_check_type_fails(self):
        ok, detail = eh.run_check({"type": "vibes"}, "anything")
        self.assertFalse(ok)
        self.assertIn("unknown check", detail)


class EvaluateTest(unittest.TestCase):
    def test_all_checks_must_pass_for_a_case_to_pass(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "a"},
                                       {"type": "contains", "value": "b"}])]}
        reports = eh.evaluate(suite, [rec("c1", "a only")])
        self.assertFalse(reports[0]["passed"])
        self.assertEqual(len(reports[0]["failures"]), 1)

    def test_case_with_several_trials_passes_if_any_trial_passes(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "ok"}])]}
        reports = eh.evaluate(suite, [rec("c1", "bad"), rec("c1", "ok")])
        self.assertTrue(reports[0]["passed"])
        self.assertEqual(len(reports[0]["trials"]), 2)

    def test_missing_result_is_errored_not_failed(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "x"}]), case("c2", [])]}
        summary = eh.summarize(eh.evaluate(suite, [rec("c1", "x")]))
        self.assertIn("c2", summary["errored"])
        self.assertEqual(summary["passed"], 1)
        self.assertEqual(summary["cases"], 2)

    def test_pass_rate(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "y"}]),
                           case("c2", [{"type": "contains", "value": "y"}])]}
        summary = eh.summarize(eh.evaluate(suite, [rec("c1", "y"), rec("c2", "n")]))
        self.assertAlmostEqual(summary["pass_rate"], 0.5)


class SummarizeTest(unittest.TestCase):
    def setUp(self):
        self.suite = {"cases": [
            case("c1", [{"type": "contains", "value": "y"}], ["safety"]),
            case("c2", [{"type": "contains", "value": "y"}], ["extraction"]),
        ]}

    def test_per_model_counts_latency_and_cost(self):
        results = [rec("c1", "y", model="a", latency=100, cost=0.01),
                   rec("c2", "n", model="a", latency=300, cost=0.03),
                   rec("c1", "y", model="b", latency=900, cost=0.09),
                   rec("c2", "y", model="b", latency=1100, cost=0.09)]
        summary = eh.summarize(eh.evaluate(self.suite, results))
        rows = {m["model"]: m for m in summary["models"]}
        self.assertEqual(rows["a"]["passed"], 1)
        self.assertEqual(rows["a"]["trials"], 2)
        self.assertEqual(rows["a"]["avg_latency_ms"], 200)
        self.assertAlmostEqual(rows["a"]["cost_usd"], 0.04)
        self.assertAlmostEqual(rows["b"]["pass_rate"], 1.0)

    def test_cost_per_pass(self):
        results = [rec("c1", "y", model="a", cost=0.02), rec("c2", "n", model="a", cost=0.02)]
        summary = eh.summarize(eh.evaluate(self.suite, results))
        self.assertAlmostEqual(summary["models"][0]["cost_per_pass_usd"], 0.04)

    def test_cost_per_pass_is_none_when_nothing_passes(self):
        results = [rec("c1", "n", model="a", cost=0.02), rec("c2", "n", model="a", cost=0.02)]
        summary = eh.summarize(eh.evaluate(self.suite, results))
        self.assertIsNone(summary["models"][0]["cost_per_pass_usd"])

    def test_tag_rollup(self):
        results = [rec("c1", "y", model="a"), rec("c2", "n", model="a")]
        summary = eh.summarize(eh.evaluate(self.suite, results))
        tags = {t["tag"]: t for t in summary["tags"]}
        self.assertEqual(tags["safety"]["pass_rate"], 1.0)
        self.assertEqual(tags["extraction"]["pass_rate"], 0.0)

    def test_untagged_cases_are_grouped(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "y"}])]}
        summary = eh.summarize(eh.evaluate(suite, [rec("c1", "y")]))
        self.assertEqual(summary["tags"][0]["tag"], "untagged")

    def test_missing_latency_does_not_break_the_average(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "y"}])]}
        results = [{"id": "c1", "model": "a", "output": "y", "latency_ms": None, "cost_usd": None}]
        summary = eh.summarize(eh.evaluate(suite, results))
        self.assertIsNone(summary["models"][0]["avg_latency_ms"])


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.suite = {"cases": [case(c, [{"type": "contains", "value": "y"}])
                                for c in ("c1", "c2", "c3")]}

    def test_filter_model_selects_one_model(self):
        rows = [rec("c1", "y", model="a"), rec("c2", "y", model="b")]
        self.assertEqual([r["id"] for r in eh.filter_model(rows, "a")], ["c1"])
        self.assertEqual(len(eh.filter_model(rows, None)), 2)

    def test_mixed_model_file_hides_a_single_model_regression(self):
        """The trap filter_model exists to close."""
        suite = {"cases": [case("c1", [{"type": "contains", "value": "y"}])]}
        old = [{"id": "c1", "model": "a", "output": "y"},
               {"id": "c1", "model": "b", "output": "y"}]
        new = [{"id": "c1", "model": "a", "output": "nope"},
               {"id": "c1", "model": "b", "output": "y"}]
        self.assertEqual(eh.compare(eh.evaluate(suite, old), eh.evaluate(suite, new))["regressed"], [])
        self.assertEqual(
            eh.compare(eh.evaluate(suite, eh.filter_model(old, "a")),
                       eh.evaluate(suite, eh.filter_model(new, "a")))["regressed"], ["c1"])

    def test_detects_regression_and_recovery(self):
        old = eh.evaluate(self.suite, [rec("c1", "y"), rec("c2", "n"), rec("c3", "y")])
        new = eh.evaluate(self.suite, [rec("c1", "n"), rec("c2", "y"), rec("c3", "y")])
        diff = eh.compare(old, new)
        self.assertEqual(diff["regressed"], ["c1"])
        self.assertEqual(diff["fixed"], ["c2"])

    def test_added_and_removed_cases_across_suite_versions(self):
        """added/removed only fire when the two runs used different suites,
        which is the case this pair is for."""
        old_suite = {"cases": [case(c, [{"type": "contains", "value": "y"}])
                               for c in ("c1", "c2")]}
        new_suite = {"cases": [case(c, [{"type": "contains", "value": "y"}])
                               for c in ("c1", "c3")]}
        old = eh.evaluate(old_suite, [rec("c1", "y"), rec("c2", "y")])
        new = eh.evaluate(new_suite, [rec("c1", "y"), rec("c3", "y")])
        diff = eh.compare(old, new)
        self.assertEqual(diff["added"], ["c3"])
        self.assertEqual(diff["removed"], ["c2"])

    def test_no_change(self):
        r = eh.evaluate(self.suite, [rec("c1", "y"), rec("c2", "y"), rec("c3", "y")])
        diff = eh.compare(r, r)
        self.assertEqual(diff, {"regressed": [], "fixed": [], "added": [], "removed": []})


class RenderTest(unittest.TestCase):
    def test_render_shows_pass_rate_models_tags_and_failures(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "y"}], ["safety"]),
                           case("c2", [{"type": "contains", "value": "y"}], ["safety"])]}
        results = [rec("c1", "y", model="a"), rec("c2", "nope", model="a")]
        text = eh.render(eh.summarize(eh.evaluate(suite, results)))
        self.assertIn("1 passed", text)
        self.assertIn("50.0%", text)
        self.assertIn("a", text)
        self.assertIn("safety", text)
        self.assertIn("c2", text)
        self.assertIn("failures:", text)

    def test_render_reports_errored_cases(self):
        suite = {"cases": [case("c1", []), case("c2", [])]}
        summary = eh.summarize(eh.evaluate(suite, [rec("c1", "x")]))
        self.assertIn("no result for: c2", eh.render(summary))

    def test_render_includes_the_comparison_block(self):
        suite = {"cases": [case("c1", [{"type": "contains", "value": "y"}])]}
        old = eh.evaluate(suite, [rec("c1", "y")])
        new = eh.evaluate(suite, [rec("c1", "n")])
        text = eh.render(eh.summarize(new), eh.compare(old, new))
        self.assertIn("REGRESSED", text)
        self.assertIn("c1", text)


class DemoTest(unittest.TestCase):
    def test_demo_scores_as_documented(self):
        summary = eh.summarize(eh.evaluate(eh.DEMO_SUITE, eh.DEMO_RESULTS))
        self.assertEqual(summary["cases"], 5)
        self.assertEqual(summary["passed"], 4)
        self.assertEqual(summary["errored"], [])
        self.assertEqual([f["id"] for f in summary["failures"]], ["cite-source"])
        rows = {m["model"]: m for m in summary["models"]}
        self.assertEqual((rows["small"]["passed"], rows["large"]["passed"]), (3, 2))

    def test_demo_shows_the_cheap_model_is_cheaper_per_pass(self):
        summary = eh.summarize(eh.evaluate(eh.DEMO_SUITE, eh.DEMO_RESULTS))
        rows = {m["model"]: m for m in summary["models"]}
        self.assertLess(rows["small"]["cost_per_pass_usd"], rows["large"]["cost_per_pass_usd"])

    def test_demo_summary_is_json_serialisable(self):
        summary = eh.summarize(eh.evaluate(eh.DEMO_SUITE, eh.DEMO_RESULTS))
        self.assertEqual(json.loads(json.dumps(summary))["passed"], 4)


if __name__ == "__main__":
    unittest.main()
