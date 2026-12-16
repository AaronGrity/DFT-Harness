import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from dft_agent.project.intent import normalize
from dft_agent.project.observations import compare, read_export


class Observations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "expanded.csv"
        base = Path(__file__).resolve().parents[2] / "examples"
        model = normalize(base, json.loads((base / "chiplet.json").read_text()), {})
        self.assertFalse(model["missing"])
        self.want = model["assembly"]["links"]
        self.spec, self.net = model["sources"]
        self.actual = read_export(base / self.net["path"], self.net)

    def test_normalized_links_use_registered_provenance(self):
        base = Path(__file__).resolve().parents[2] / "examples"
        data = json.loads((base / "chiplet.json").read_text())
        for changes in (dict(version="v2"), dict(ancestors=["net"]), dict(reviewed=False)):
            with self.subTest(changes=changes):
                data["sources"][0] = dict(self.spec, **changes)
                expected = normalize(base, data, {})["assembly"]["links"]
                self.assertEqual(compare(expected, self.actual)["state"], "NOT_VERIFIED")

    def test_bitwise_and_lineage(self):
        self.assertEqual(compare(self.want, self.actual)["matched"], 2)
        swapped = [dict(row, to=self.actual[1-i]["to"]) for i, row in enumerate(self.actual)]
        diff = compare(self.want, swapped)["diff"]
        self.assertEqual((diff[0]["from"], diff[0]["want"], diff[0]["got"]),
                         ("A[0]", "B[0]", "B[1]"))
        self.assertEqual(compare(self.want, self.actual[:1])["missing"], ["A[1]"])
        converted = [dict(row, source="copy", root="spec", ancestors=["spec", "format"]) for row in self.actual]
        self.assertEqual(compare(self.want, converted)["state"], "NOT_VERIFIED")

    def registration(self):
        return dict(schema=1, id="expanded", path=self.path.name, version="v1",
                    reviewed=True, ancestors=[], synthetic=True,
                    sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_registration_requires_matching_digest(self):
        self.path.write_text("configuration,path,definition\nfull,top/FIR_1,FIR\n")
        with self.assertRaisesRegex(ValueError, "digest"):
            read_export(self.path, self.net)
        unbound = self.registration()
        del unbound["sha256"]
        with self.assertRaisesRegex(ValueError, "digest"):
            read_export(self.path, unbound)

    def test_instances(self):
        self.path.write_text("configuration,path,definition\nfull,top/FIR_1,FIR\n")
        actual = read_export(self.path, self.registration())
        self.assertEqual(actual[0]["line"], 2)
        self.assertEqual(actual[0]["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        expected = [dict(self.spec, source="spec", configuration="full",
                         path=f"top/FIR_{i}", definition="FIR") for i in (1, 2)]
        self.assertEqual(compare(expected, actual)["missing"], ["top/FIR_2"])
        self.assertEqual(compare(actual, actual)["state"], "NOT_VERIFIED")

    def test_scope_and_duplicates(self):
        extra = compare(self.want[:1], self.actual)
        self.assertEqual(extra["extra"], ["A[1]"])
        self.assertEqual(extra["extra_keys"], [["bit", "full", "data", "pkg/cpu", "A[1]"]])
        for key in ("configuration", "from_instance", "to_instance", "direction", "group"):
            changed = [dict(row, **{key: "other"}) for row in self.actual]
            self.assertTrue(compare(self.want, changed)["blocked"], key)
        for rows in (self.actual, self.actual[::-1]):
            dup = compare(self.want, rows + rows)
            self.assertTrue(dup["duplicates"])
            self.assertEqual(dup["matched"], 0)
        conflict = compare(self.want, self.actual + [dict(self.actual[0], to="B[1]")])
        self.assertTrue(conflict["conflicts"])

    def test_unverified(self):
        for rows in ([], [{}], [dict(self.actual[0], reviewed=1)],
                     [dict(self.actual[0], ancestors=None)], [dict(self.actual[0], to="generate")]):
            result = compare(self.want, rows)
            self.assertEqual(result["state"], "NOT_VERIFIED")
            self.assertTrue(result["blocked"])
        self.assertFalse(compare([], [])["matched"])
        optional = [dict(r, require_independent=False) for r in self.want]
        self.assertFalse(compare(optional, [])["blocked"])
        self.assertEqual(self.actual[0]["root"], "net")
        bad = [dict(r, root="unknown") for r in self.actual]
        self.assertEqual(compare(self.want, bad)["state"], "NOT_VERIFIED")
        self.assertEqual(compare(self.want, self.actual)["state"], "VERIFIED")
        self.path.write_text("generate X\n")
        self.assertFalse(read_export(self.path, self.registration()))
        with self.assertRaises(ValueError):
            read_export(self.path, dict(self.registration(), reviewed=False))
