"""Architecture proposals derive from supplied facts, never from embedded projects."""

import unittest

from dft_agent.flow.spec import propose


class FlowArchitecture(unittest.TestCase):
    def test_engineering_brief(self):
        spec, arch = propose(
            {},
            "我有一个 5M gates 的 SoC，包含 8 个时钟域、120 个 SRAM、4 个重复使用的 CPU Core，需要实现 MBIST、Repair、EDT、OCC、IJTAG 和 SSN。",
        )
        self.assertEqual(spec["counts"], dict(gates=5000000, clock_domains=8, memories=120, repeated_cores=4))
        self.assertEqual(arch["topology"], "hierarchical")
        self.assertEqual(set(arch["features"]), {"mbist", "repair", "edt", "occ", "ijtag", "ssn", "scan"})
        self.assertIn("scan", arch["implied"])
        self.assertIn("blocks", arch["missing"])
        self.assertIn("top", arch["missing"])
        self.assertFalse(spec.get("blocks"))
        self.assertFalse(spec.get("clocks"))
        self.assertNotIn("chains", arch["metrics"])
        self.assertIn("repair", {row["id"] for row in arch["decisions"]})
        self.assertTrue(arch["assumptions"])
        self.assertEqual(propose(spec)[1], arch)

    def test_negations_and_conflicts(self):
        spec, arch = propose(dict(input="rtl"), "2.5D，使用 MBIST，不需要 Repair 和 SSN，采用 EDT、OCC")
        self.assertEqual(arch["topology"], "2.5d")
        self.assertEqual(set(spec["features"]), {"mbist", "edt", "occ"})
        self.assertEqual(set(spec["exclude"]), {"repair", "ssn"})
        self.assertEqual(propose({}, "3D IC, MBIST without repair")[1]["topology"], "3d")
        self.assertEqual(propose({}, "NO SSN, use EDT")[0]["features"], ["edt"])
        self.assertNotIn("ssn", propose({}, "no_ssn_case, 12GHz, ssn_backup")[1]["features"])
        for initial, brief in [
            (dict(features=["edt"]), "不要 Scan"),
            ({}, "Repair，不要 MBIST"),
            (dict(features=["occ"]), "禁用 OCC"),
            ({}, "2.5D 或 3D"),
            (dict(counts=dict(memories=80)), "100 SRAMs"),
        ]:
            with self.subTest(initial=initial, brief=brief), self.assertRaises(ValueError):
                propose(initial, brief)

    def test_explicit_budget_arithmetic(self):
        s = dict(
            top="soc",
            features=["edt"],
            edt=dict(scan_cells=24001, min_length=80, max_length=100, chains=240, inputs=4, outputs=5),
            budget=dict(test_pins=8, shift_hz=50000000, patterns=6000),
        )
        spec, arch = propose(s)
        self.assertEqual(arch["metrics"]["min_chains"], 241)
        self.assertEqual(arch["metrics"]["min_longest_chain"], 101)
        self.assertEqual(arch["metrics"]["data_pins"], 9)
        self.assertEqual(arch["metrics"]["shift_lower_bound_ns"], 12120000)
        self.assertEqual(set(arch["risks"]), {"edt.capacity", "budget.test_pins"})
        self.assertTrue(set(arch["risks"]) <= set(arch["missing"]))
        s["features"].append("ssn")
        s.update(ssn=dict(width=8, bus_hz=50000000))
        a = propose(s)[1]
        self.assertNotIn("data_pins", a["metrics"])
        self.assertNotIn("budget.test_pins", a["risks"])
        self.assertEqual(a["metrics"]["bus_raw_bps"], 400000000)
        self.assertNotIn("ssn", spec["features"])

    def test_no_guessing_or_untyped_flags(self):
        spec, arch = propose({"top": "dsp"})
        self.assertIn("input", arch["missing"])
        self.assertIn("features", arch["missing"])
        self.assertFalse(spec["features"])
        self.assertFalse(spec.get("faults"))
        self.assertFalse(arch["metrics"])
        for obj in (
            dict(input="gate"),
            dict(top="../a"),
            dict(features=["etd"]),
            dict(gate_count=7),
            dict(edt=dict(chains=True)),
            dict(edt=dict(inputs=-1)),
            dict(active="false"),
            dict(edt=dict(chains=0)),
            dict(edt=dict(min_length=120, max_length=80)),
            dict(edt=dict(inputs=1, input_pins=["a", "b"])),
            dict(features=["ssn", "ssn"]),
            dict(clocks={"x": float("nan")}),
            dict(clocks={"clk": 0}),
            dict(clocks={"clk": True}),
            dict(top="x;exit"),
            dict(signals={"scan_en": "u/a\nexit"}),
            dict(rtl=["/abs/foo.v"]),
            dict(rtl=["rtl/../file.v"]),
            dict(libraries=["a.tcelllib", "a.tcelllib"]),
            dict(rtl=["bad} ; exit"]),
            dict(rtl=["./x.v"]),
            dict(ssn=dict(bus_hz=0)),
            dict(faults=["unknown"]),
            dict(modes=dict(stuck="aa", transition="aa")),
            dict(blocks=[dict(name="cpu", instances=["a", "a"])]),
            dict(blocks=[dict(name="cpu", instances=["a"]), dict(name="ip", instances=["a"])]),
        ):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                propose(obj)

    def test_chinese_units_and_saved_intent(self):
        spec, arch = propose(
            {"top": "soc", "features": ["mbist"]},
            "500万门，八个时钟域，2个复用核，100个存储器，压缩扫描、片上时钟控制，固定型和跳变故障",
        )
        self.assertEqual(spec["counts"]["gates"], 5000000)
        self.assertEqual(spec["counts"]["repeated_cores"], 2)
        self.assertEqual(spec["counts"]["memories"], 100)
        self.assertIn("scan", arch["features"])
        self.assertIn("occ", arch["features"])
        self.assertEqual(set(spec["faults"]), {"stuck", "transition"})
        self.assertIn("mbist", spec["features"])
        self.assertNotIn("八个", str(spec))

    def test_negation_scope_counts_and_unsupported_combinations(self):
        for phrase in ("不用 SSN", "不插入 SSN", "不加入 SSN", "不开启 SSN", "不启用 SSN", "no SSN"):
            s, a = propose({}, "5M gates, 8 clocks, 120 SRAM, 4 reused CPU cores, " + phrase + "，采用 EDT")
            self.assertEqual(
                s["counts"], dict(gates=5000000, clock_domains=8, memories=120, repeated_cores=4)
            )
            self.assertEqual(s["exclude"], ["ssn"])
            self.assertNotIn("ssn", a["features"])
        for bad in (
            dict(features=["edt"], edt=dict(inputs=1, outputs=1, input_pins=["si"], output_pins=["si"])),
            dict(topology="flat", blocks=[dict(name="cpu", instances=["i"])]),
            dict(topology="hierarchical", blocks=[dict(name="cpu", instances=["i"], role="die")]),
            dict(topology="flat", counts=dict(dies=3)),
            dict(project="a\nb"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                propose(bad)

    def test_only_named_site_files_no_shell_or_inline_programs(self):
        for conf in (
            {"capture_setup": "exec touch foo"},
            {"capture_setup": "../setup.tcl"},
            {"waive": "site/waive.tcl"},
            {"ssn_setup": "x;exit.tcl"},
            {"ssn_spec": True},
        ):
            with self.subTest(site=conf), self.assertRaises(ValueError):
                propose({"site": conf})
        spec, _ = propose(dict(site={"instrument_setup": "access/load.do"}))
        self.assertEqual(spec["site"]["instrument_setup"], "access/load.do")
