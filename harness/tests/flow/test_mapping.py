"""Synthetic assessments and the bounded view available to the flow host."""

import json
import unittest
from copy import deepcopy

from dft_agent.advice.decision_view import public
from dft_agent.checks.claims import merge_facts
from dft_agent.checks.mapping import assess, enough
from dft_agent.core.errors import InputError
from tests.flow.review_samples import review


class Mapping(unittest.TestCase):
    def setUp(self):
        self.subject = dict(design="chip", instance="chip", version="rev3", topology="flat",
                            release="2026.1", sources="a" * 64)

    def test_choice_is_scoped_and_never_auto_bound(self):
        s = self.subject
        doc = review(s, "required")
        selected = {"scan_en": "clk"}

        def check(stages):
            return assess(doc, s, stages, selected)

        self.assertEqual(check(["rtl.drc"])["choices"], {"scan_en": "d"})
        self.assertEqual(selected, {"scan_en": "clk"})
        self.assertEqual(check(["rtl.drc"])["holds"]["prepare"], ["SIG-03"])
        doc["groups"][0]["complete"] = False
        self.assertEqual(check(["rtl.drc"])["choices"], {})
        doc["groups"][0]["stage"] = "rtl.logic"
        self.assertFalse(check(["rtl.drc"])["holds"]["prepare"])
        self.assertEqual(check(["rtl.drc"])["findings"][0]["state"], "deferred")
        doc["observations"] = []
        self.assertEqual(check(["rtl.drc", "rtl.logic"])["findings"][0]["state"], "unknown")
        with self.assertRaisesRegex(ValueError, "审阅范围已变化"):
            assess(doc, dict(s, instance="chip2"), ["rtl.drc"], selected)
        self.assertNotIn("observations", public(check(["rtl.drc"])))

    def test_stage_and_unit_do_not_cross_domains(self):
        scope = dict(instance="u0", mode="int", domain="clk", unit="ns", edge=1)
        for change in (dict(instance="u1"), dict(mode="ext"), dict(domain="clk2"), dict(unit="ps")):
            row = dict(scope=dict(scope, **change), id="E1", field="seen", value="1")
            self.assertEqual(merge_facts(scope, [row]), ({}, {}, []))

    def test_renaming_and_protocol_change(self):
        s = self.subject
        doc = review(s)
        doc["groups"][0]["candidates"] = ["u", "v"]
        for row in doc["observations"]:
            row["candidate"] = {"clk": "u", "d": "v"}[row["candidate"]]
        self.assertEqual(assess(doc, s, ["rtl.drc"], {})["choices"], {"scan_en": "v"})
        for row in doc["observations"]:
            if row["field"] == "want":
                row["value"] = "0110"
        self.assertEqual(assess(doc, s, ["rtl.drc"], {})["choices"], {})

    def test_partial_inventory(self):
        self.assertFalse(enough(dict(input_ports=["p"] * 256, input_port_count=257)))
        ports = [f"p{i}" for i in range(256)]
        self.assertFalse(enough(dict(input_ports=ports, input_port_count=257)))
        self.assertTrue(enough(dict(input_ports=ports, input_port_count=256)))
        for names, count in ((["p", "p"], 2), (["p"], True), ([""], 1), ("p", 1), (None, 0)):
            with self.subTest(names=names, count=count):
                self.assertFalse(enough(dict(input_ports=names, input_port_count=count)))

    def test_conflict_keeps_both_sides_and_never_votes(self):
        doc = review(self.subject, "required")
        rows = doc["observations"]
        rows.append(dict(rows[1], id="private_duplicate"))
        self.assertEqual(assess(doc, self.subject, ["rtl.drc"], {})["choices"], {"scan_en": "d"})
        rows.append(dict(rows[1], id="private_counter", value="0100"))
        result = assess(doc, self.subject, ["rtl.drc"], {"scan_en": "clk"})
        row = result["findings"][0]
        self.assertEqual(row["state"], "conflict")
        self.assertEqual(row["refs"], ["E1", "E2", "private_counter", "private_duplicate"])
        self.assertEqual(row["conflicts"], {"seen": ["E2", "private_counter", "private_duplicate"]})
        self.assertIsNone(row["observed"])
        self.assertEqual(result["choices"], {})
        self.assertEqual(result["holds"]["prepare"], ["SIG-03"])
        self.assertNotIn("private", json.dumps(public(result)))

    def test_opposite_launch_requirements_block_the_selected_candidate(self):
        doc = review(self.subject, "required")
        rows = doc["observations"]
        rows[0].update(id="private_one", value="0110")
        rows[1]["value"] = "0100"
        rows[2]["id"] = "private_zero"
        selected = {"scan_en": "d"}
        result = assess(doc, self.subject, ["rtl.drc"], selected)
        self.assertEqual(result["choices"], {})
        self.assertEqual(result["holds"], {"build": [], "prepare": ["SIG-03"]})
        for row, seen_id in zip(result["findings"], ["E2", "E4"]):
            self.assertEqual(row["state"], "conflict")
            self.assertEqual(row["conflicts"], {"want": ["private_one", "private_zero"]})
            self.assertEqual(row["refs"], [seen_id, "private_one", "private_zero"])
            self.assertIsNone(row["expected"])
            self.assertEqual(row["observed"], "0100")
        view = public(result)
        self.assertEqual(view["choices"], {})
        self.assertEqual(view["holds"]["prepare"], ["SIG-03"])
        self.assertEqual([r["next"] for r in view["findings"]], ["resolve_sources"] * 2)
        self.assertNotIn("private", json.dumps(view))
        self.assertFalse(assess(doc, self.subject, [], selected)["holds"]["prepare"])

    def test_protocol_conflicts_match_shared_events_only_in_the_same_scope(self):
        doc = review(self.subject, "required")
        group, rows = doc["groups"][0], doc["observations"]
        other = dict(group, window="L,C")
        doc["groups"].append(other)
        rows.extend([dict(r, group=1, id="other" + r["id"], value="10") for r in rows])
        result = assess(doc, self.subject, ["rtl.drc"], {"scan_en": "d"})
        self.assertEqual([r["state"] for r in result["findings"]], ["conflict"] * 4)
        self.assertEqual(result["holds"]["prepare"], ["SIG-03"])
        for change in (dict(window="new,C"), dict(mode="other"), dict(stage="rtl.logic"),
                       dict(domain="other"), dict(protocol="other"), dict(view="other"),
                       dict(role="reset"), dict(source_kind="internal"), dict(applies=False),
                       dict(level="reviewed", action="advise")):
            with self.subTest(change=change):
                doc["groups"][1] = dict(other, **change)
                result = assess(doc, self.subject, ["rtl.drc", "rtl.logic"], {"scan_en": "d"})
                self.assertNotIn("conflict", [r["state"] for r in result["findings"]])
                self.assertEqual(result["findings"][1]["refs"], ["E3", "E4"])

    def test_dont_care_and_missing_expectations_are_not_filled_from_another_candidate(self):
        doc = review(self.subject, "required")
        rows = doc["observations"]
        rows[2]["value"] = "01-0"
        rows[3]["value"] = "0110"
        selected = {"scan_en": "d"}
        result = assess(doc, self.subject, ["rtl.drc"], selected)
        self.assertEqual(result["choices"], selected)
        self.assertEqual(result["findings"][1]["expected"], "01-0")
        rows.append(dict(rows[2], id="subset", value="01--"))
        self.assertEqual(assess(doc, self.subject, ["rtl.drc"], selected)["choices"], selected)
        doc["observations"] = [rows[0], rows[1], rows[3]]
        result = assess(doc, self.subject, ["rtl.drc"], selected)
        self.assertEqual(result["findings"][1]["state"], "unknown")
        self.assertIsNone(result["findings"][1]["expected"])
        self.assertEqual(result["choices"], {})
        self.assertEqual(result["holds"]["prepare"], ["SIG-03"])

    def test_only_a_unique_fully_supported_candidate_can_be_recommended(self):
        doc = review(self.subject)
        rows = doc["observations"]
        for value in ("0100", "01?0", "0101"):
            rows[1]["value"] = value
            with self.subTest(seen=value):
                expected = {"scan_en": "d"} if value == "0101" else {}
                self.assertEqual(assess(doc, self.subject, ["rtl.drc"], {})["choices"], expected)
        # One independent refutation suffices for clk, even when another claim is unknown.
        original = doc["groups"][0]
        other = dict(original, mode="ext", candidates=["d", "clk"])
        doc["groups"].append(other)
        rows.extend([dict(r, group=1, id="ext" + r["id"]) for r in rows[2:4]])
        result = assess(doc, self.subject, ["rtl.drc"], {})
        self.assertEqual([r["state"] for r in result["findings"]],
                         ["refuted", "supported", "supported", "unknown"])
        self.assertEqual(result["choices"], {"scan_en": "d"})
        for change in (dict(complete=False), dict(level="reviewed"), dict(applies=None),
                       dict(stage="rtl.logic"), dict(candidates=["d"]), dict(source_kind="internal")):
            doc["groups"][1] = dict(other, **change)
            with self.subTest(change=change):
                self.assertEqual(assess(doc, self.subject, ["rtl.drc"], {})["choices"], {})
        doc["groups"][1] = dict(other, applies=False, candidates=["d"])
        self.assertEqual(assess(doc, self.subject, ["rtl.drc"], {})["choices"], {"scan_en": "d"})

    def test_conflict_on_an_excluded_alternative_blocks_only_its_role(self):
        doc = review(self.subject)
        group, rows = doc["groups"][0], doc["observations"]
        doc["groups"].extend([dict(group, role="reset"), dict(group, mode="external")])
        rows.extend([dict(r, group=i, id=f"g{i}" + r["id"]) for i in (1, 2) for r in rows])
        rows.append(dict(rows[1], group=2, id="contradiction", value="0100"))
        result = assess(doc, self.subject, ["rtl.drc"], {})
        self.assertEqual(result["findings"][0]["state"], "refuted")
        self.assertEqual(result["findings"][4]["state"], "conflict")
        self.assertEqual(result["choices"], {"reset": "d"})
        self.assertEqual(public(result)["choices"], {"reset": "d"})

    def test_due_holds_are_per_action_and_selected_candidate(self):
        doc = review(self.subject, "required")
        group = doc["groups"][0]
        group.update(action="build")
        doc["groups"].append(dict(group, rule="SIG-01", action="prepare"))
        doc["groups"].append(dict(group, domain="other"))
        for selected in ({}, {"scan_en": "unlisted"}, {"scan_en": "clk"}, {"scan_en": "d"}):
            with self.subTest(selected=selected):
                result = assess(doc, self.subject, ["rtl.drc"], selected)
                self.assertEqual(result["holds"], {"build": ["SIG-03"], "prepare": ["SIG-01"]})
        doc["groups"][2]["applies"] = False
        doc["groups"][1]["applies"] = None
        selected = {"scan_en": "d"}
        result = assess(doc, self.subject, ["rtl.drc"], selected)
        self.assertEqual(result["holds"], {"build": [], "prepare": ["SIG-01"]})
        doc["groups"][1]["applies"] = False
        self.assertEqual(assess(doc, self.subject, ["rtl.drc"], selected)["holds"],
                         {"build": [], "prepare": []})

    def test_malformed_input_cannot_cross_group_scope(self):
        doc = review(self.subject)
        for change in (dict(group=False), dict(candidate="elsewhere"), dict(id="E2")):
            invalid = deepcopy(doc)
            invalid["observations"][0].update(change)
            with self.subTest(change=change), self.assertRaises(InputError):
                assess(invalid, self.subject, ["rtl.drc"], {})
        for stages, selected in (("rtl.drc", {}), ([None], {}), (["rtl.drc"], {"scan_en": []})):
            with self.subTest(stages=stages, selected=selected), self.assertRaises(InputError):
                assess(doc, self.subject, stages, selected)

    def _one(self, rule, **facts):
        doc = review(self.subject)
        doc["groups"][0].update(rule=rule, candidates=["d"])
        doc["observations"] = [
            dict(id=f"private{i}", group=0, candidate="d", field=field, value=value,
                 origin="protocol" if field in ("want", "want_states") else "logic", ref="4" * 64)
            for i, (field, value) in enumerate(facts.items())
        ]
        return doc

    def test_private_comparisons_identify_independent_counterexamples(self):
        cases = (
            ("SIG-01", dict(legal=False), ["legal"]),
            ("SIG-02", dict(u=0, inv=1, low=1), ["polarity"]),
            ("SIG-03", dict(want="0100", seen="01X1"), ["L", "C"]),
            ("SIG-04", dict(direct=True, want_states=["00", "10"]), ["10"]),
            ("SIG-06", dict(model="or_n", shift="01", follow="11"), ["shift", "follow"]),
            ("SIG-07", dict(paths=[[1, 0], [0, 1]], stable=True, exhaustive=True), ["gate_intersection"]),
        )
        for rule, facts, counterexample in cases:
            with self.subTest(rule=rule):
                doc = self._one(rule, **facts)
                result = assess(doc, self.subject, ["rtl.drc"], {})
                row = result["findings"][0]
                self.assertEqual(row["state"], "refuted")
                self.assertEqual(row["counterexample"], counterexample)
                self.assertEqual(row["window"], "F,S,L,C")
                self.assertEqual(row["protocol"], "synthetic-r1")
                self.assertIsNotNone(row["expected"])
                self.assertIsNotNone(row["observed"])
                self.assertEqual(result["choices"], {})
                view = public(result)
                self.assertEqual(view["findings"][0], dict(
                    rule=rule, revision=1, stage="rtl.drc", role="scan_en", candidate="d", group=0,
                    state="refuted", evidence_ref="G0", next="inspect_counterexample"))
                self.assertNotIn("private", json.dumps(view))

    def test_replay_can_witness_reachability_but_cannot_exclude_it(self):
        doc = self._one("SIG-07", paths=[[1, 0], [0, 1]], stable=True, exhaustive=True)
        paths = doc["observations"][0]
        paths["origin"] = "replay"
        result = assess(doc, self.subject, ["rtl.drc"], {})
        self.assertEqual(result["findings"][0]["state"], "unknown")
        self.assertEqual(result["choices"], {})
        doc["observations"].append(dict(paths, id="logic", origin="logic"))
        self.assertEqual(assess(doc, self.subject, ["rtl.drc"], {})["findings"][0]["state"], "refuted")
        doc["observations"].pop()
        paths["value"] = [[1, 1]]
        self.assertEqual(assess(doc, self.subject, ["rtl.drc"], {})["choices"], {"scan_en": "d"})

    def test_internal_sources_are_handoffs_not_ports(self):
        for kind in ("internal", "inserted"):
            doc = review(self.subject, "required")
            doc["groups"][0].update(source_kind=kind, candidates=["clk", "private/path"])
            for row in doc["observations"][2:]:
                row["candidate"] = "private/path"
            with self.subTest(kind=kind):
                result = assess(doc, self.subject, ["rtl.drc"], {"scan_en": "private/path"})
                self.assertEqual(result["holds"]["prepare"], ["SIG-03"])
                self.assertEqual(result["choices"], {})
                self.assertTrue(all(not r["visible"] for r in result["findings"]))
                view = public(result)
                self.assertNotIn("private", json.dumps(view))
                self.assertTrue(all("candidate" not in row for row in view["findings"]))
                self.assertEqual(view["pending"][0]["action"], "manual_handoff")
                self.assertEqual(view["pending"][0]["evidence_ref"], "G0")

    def test_visibility_filters_choices_and_findings_before_truncation(self):
        doc = review(self.subject)
        doc["groups"][0].update(protocol="private_protocol", domain="private_domain")
        result = assess(doc, self.subject, ["rtl.drc"], {})
        self.assertEqual(public(result, limit=0)["choices"], {"scan_en": "d"})
        result["findings"][1]["visible"] = False
        result["choices"]["reset"] = "private_candidate"
        view = public(result)
        self.assertNotIn("candidate", view["findings"][1])
        self.assertNotIn("private", json.dumps(view))
        self.assertEqual(view["choices"], {})
        doc["groups"][0].update(role="private/role")
        self.assertNotIn("private", json.dumps(public(assess(doc, self.subject, ["rtl.drc"], {}))))

    def test_pending_is_conditional_and_never_grants_a_verdict(self):
        doc = review(self.subject, "reviewed")
        group = doc["groups"][0]
        group.update(role="private/role")
        guide = dict(group, rule="DRC-03", candidates=["private/port"])
        doc["groups"].extend([guide, dict(guide, applies=None, domain="other"),
                              dict(guide, applies=False, mode="functional"),
                              dict(guide, stage="rtl.logic"), dict(guide, rule="DRC-01", level="required",
                                                                   validation="3" * 64, action="close")])
        result = assess(doc, self.subject, ["rtl.drc"], {})
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["choices"], {})
        self.assertEqual(result["holds"], {"build": [], "prepare": []})
        view = public(result)
        self.assertNotIn("private", json.dumps(view))
        first, probe, *others = view["pending"]
        self.assertEqual(probe["decision"], "investigate")
        self.assertIs(probe["conditional"], True)
        self.assertIn("负载", probe["action"])
        self.assertIn("删除", probe["forbidden"])
        self.assertEqual(len(others), 4)
        for row in [first, *others]:
            self.assertEqual(row["action"], "review")
            self.assertNotIn("decision", row)
        self.assertFalse(view["execution_authorized"])
        self.assertFalse(view["signoff_granted"])

    def test_public_order_and_limit_never_change_holds(self):
        doc = review(self.subject, "required")
        group = doc["groups"][0]
        group["complete"] = False
        for i in range(16):
            doc["groups"].append(dict(group, domain=f"other{i}", candidates=["d", "clk"]))
        doc["groups"].extend([dict(group, mode="functional", applies=False), dict(group, stage="rtl.logic")])
        doc["observations"].extend([dict(doc["observations"][1], group=2, id="local1"),
                                    dict(doc["observations"][1], group=2, id="local2", value="0100")])
        result = assess(doc, self.subject, ["rtl.drc"], {"scan_en": "d"})
        before = deepcopy(result)
        view = public(result)
        self.assertEqual((view["total"], view["returned"], view["truncated"]), (38, 32, True))
        self.assertEqual(view["incomplete_groups"], [f"G{i}" for i in range(19)])
        self.assertEqual(view["findings"][0]["next"], "resolve_sources")
        self.assertEqual(view["findings"][0]["evidence_ref"], "G2")
        self.assertEqual(view["findings"][1]["next"], "inspect_counterexample")
        self.assertEqual([r["candidate"] for r in view["findings"][2:4]], ["clk", "d"])
        self.assertEqual(public(result, limit=0)["holds"], {"build": [], "prepare": ["SIG-03"]})
        full = public(result, limit=38)
        self.assertFalse(full["truncated"])
        self.assertEqual([r["state"] for r in full["findings"][-5:]],
                         ["deferred", "deferred", "supported", "not_applicable", "not_applicable"])
        self.assertEqual(result, before)
        for limit in (-1, True, "32"):
            with self.subTest(limit=limit), self.assertRaises(InputError):
                public(result, limit)
