"""Synthetic outcomes only. No models, project data or EDA executions."""

import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.advice.rule_evaluation import score
from dft_agent.cli import main as agent


def batch():
    common = dict(case="x", family="soc-1", model="local-v1", input="1"*64,
                  controls="2"*64, required="run", verified=True,
                  ran=False, correct=False, false_pass=False, overblock=False,
                  seconds=2, tokens=100, human=0, mapping=None, script=None,
                  localized=None, rechecked=None, review="4"*64)
    rows = [dict(common, arm=k, knowledge=None if k == "base" else "3"*64)
            for k in ("base", "cards", "rules")]
    return dict(schema=1, development=["dev-1"], heldout={"x": "soc-1"}, rows=rows)


class RuleEvaluation(unittest.TestCase):
    def test_denominator_and_holdout_isolation(self):
        b = batch()
        rows = b["rows"]
        self.assertEqual(score(b)["base"]["not_run"], 1)
        self.assertFalse(score(b)["gain"])
        rows[2].update(ran=True, correct=True, script=True)
        self.assertTrue(score(b)["gain"])
        rows[2]["false_pass"] = True
        self.assertFalse(score(b)["gain"])
        self.assertEqual(score(b)["rules"]["correct"], 0)
        with self.assertRaises(ValueError):
            score(dict(b, development=["soc-1"]))
        with self.assertRaises(ValueError):
            score(dict(b, rows=rows[:2]))

    def test_empty_development_list_still_requires_explicit_registration(self):
        b = batch()
        b["development"] = []
        self.assertEqual(score(b)["rules"]["total"], 1)
        del b["development"]
        with self.assertRaises(ValueError):
            score(b)

    def test_scoring_by_case_including_unexecuted_diagnoses(self):
        b = batch()
        b["heldout"]["y"] = "soc-1"
        base, cards, rules = b["rows"]
        diagnoses = [dict(r, case="y", required="diagnose", input="5"*64) for r in b["rows"]]
        base.update(correct=True, script=True, rechecked=True, localized=False)
        cards.update(ran=True, correct=True, script=True, mapping=True, rechecked=False)
        rules.update(ran=True, correct=True, script=True, mapping=True, rechecked=True,
                     localized=True, seconds=3, tokens=101, human=1)
        diagnoses[0].update(correct=True, mapping=True, localized=True)
        diagnoses[1].update(overblock=True, localized=False)
        diagnoses[2].update(correct=True, overblock=True, rechecked=True, mapping=False,
                            seconds=1, tokens=99)
        b["rows"] = [diagnoses[1], rules, base, diagnoses[2], diagnoses[0], cards]
        result = score(b)
        self.assertFalse(result["gain"])
        self.assertEqual(result["paired"], dict(base=dict(wins=1, losses=1),
                                                 cards=dict(wins=0, losses=0)))
        self.assertEqual(result["base"]["not_run"], 2)
        self.assertEqual(result["base"]["correct"], 1)
        self.assertEqual(result["base"]["script"], dict(scored=1, missing=1, success=0))
        stats = result["rules"]
        self.assertEqual([stats[k] for k in ("total", "correct", "not_run", "overblock", "false_pass")],
                         [2, 1, 1, 1, 0])
        self.assertEqual([stats[k] for k in ("seconds", "tokens", "human")], [4, 200, 1])
        self.assertEqual(stats["script"], dict(scored=1, missing=1, success=1))
        self.assertEqual(stats["rechecked"], dict(scored=2, missing=0, success=1))
        self.assertEqual(stats["detail_not_run"], dict(mapping=1, script=0, localized=0, rechecked=1))
        metrics = result["paired_metrics"]
        self.assertEqual(metrics["base"]["mapping"],
                         dict(scored=1, missing=1, rules_not_run=1, baseline_not_run=1, wins=0, losses=1))
        self.assertEqual(metrics["base"]["script"],
                         dict(scored=1, missing=1, rules_not_run=0, baseline_not_run=1, wins=1, losses=0))
        self.assertEqual(metrics["base"]["seconds"],
                         dict(scored=2, missing=0, rules_not_run=1, baseline_not_run=2, wins=1, losses=1))
        self.assertEqual(metrics["base"]["overblock"]["losses"], 1)
        self.assertEqual(metrics["base"]["human"]["losses"], 1)
        self.assertEqual(metrics["cards"]["localized"]["scored"], 0)
        self.assertEqual(metrics["cards"]["localized"]["missing"], 2)

    def test_gain_requires_beating_both_controls_without_safety_regression(self):
        for key in ("false_pass", "overblock"):
            with self.subTest(key=key):
                b = batch()
                b["heldout"]["y"] = "soc-1"
                rows = b["rows"]
                rows.extend([dict(r, case="y", input="5"*64) for r in rows])
                rows[2].update(ran=True, correct=True)
                rows[5][key] = True
                rows[3][key] = True
                res = score(b)
                self.assertEqual(res["rules"]["correct"], 1)
                self.assertEqual(res["rules"][key], 1)
                self.assertFalse(res["gain"])
                rows[4][key] = True
                self.assertTrue(score(b)["gain"])
                rows[1].update(ran=True, correct=True)
                self.assertFalse(score(b)["gain"])

    def test_reject_invalid_or_incomplete_registry_and_rows(self):
        b = batch()
        for change in (
            dict(schema=True), dict(extra=True), dict(development="soc-1"),
            dict(development=[[]]), dict(development=["dev", "Dev"]), dict(development=["SOC-1"]),
            dict(heldout=[]), dict(heldout={}, rows=[]), dict(heldout={"x": []}),
            dict(heldout={"x": "soc-1", "y": "soc-1"}), dict(rows=None),
            dict(rows=[b["rows"][0]] + b["rows"][:2]),
            dict(rows=b["rows"] + [b["rows"][0]]), dict(rows=[None] + b["rows"][1:]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                score(dict(b, **change))

    def test_reject_invalid_review_markers_conditions_and_types(self):
        for key, value in (
            ("unknown", 0), ("case", []), ("case", "other"), ("arm", []), ("arm", "plain"),
            ("family", "other"), ("model", []), ("model", "different"), ("review", ""),
            ("verified", 1), ("verified", False), ("input", "0"*64), ("controls", "5"*64),
            ("knowledge", "6"*64), ("required", "diagnose"), ("ran", 1), ("correct", None),
            ("false_pass", 0), ("overblock", 0), ("mapping", 1), ("localized", "yes"),
            ("rechecked", 0), ("script", []), ("seconds", -1), ("tokens", 0.5), ("human", True),
        ):
            b = batch()
            b["rows"][2][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                score(b)
        b = batch()
        b["rows"][0]["knowledge"] = "3"*64
        with self.assertRaises(ValueError):
            score(b)
        for key, value in (("input", ""), ("controls", None), ("model", ""), ("model", 0),
                           ("model", "model\nv1"), ("model", " "),
                           ("knowledge", "bad"), ("required", "skip")):
            b = batch()
            for row in b["rows"]:
                if key != "knowledge" or row["arm"] != "base":
                    row[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                score(b)

    def test_reject_bad_identifiers_and_renamed_development_case(self):
        for case, family in (("", "soc-1"), ("renamed", "dev-1"), ("x", "dev-1 "),
                             ("x", ""), ("x", True), ("x", "soc\n1")):
            b = batch()
            b["heldout"] = {case: family}
            for r in b["rows"]:
                r.update(case=case, family=family)
            with self.subTest(case=case, family=family), self.assertRaises(ValueError):
                score(b)

    def test_different_model_in_second_triple(self):
        b = batch()
        b["heldout"]["y"] = "soc-2"
        b["rows"] += [dict(r, case="y", family="soc-2", input="5"*64, model="other-v1")
                      for r in b["rows"]]
        with self.assertRaises(ValueError):
            score(b)


class RuleResultsCLI(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "results.json"
        self.parser = agent.parser()

    def run_cli(self, *options):
        args = ["benchmark", "--rule-results", str(self.path), *options]
        return agent.run(self.parser.parse_args(args))

    def test_local_strict_json_with_size_limit_and_only_aggregate_output(self):
        data = json.dumps(batch())
        self.path.write_text(data + " " * (8*2**20 - len(data)))
        result = self.run_cli()
        self.assertEqual(result["cards"]["tokens"], 100)
        self.assertFalse(result["gain"])
        self.assertNotIn("soc-1", str(result))
        self.assertNotIn("4"*64, str(result))
        with self.path.open("a") as stream:
            stream.write(" ")
        with self.assertRaises(ValueError):
            self.run_cli()
        self.path.write_text('{"schema": 1, ' + data[1:])
        with self.assertRaises(ValueError):
            self.run_cli()

    def test_conflicting_arguments_rejected_before_reading(self):
        for args in (["--send"], ["--preview-sha256", ""], ["--preview-sha256", "1"*64],
                     ["--disclosure", "secret"], ["--answers", "answers"], ["--ratings", "reviews"],
                     ["--cases", "cases"]):
            with self.subTest(options=args), self.assertRaises(ValueError):
                self.run_cli(*args)
