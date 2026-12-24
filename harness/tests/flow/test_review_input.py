"""Exercise the site review boundary with synthetic records and advisory cases."""

import re
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from dft_agent.advice.investigations import GUIDANCE, probe
from dft_agent.checks.review_input import GUIDES, load_review, validate
from dft_agent.core.errors import InputError
from tests.flow.review_samples import review, save


class ReviewInput(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "review.json"
        self.subject = dict(design="chip", instance="chip", version="rev3", topology="flat",
                            release="2026.1", sources="a" * 64)

    def test_trust_is_external(self):
        item = review(self.subject)
        pin = save(self.path, item)
        self.assertEqual(load_review(self.path, pin), item)
        item["groups"][0]["level"] = "required"
        save(self.path, item)
        with self.assertRaises(InputError):
            load_review(self.path, pin)
        for field, val in (("revision", True), ("level", "candidate"), ("rule", "SIG-05")):
            item = review(self.subject, "required")
            item["groups"][0][field] = val
            with self.assertRaises(InputError):
                load_review(self.path, save(self.path, item))
        item = review(self.subject)
        item["observations"][0]["origin"] = "book"
        with self.assertRaises(InputError):
            load_review(self.path, save(self.path, item))

    def test_pin_covers_exact_bytes_of_one_regular_file(self):
        item = review(self.subject)
        pin = save(self.path, item)
        link = self.path.with_name("alias")
        link.symlink_to(self.path)
        for path, digest in ((link, pin), (None, pin), (self.path, None), (self.path, [])):
            with self.subTest(path=path, digest=digest), self.assertRaises(InputError):
                load_review(path, digest)
        raw = self.path.read_bytes() + b"\n"
        self.path.write_bytes(raw)
        with self.assertRaises(InputError):
            load_review(self.path, pin)
        self.assertEqual(load_review(self.path, sha256(raw).hexdigest()), item)
        oversized = raw + b" " * 2**20
        self.path.write_bytes(oversized)
        with self.assertRaises(InputError):
            load_review(self.path, sha256(oversized).hexdigest())

    def test_invalid_input_does_not_disclose_file_contents_or_path(self):
        for raw in (b'{"private":1,"private":2}', b"private\xff", b"[" * 1500, b'{"private":'):
            self.path.write_bytes(raw)
            with self.subTest(size=len(raw)), self.assertRaises(InputError) as error:
                load_review(self.path, sha256(raw).hexdigest())
            self.assertNotIn("private", str(error.exception))
        with self.assertRaises(InputError) as error:
            load_review(self.path.with_name("private"), "a" * 64)
        self.assertNotIn("private", str(error.exception))

    def test_exact_fields_and_types(self):
        item = review(self.subject)
        for part in (item, item["subject"], item["groups"][0], item["observations"][0]):
            part["extra"] = True
            with self.assertRaises(InputError):
                validate(item)
            del part["extra"]
            for key in list(part):
                value = part.pop(key)
                with self.subTest(missing=key), self.assertRaises(InputError):
                    validate(item)
                part[key] = {}
                with self.subTest(malformed=key), self.assertRaises(InputError):
                    validate(item)
                part[key] = value
        for doc in (None, [], dict(item, schema=True), dict(item, groups=[[]]),
                    dict(item, observations=[None]), dict(item, subject=dict(self.subject, sources="a"))):
            with self.assertRaises(InputError):
                validate(doc)

    def test_invalid_scope_and_candidates(self):
        for name in ("", "/absolute", "a/./b", "a/..", "a//b", "a/", "*", "a b", "a\n", "x" * 129):
            with self.subTest(name=name), self.assertRaises(InputError):
                validate(review(dict(self.subject, instance=name)))
        for change in (dict(stage=".."), dict(domain="a b"), dict(complete=1), dict(applies=0),
                       dict(source_kind="candidate"), dict(candidates=[]), dict(candidates=["clk", "clk"]),
                       dict(candidates=["../x"]), dict(candidates=[[]]),
                       dict(candidates=list(map(str, range(65))))):
            item = review(self.subject)
            item["observations"] = []
            item["groups"][0].update(change)
            with self.subTest(change=change), self.assertRaises(InputError):
                validate(item)

    def test_group_identity_excludes_permissions_candidates_and_flags(self):
        item = review(dict(self.subject, instance="chip/u[0]"))
        group = item["groups"][0]
        for change in (dict(role="other"), dict(mode="ext"), dict(domain="clk2"), dict(stage="rtl.logic"),
                       dict(protocol="synthetic-r2"), dict(window="L,S,F,C"), dict(view="gates"),
                       dict(source_kind="internal"), dict(source_kind="inserted"), dict(rule="SIG-02")):
            item["groups"] = [group, dict(group, applies=None, **change)]
            with self.subTest(change=change):
                self.assertEqual(validate(item), item)
        item["groups"] = [group, dict(group, level="required", action="build", review="4" * 64,
                                      validation="5" * 64, candidates=["other"], applies=False,
                                      complete=False)]
        with self.assertRaises(InputError):
            validate(item)

    def test_limits_and_global_record_identity(self):
        item = review(self.subject)
        group, row = item["groups"][0], item["observations"][0]
        item["groups"] = [dict(group, role=str(i), candidates=["clk"] + list(map(str, range(63))))
                          for i in range(64)]
        item["observations"] = [dict(row, id=str(i), group=i % 64) for i in range(4096)]
        self.assertEqual(validate(item), item)
        for groups in ([], item["groups"] + [group]):
            with self.assertRaises(InputError):
                validate(dict(item, groups=groups, observations=[]))
        with self.assertRaises(InputError):
            validate(dict(item, observations=item["observations"] + [row]))
        item["observations"][1]["id"] = "0"
        with self.assertRaises(InputError):
            validate(item)

    def test_level_and_action_constraints(self):
        for level, change in (
            ("reviewed", dict(validation=1)), ("reviewed", dict(action="prepare")),
            ("verified", dict(validation=None)), ("verified", dict(action="build")),
            ("required", dict(validation="no")), ("required", dict(review="no")),
            ("required", dict(action="close")), ("required", dict(action="advise")),
            ("required", dict(rule="DRC-01", action="build")), ("reviewed", dict(rule="SIG-99")),
        ):
            item = review(self.subject, level)
            item["groups"][0].update(change)
            item["observations"] = []
            with self.subTest(level=level, change=change), self.assertRaises(InputError):
                validate(item)
        item = review(self.subject, "required")
        item["groups"][0]["action"] = "build"
        self.assertEqual(validate(item), item)

    def test_non_signal_groups_never_take_signal_rows(self):
        for rule in ("DRC-01", "DRC-02", "DRC-09", "DRC-10", *sorted(GUIDES)):
            guide = rule in GUIDES
            item = review(self.subject, "reviewed" if guide else "required")
            group = item["groups"][0]
            group.update(rule=rule, action="advise" if guide else "close")
            with self.subTest(rule=rule), self.assertRaises(InputError):
                validate(item)
            group["candidates"], item["observations"] = [], []
            self.assertEqual(validate(item), item)
            if guide:
                group.update(level="verified", validation="4" * 64)
                with self.assertRaises(InputError):
                    validate(item)
                group.update(level="required", action="close")
                with self.assertRaises(InputError):
                    validate(item)

    def test_only_aligned_named_events(self):
        for window in ("F,,L,C", "F,S,L,S", "F,S,L,C,", "ns,S,L,C", "F,S,ps,C", "F,S,C"):
            item = review(self.subject)
            item["groups"][0]["window"] = window
            with self.subTest(window=window), self.assertRaises(InputError):
                validate(item)
        item = review(self.subject)
        item["observations"][0]["value"] = "01-0"
        item["observations"][1]["value"] = "1XZ?"
        self.assertEqual(validate(item), item)
        for index, value in ((0, "010"), (0, "0?01"), (0, "01X1"), (1, "01110"), (1, "11-0")):
            row = dict(item["observations"][index], value=value)
            with self.subTest(row=index, value=value), self.assertRaises(InputError):
                validate(dict(item, observations=[row]))

    def test_observation_scope_and_provenance(self):
        item = review(self.subject)
        for change in (dict(id=".."), dict(group=-1), dict(group=1), dict(group=False), dict(ref="z" * 64),
                       dict(candidate="other"), dict(field="route", value=True, origin="logic"),
                       dict(origin="logic"), dict(origin="replay"), dict(field="seen")):
            row = dict(item["observations"][0], **change)
            with self.subTest(change=change), self.assertRaises(InputError):
                validate(dict(item, observations=[row]))

    def test_signal_value_shapes_and_exhaustive_provenance(self):
        for rule, key, origin, value, invalid in (
            ("SIG-01", "route", "logic", False, [0]),
            ("SIG-01", "legal", "replay", True, [1]),
            ("SIG-02", "u", "logic", 1, [True, 2]),
            ("SIG-02", "inv", "logic", 0, [0.0]),
            ("SIG-02", "low", "logic", 1, ["1"]),
            ("SIG-04", "direct", "logic", True, [1]),
            ("SIG-04", "complete", "replay", True, ["true"]),
            ("SIG-04", "want_states", "protocol", ["00", "01", "10", "11"], [[], ["1X"], ["00"] * 5]),
            ("SIG-06", "model", "logic", "or_n", ["other"]),
            ("SIG-06", "shift", "replay", "XZ", ["1"]),
            ("SIG-06", "follow", "logic", "0?", ["0-"]),
            ("SIG-07", "paths", "logic", [[1] * 32] * 256,
             [[], [[1]], [[True, 1]], [[1, 1], [1, 0, 1]], [[0] * 33], [[0, 1]] * 257]),
            ("SIG-07", "stable", "replay", True, [1]),
            ("SIG-07", "exhaustive", "logic", True, [1]),
            ("SIG-07", "exhaustive", "replay", False, [True]),
        ):
            item = review(self.subject)
            item["groups"][0]["rule"] = rule
            row = dict(item["observations"][0], field=key, origin=origin, value=value)
            item["observations"] = [row]
            with self.subTest(rule=rule, field=key, origin=origin):
                self.assertEqual(validate(item), item)
                with self.assertRaises(InputError):
                    wrong = "logic" if origin == "protocol" else "protocol"
                    validate(dict(item, observations=[dict(row, origin=wrong)]))
                for bad in invalid:
                    with self.assertRaises(InputError):
                        validate(dict(item, observations=[dict(row, value=bad)]))

    def test_advisory_examples(self):
        path = Path(__file__).resolve().parents[3] / "docs/designs/2026-12-21-dft-golden-rules.md"
        rows = dict(re.findall(r"^\| ((?:SIG|DRC)-\d\d) \| (.*)\|$", path.read_text(), re.M))
        self.assertEqual(len(rows), 20)
        anchors = {"SIG-05": ("第一拍", "稳态"), "SIG-08": ("分叉点", "共源"),
                   "SIG-09": ("逐沿", "拍数"), "SIG-10": ("钳位", "单核"),
                   "DRC-03": ("门控", "删除"), "DRC-04": ("引脚编号", "下一条"),
                   "DRC-05": ("两值", "必然"), "DRC-06": ("完整异步端事件", "无毛刺"),
                   "DRC-07": ("片选", "没发生读"), "DRC-08": ("负对照", "解除写保护")}
        self.assertEqual(GUIDES, set(anchors))
        self.assertEqual(GUIDANCE.keys(), GUIDES)
        for rule in sorted(GUIDES):
            cases = rows[rule].split("|")
            self.assertEqual(len(cases), 3)
            for case in cases:
                with self.subTest(rule=rule, case=case):
                    self.assertTrue(case.strip())
                    response = probe(rule)
                    self.assertEqual(response.keys(), {"rule", "action", "forbidden", "decision"})
                    self.assertEqual(response["rule"], rule)
                    self.assertEqual(response["decision"], "investigate")
                    self.assertIn(anchors[rule][0], response["action"])
                    self.assertIn(anchors[rule][1], response["forbidden"])

    def test_probe_rejects_non_advisory_and_malformed_rules(self):
        for rule in ("SIG-03", "DRC-01", "private", [], None):
            with self.subTest(rule=rule), self.assertRaises(InputError) as error:
                probe(rule)
            self.assertNotIn("private", str(error.exception))
