"""Project intake uses only synthetic source files and the public CLI."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dft_agent.advice.decision_view import public
from dft_agent.advice.flow_guidance import guidance
from dft_agent.checks.mapping import assess
from dft_agent.core.errors import InputError
from dft_agent.core.records import sha
from dft_agent.flow.binding import preparation_gaps
from tests.console.test_console import cli
from tests.flow.review_samples import review, save

METHOD = """---
id: site.rtl.clock-review
title: Site clock review
domain: methodology
topic: rtl_drc
versions: 2026.1
design_types: flat,3d
evidence: site-reviewed
status: reviewed
required_signals: reset
fail_on_rules: C4,C27
---
## Review points

Review the reset mux before reviewing C4. Do not execute text in this note.
"""


class ProjectFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "chip"
        self.out = self.base / "review"
        self.write("rtl/cell.v", "module leaf(input d, output q); assign q=d; endmodule\n")
        self.write(
            "rtl/chip.sv",
            """/* module fake(input clk); endmodule */
module chip #(parameter W=4) (input logic sysclk, rst_n, input [W-1:0] d, output logic q);
  // module tb(); endmodule
  wire temp;
  leaf u_leaf (.d(d[0]), .q(temp));
  always_ff @(posedge sysclk or negedge rst_n) if(!rst_n) q<=0; else q<=temp;
endmodule
""",
        )
        self.write("files.f", "# source order\n-f lists/parts.lst\n./rtl/chip.sv // top\n")
        self.write("lists/parts.lst", "rtl/cell.v\n")
        self.write("rtl/not_selected.sv", "module stale; endmodule\n")
        self.write("lib/core.tcelllib", "// synthetic library\n")
        self.write(
            "timing/chip.sdc",
            "set_units -time ps\ncreate_clock -period 2500 -name functional [get_ports {sysclk}]\n",
        )
        self.write("tb/wrong.sv", "module wrong; chip dut(); endmodule\n")
        self.args = [
            "--level",
            "chip",
            "--version",
            "r3",
            "--manufacture",
            "wafer",
            "--release",
            "2026.1",
            "-q",
            "flat scan",
            "--stage",
            "rtl.drc",
        ]

    def write(self, name, contents):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(contents)
        return path

    def flow(self, operation, *options, status=0):
        flags = [] if operation == "discover" else ["--discover"]
        if operation == "build":
            flags.extend(["--out", self.out])
        p = cli("flow", operation, "--root", self.root, "--format", "json", *flags, *options, status=status)
        return json.loads(p.stderr if status else p.stdout)

    def test_read_order_top_clock_site_and_methodology(self):
        before = set(self.root.rglob("*"))
        report = self.flow("discover", *self.args)
        self.assertEqual(before, set(self.root.rglob("*")))
        self.assertEqual(report["facts"]["rtl"], ["rtl/cell.v", "rtl/chip.sv"])
        self.assertEqual(report["facts"]["libraries"], ["lib/core.tcelllib"])
        self.assertEqual(report["facts"]["top"], "chip")
        self.assertEqual(report["facts"]["clocks"], {"sysclk": 2.5})
        self.assertEqual(report["top_candidates"], ["chip"])
        self.assertEqual(report["issues"], [])
        self.assertIn({"field": "top", "path": "rtl/chip.sv", "line": 2}, report["evidence"])
        self.assertIn({"field": "clocks.sysclk", "path": "timing/chip.sdc", "line": 2}, report["evidence"])
        self.assertNotIn("stale", json.dumps(report))
        plan = self.flow("plan", *self.args)
        self.assertEqual(plan["discovery"], report)
        self.assertEqual(plan["blockers"], {})
        self.assertFalse(plan["execution_authorized"])
        self.assertFalse(self.out.exists())
        cards = {c["id"]: c for c in plan["guidance"]["cards"]}
        self.assertIn("tessent.shell.session-basics", cards)
        self.assertIn("methodology.scan.architecture", cards)
        self.assertIn("debug.drc.playbook", cards)
        self.assertTrue(all(c["status"] == "reviewed" and "2026.1" in c["versions"] for c in cards.values()))
        self.assertEqual(cards["debug.drc.playbook"]["applicability"], "matched")
        self.assertIn("flat", cards["debug.drc.playbook"]["design_types"])
        self.assertIn("debug.drc.playbook", plan["guidance"]["stages"]["rtl.drc"])
        doc = self.flow("build", *self.args)
        self.assertEqual(doc["proposal_sha256"], plan["proposal_sha256"])
        script = (self.out / doc["stages"][0]["script"]).read_text()
        self.assertIn("set_current_design chip\n", script)
        self.assertIn("add_clocks {sysclk} -period 2.5ns\n", script)
        self.assertLess(script.index("rtl/cell.v"), script.index("rtl/chip.sv"))
        self.assertNotIn("not_selected", script)
        self.assertNotIn("source ", script)
        self.assertEqual(before, set(self.root.rglob("*")))
        self.assertIn("tessent.shell.session-basics", (self.out / "reports/architecture.md").read_text())
        cli("flow", "check", self.out, "--root", self.root, "--manifest-sha256", doc["manifest_sha256"])
        self.write("lists/parts.lst", "rtl/not_selected.sv\n")
        cli("flow", "check", self.out, "--root", self.root, status=1)

    def test_missing_facts_are_questions_instead_of_invented_values(self):
        report = self.flow("plan", "--stage", "rtl.drc")
        self.assertIn("release", report["blockers"]["rtl.drc"])
        self.assertIn("manufacture", report["blockers"]["rtl.drc"])
        self.assertIn("release", {item["field"] for item in report["guidance"]["questions"]})
        self.assertFalse(report["guidance"]["ready_for_review"])
        self.assertTrue(report["guidance"]["cards"])
        self.assertTrue(all(c["applicability"] == "reference" for c in report["guidance"]["cards"]))
        self.assertNotIn("version", report["discovery"]["facts"])

    def test_site_review_is_scoped_and_changes_real_acceptance_without_becoming_tcl(self):
        card = self.base / "reviewed.md"
        card.write_text(METHOD)
        args = [*self.args, "--method-card", card]
        gap = self.flow("plan", *args)
        self.assertIn("discovery.signal.reset", gap["blockers"]["rtl.drc"])
        self.assertIn("site.rtl.clock-review", gap["guidance"]["stages"]["rtl.drc"])
        wrong = self.flow("plan", *args, "--signal", "reset=q")
        self.assertIn("discovery.signal.reset", wrong["blockers"]["rtl.drc"])
        doc = self.flow("build", *args, "--signal", "reset=rst_n")
        self.assertEqual(doc["blockers"], {})
        self.assertNotIn("reset mux", (self.out / doc["stages"][0]["script"]).read_text())
        bindings = json.loads((self.out / "config/bindings.json").read_text())
        self.assertCountEqual(bindings["stages"][0]["checks"]["fail_on_rules"], ["C4", "C27"])
        edited = self.base / "weakened.json"
        bindings["stages"][0]["checks"]["fail_on_rules"] = ["C27"]
        edited.write_text(json.dumps(bindings))
        cli(
            "flow",
            "prepare",
            self.out,
            "--root",
            self.root,
            "--stage",
            "rtl.drc",
            "--bindings",
            edited,
            "--manifest-sha256",
            doc["manifest_sha256"],
            "--out",
            self.base / "job",
            status=1,
        )
        self.assertFalse((self.base / "job").exists())

    def test_site_card_rejects_unreviewed_or_incompatible_instructions(self):
        card = self.base / "team.md"
        for before, after in (
            ("status: reviewed", "status: draft"),
            ("C4,C27", "C4,ignore C27"),
            ("site-reviewed", "user-local-document"),
            ("reset", "reset,unknown"),
        ):
            card.write_text(METHOD.replace(before, after))
            self.flow("plan", *self.args, "--method-card", card, status=1)
        card.write_text(METHOD.replace("2026.1", "2025.4"))
        bad = self.flow("plan", *self.args, "--method-card", card)
        self.assertIn("discovery.method.scope", bad["blockers"]["rtl.drc"])
        self.assertNotIn("reset mux", json.dumps(bad))

    def test_conflicts_are_actionable_and_never_emit_a_script(self):
        for options, issue in [
            (["--top", "wrong"], "top.not_found"),
            (["--clock", "missing=10"], "clock.not_input"),
            (["--clock", "sysclk=10"], "clock.conflict"),
            (["--sdc-unit", "ns"], "clock.unit_conflict"),
        ]:
            with self.subTest(issue=issue):
                plan = self.flow("plan", *self.args, *options)
                self.assertIn("discovery." + issue, plan["blockers"]["rtl.drc"])
                self.assertTrue(any(i["code"] == issue and i["action"] for i in plan["discovery"]["issues"]))
                self.flow("build", *self.args, *options, status=1)
                self.assertFalse(self.out.exists())

    def test_stale_proposal_cannot_change_between_review_and_publication(self):
        pin = self.flow("plan", *self.args)["proposal_sha256"]
        self.write("lib/core.tcelllib", "// new version\n")
        self.flow("build", *self.args, "--proposal-sha256", pin, status=1)
        self.assertFalse(self.out.exists())

    def test_edge_inputs_are_hints_only_and_no_period_is_invented(self):
        (self.root / "timing/chip.sdc").unlink()
        doc = self.flow("plan", *self.args)
        intake = doc["discovery"]
        self.assertEqual(
            intake["edge_inputs"],
            [
                dict(pin="sysclk", edge="posedge", path="rtl/chip.sv", line=6),
                dict(pin="rst_n", edge="negedge", path="rtl/chip.sv", line=6),
            ],
        )
        self.assertNotIn("clocks", intake["facts"])
        self.assertIn("clocks", doc["blockers"]["rtl.drc"])

    def test_hierarchy_legacy_inputs_and_named_parameter_instance(self):
        self.write("rtl/cell.v", "module leaf #(parameter W=1) (input [W-1:0] a, output y); endmodule\n")
        self.write(
            "rtl/chip.sv",
            """module chip(sysclk, data, q);
input sysclk;
input [2:0] data;
output q;
leaf #(.W(3)) inst[1:0] (.a(data), .y(q));
initial $display("module decoy; endmodule");
endmodule
""",
        )
        doc = self.flow("discover")
        self.assertEqual((doc["top_candidates"], doc["issues"]), (["chip"], []))

    def test_clock_only_recipe_does_not_override_conflicting_sources(self):
        self.write(
            "load.do", "set_context dft -rtl\nset_current_design chip\nadd_clocks {sysclk} -period 4ns\n"
        )
        doc = self.flow("discover", "--recipe", "load.do")
        self.assertIn("clock.conflict", [i["code"] for i in doc["issues"]])
        self.assertEqual(self.flow("discover", "--recipe", "load.do", "--no-auto-sdc")["issues"], [])

    def test_ambiguous_files_top_and_unsupported_clocks_are_never_guessed(self):
        self.write("alternate.f", "rtl/cell.v\nrtl/chip.sv\nrtl/not_selected.sv\n")
        self.write("timing/chip.sdc", "create_clock -period 4 [get_ports sysclk]\n")
        doc = self.flow("discover")
        self.assertIn("filelist.ambiguous", [i["code"] for i in doc["issues"]])
        self.assertNotIn("rtl", doc["facts"])
        doc = self.flow("discover", "--filelist", "alternate.f")
        self.assertEqual(doc["top_candidates"], ["chip", "stale"])
        self.assertNotIn("top", doc["facts"])
        self.assertNotIn("clocks", doc["facts"])
        self.assertIn("clock.unit", [i["code"] for i in doc["issues"]])
        good = ["--filelist", "alternate.f", "--top", "chip", "--sdc-unit", "ns"]
        doc = self.flow("discover", *good)
        self.assertEqual(doc["issues"], [])
        self.assertEqual(doc["facts"]["clocks"], {"sysclk": 4})
        self.write("timing/chip.sdc", "create_clock -period $secret [get_ports sysclk]\n")
        doc = self.flow("discover", *good)
        self.assertIn("clock.syntax", [i["code"] for i in doc["issues"]])
        self.assertNotIn("secret", json.dumps(doc))

    def test_filelist_does_not_evaluate_expand_or_silently_drop_sources(self):
        outside = self.base / "outside.v"
        outside.write_text("module forbidden; endmodule\n")
        (self.root / "rtl/link.v").symlink_to(outside)
        for line in (
            "-f files.f",
            "../outside.v",
            "rtl/link.v",
            "+incdir+../other",
            "$(touch NO)",
            "+define+FLAG",
            "absent.v",
            "rtl/cell.v\nrtl/cell.v",
        ):
            with self.subTest(line=line):
                self.write("files.f", line + "\nrtl/chip.sv\n")
                doc = self.flow("discover")
                self.assertTrue(doc["issues"])
                self.assertNotIn("forbidden", json.dumps(doc))
                self.flow("build", *self.args, status=1)
                self.assertFalse(self.out.exists())

    def test_no_untyped_files_in_nested_lists_or_load_commands(self):
        self.write("private.txt", "rtl/SHOULD_NOT_READ.v\n")
        self.write("files.f", "-f private.txt\nrtl/chip.sv\n")
        report = self.flow("discover")
        self.assertIn("filelist.syntax", [i["code"] for i in report["issues"]])
        self.assertNotIn("SHOULD_NOT_READ", json.dumps(report))
        self.write("load.do", "read_verilog private.txt\nread_cell_library private.txt\n")
        report = self.flow("discover", "--recipe", "load.do")
        self.assertIn("recipe.syntax", [i["code"] for i in report["issues"]])
        self.assertNotIn("private.txt", {v["path"] for v in report["sources"]})

    def test_unsupported_rtl_never_yields_an_unblocked_draft(self):
        for value in (
            "module chip(input sysclk); " + chr(96) + 'include "core.vh"\nendmodule',
            'module chip(input sysclk); string x = "unterminated;\nendmodule',
            "module chip(input sysclk); /* endmodule",
            "module chip(input sysclk); endmodule\nmodule chip(input clk); endmodule",
        ):
            self.write("rtl/chip.sv", value)
            with self.subTest(value=value):
                plan = self.flow("plan", *self.args)
                self.assertIn("rtl.drc", plan["blockers"])
                self.flow("build", *self.args, status=1)
                self.assertFalse(self.out.exists())

    def test_recipe_is_a_source_of_literals_only(self):
        self.write(
            "load.do",
            """set_context dft -rtl -design_id rtl1
read_cell_library {lib/core.tcelllib}
read_verilog rtl/cell.v
read_verilog {rtl/chip.sv} -format sv2012
set_current_design chip
set_design_level chip
add_clocks sysclk -period 2.5ns
check_design_rules
exit
""",
        )
        report = self.flow("discover", "--recipe", "load.do")
        self.assertEqual(report["facts"]["level"], "chip")
        self.assertEqual(report["facts"]["clocks"], {"sysclk": 2.5})
        self.assertIn({"field": "clocks.sysclk", "path": "load.do", "line": 7}, report["evidence"])
        self.write("load.do", "set_current_design chip\nexec touch " + str(self.base / "unsafe") + "\n")
        doc = self.flow("discover", "--recipe", "load.do")
        self.assertIn("recipe.syntax", [i["code"] for i in doc["issues"]])
        self.assertNotIn("unsafe", json.dumps(doc))
        self.assertFalse((self.base / "unsafe").exists())

    def test_recipe_for_a_different_design_id_needs_review(self):
        self.write("load.tcl", "set_context dft -rtl -design_id edited2\n")
        doc = self.flow("plan", *self.args, "--recipe", "load.tcl")
        self.assertIn("discovery.recipe.design_id", doc["blockers"]["rtl.drc"])
        self.assertFalse(self.out.exists())

    def test_explicit_filelist_base_and_boundaries(self):
        self.write("rtl/src.f", "-F lists/detail.f\nchip.sv\n")
        self.write("rtl/lists/detail.f", "leaf.v\n")
        self.write("rtl/lists/leaf.v", "module leaf(input d, output q); assign q=d; endmodule\n")
        args = ["--filelist", "rtl/src.f"]
        bad = self.flow("discover", *args)
        self.assertTrue(bad["issues"])
        doc = self.flow("discover", *args, "--filelist-base", "list")
        self.assertEqual(doc["issues"], [])
        self.assertEqual(doc["facts"]["top"], "chip")
        self.assertEqual(doc["facts"]["rtl"], ["rtl/lists/leaf.v", "rtl/chip.sv"])

    def test_multiple_sources_offer_hierarchy_without_silently_selecting_order(self):
        (self.root / "files.f").unlink()
        (self.root / "rtl/not_selected.sv").unlink()
        doc = self.flow("discover")
        self.assertIn("rtl.order", {i["code"] for i in doc["issues"]})
        self.assertEqual(doc["top_candidates"], ["chip"])
        self.assertNotIn("rtl", doc["facts"])
        self.assertEqual(doc["suggested_rtl"], ["rtl/cell.v", "rtl/chip.sv"])
        self.assertFalse(self.flow("discover", "--rtl", "rtl/cell.v", "--rtl", "rtl/chip.sv")["issues"])

    def test_free_text_and_top_selection_are_local_to_the_selected_die(self):
        spec = self.base / "assembly.json"
        settings = dict(
            top="package",
            active=False,
            topology="3d",
            manufacture="bare_die",
            release="2026.1",
            blocks=[dict(name="chip", role="die", instances=["u_die"], version="d1")],
        )
        spec.write_text(json.dumps(settings))
        opts = ["--spec", spec, "--unit", "chip", "--stage", "chip.rtl.drc"]
        doc = self.flow("plan", *opts, "-q", "为这个裸片做 EDT 和 stuck ATPG")
        self.assertEqual(doc["architecture"]["features"], [])
        self.assertIn("methodology.edt.compression", doc["guidance"]["stages"]["chip.rtl.drc"])
        same = self.flow("plan", *opts, "--top", "chip", "-q", "EDT 和 stuck ATPG")
        self.assertEqual(doc["proposal_sha256"], same["proposal_sha256"])
        self.flow("build", *opts, "-q", "EDT 和 stuck ATPG")
        scoped = json.loads((self.out / "config/design.json").read_text())
        self.assertEqual(scoped["blocks"][0]["features"], ["edt", "atpg"])
        self.assertEqual(scoped["blocks"][0]["faults"], ["stuck"])
        self.assertEqual(scoped["faults"], [])
        self.flow("plan", *opts, "--top", "other", status=1)
        settings["blocks"] = ["invalid"]
        spec.write_text(json.dumps(settings))
        self.flow("plan", *opts, status=1)

    def test_goal_cannot_expand_signed_off_feature_selection(self):
        spec = self.base / "pinned.json"
        spec.write_text(json.dumps(dict(features=["scan"])))
        opts = ["--spec", spec, "--stage", "rtl.drc"]
        self.flow("plan", *opts, "-q", "scan")
        self.flow("plan", *opts, "-q", "scan EDT", status=1)

    def test_die_is_a_separate_input_boundary(self):
        spec = self.base / "design.json"
        for topology in ("2.5d", "3d"):
            with self.subTest(topology=topology):
                spec.write_text(
                    json.dumps(
                        dict(
                            top="package",
                            version="p1",
                            active=False,
                            topology=topology,
                            manufacture="bare_die",
                            release="2026.1",
                            blocks=[
                                dict(
                                    name="chip",
                                    role="die",
                                    instances=["u_die"],
                                    features=["scan"],
                                    version="d1",
                                ),
                                dict(
                                    name="other",
                                    role="die",
                                    instances=["u_peer"],
                                    features=["scan"],
                                    version="d2",
                                ),
                            ],
                        )
                    )
                )
                self.write("lib/peer.tcelllib", "// peer only\n")
                doc = self.flow(
                    "plan",
                    "--spec",
                    spec,
                    "--unit",
                    "chip",
                    "--stage",
                    "chip.rtl.drc",
                    "--lib",
                    "lib/core.tcelllib",
                    "--filelist",
                    "files.f",
                )
                self.assertEqual(doc["blockers"], {})
                self.assertIn("methodology.multi-die.assembly", doc["guidance"]["stages"]["chip.rtl.drc"])
                self.assertIn("methodology.scan.architecture", doc["guidance"]["stages"]["chip.rtl.drc"])
                self.assertEqual(doc["discovery"]["facts"]["level"], "physical_block")
                self.assertEqual(doc["discovery"]["facts"]["libraries"], ["lib/core.tcelllib"])
                self.assertEqual([r["id"] for r in doc["stages"]], ["chip.rtl.drc"])

    def test_wrong_review_pin_never_publishes(self):
        opts = [*self.args, "--signal", "scan_en=d", *self.authorize(self.expert())]
        proposal = self.flow("plan", *opts)["proposal_sha256"]
        self.flow("build", *opts[:-1], "0" * 64, "--proposal-sha256", proposal, status=1)
        self.assertFalse(self.out.exists())
        built = self.flow("build", *opts, "--proposal-sha256", proposal)
        self.assertEqual(built["proposal_sha256"], proposal)
        self.assertTrue((self.out / "flow.json").is_file())

    def test_local_reports_include_scope_and_only_due_reviewed_investigations(self):
        review_doc = self.expert()
        guide = dict(review_doc["groups"][0], rule="SIG-05", level="reviewed",
                     validation=None, action="advise")
        review_doc["groups"].extend([guide, dict(guide, rule="DRC-04", stage="signoff"),
                                     dict(guide, rule="SIG-08", applies=None)])
        opts = [*self.args, "--signal", "scan_en=d", *self.authorize(review_doc)]
        plan = self.flow("plan", *opts)
        built = self.flow("build", *opts, "--proposal-sha256", plan["proposal_sha256"])
        text = cli("flow", "plan", "--root", self.root, "--discover", *opts).stdout
        for body in (text, (self.out / "reports/flow.txt").read_text(),
                     (self.out / "reports/architecture.md").read_text()):
            with self.subTest(report=body[:32]):
                self.assertIn("视图 rtl", body)
                self.assertIn("来源类型 port", body)
                self.assertIn("从复位重放第一拍与独立配置路径", body)
                self.assertIn("禁止推断", body)
                self.assertIn("稳态波形证明可启动", body)
                self.assertNotIn("借用下一条的源", body)
                self.assertNotIn("共源即可独立停钟", body)
        cli("flow", "prepare", self.out, "--root", self.root, "--stage", "rtl.drc",
            "--manifest-sha256", built["manifest_sha256"],
            "--out", self.base / "job", *opts[-4:])

    def expert(self, *opts, **identity):
        report = self.flow("discover", *(opts or self.args))
        subject = dict(design="chip", instance="chip", version="r3", release="2026.1", topology="flat",
                       sources=sha(report["sources"]))
        subject.update(identity)
        record = review(subject, "required")
        record["groups"][0]["candidates"] = ["sysclk", "d"]
        for row in record["observations"][:2]:
            row["candidate"] = "sysclk"
        return record

    def authorize(self, record):
        path = self.base / "site.json"
        return ["--expert-review", path, "--expert-sha256", save(path, record)]

    def test_expert_pins_only_on_inventory_and_discovery_discloses_no_findings(self):
        record = self.expert()
        auth = self.authorize(record)
        for partial in (auth[:2], auth[2:]):
            self.flow("discover", *self.args, *partial, status=1)
            self.flow("plan", *self.args, *partial, status=1)
        for opts in (["-p", "stack"], self.args):
            cli("flow", "plan", *opts, *auth, status=1)
        report = self.flow("discover", *self.args, *auth)
        self.assertEqual(report["input_port_count"], 3)
        self.assertNotIn("expert", report)
        self.assertNotIn("SIG-03", json.dumps(report))
        self.assertIn("未核对信号语义", cli("flow", "plan", "--discover", "--root", self.root, *self.args).stdout)
        auth[1].write_text("{}")
        self.flow("discover", *self.args, *auth, status=1)

    def test_expert_build_needs_approval_for_the_exact_decision_and_inputs(self):
        record = self.expert()
        record["groups"][0]["action"] = "build"
        auth = self.authorize(record)
        blocked = [*self.args, "--signal", "scan_en=sysclk", *auth]
        plan = self.flow("plan", *blocked)
        self.assertIn("expert.build.SIG-03", preparation_gaps(plan))
        self.assertEqual(plan["expert"]["holds"], {"build": ["SIG-03"], "prepare": []})
        self.flow("build", *blocked, "--proposal-sha256", plan["proposal_sha256"], status=1)
        ready = [*self.args, "--signal", "scan_en=d", *auth]
        accepted = self.flow("plan", *ready)
        self.assertFalse(preparation_gaps(accepted))
        self.assertNotEqual(accepted["proposal_sha256"], plan["proposal_sha256"])
        self.flow("build", *ready, status=1)
        self.flow("build", *ready, "--proposal-sha256", plan["proposal_sha256"], status=1)
        old = accepted["proposal_sha256"]
        record["observations"][0]["ref"] = "b" * 64
        changed = self.authorize(record)
        args = [*self.args, "--signal", "scan_en=d", *changed]
        self.assertNotEqual(self.flow("plan", *args)["proposal_sha256"], old)
        self.flow("build", *args, "--proposal-sha256", old, status=1)
        self.assertFalse(self.out.exists())

    def test_expert_retains_structured_site_requirements_without_card_text(self):
        card = self.base / "site.md"
        card.write_text(METHOD)
        args = [*self.args, "--method-card", card, "--signal", "scan_en=d", *self.authorize(self.expert())]
        missing = self.flow("plan", *args)
        self.assertIn("discovery.signal.reset", missing["blockers"]["rtl.drc"])
        self.assertEqual(missing["guidance"]["questions"][0]["field"], "discovery.signal.reset")
        args.extend(["--signal", "reset=rst_n"])
        plan = self.flow("plan", *args)
        self.assertEqual(plan["guidance"]["cards"], [])
        self.assertEqual(plan["guidance"]["stages"], {"rtl.drc": []})
        with patch("dft_agent.advice.flow_guidance.documents") as documents:
            guidance(plan, {}, expert=True)
            documents.assert_not_called()
        self.assertEqual(plan["discovery"]["required_signals"], ["reset"])
        self.assertEqual(plan["expert"]["uncovered_roles"], ["reset"])
        doc = self.flow("build", *args, "--proposal-sha256", plan["proposal_sha256"])
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assertNotIn("reset mux", path.read_text())
        bindings = json.loads((self.out / "config/bindings.json").read_text())
        checks = bindings["stages"][0]["checks"]
        self.assertCountEqual(checks.pop("fail_on_rules"), ["C4", "C27"])
        form = self.base / "weakened.json"
        save(form, bindings)
        job = self.base / "job"
        prepare_args = ["flow", "prepare", self.out, "--root", self.root, "--stage", "rtl.drc",
                        "--manifest-sha256", doc["manifest_sha256"], "--out", job,
                        "--expert-review", self.base / "site.json", "--expert-sha256", doc["expert"]["pin"]]
        cli(*prepare_args, "--bindings", form, status=1)
        self.assertFalse(job.exists())
        cli(*prepare_args)
        bound = json.loads((job / "job.dft.json").read_text())
        self.assertCountEqual(bound["stages"][0]["checks"]["fail_on_rules"], ["C4", "C27"])

    def test_expert_is_scoped_to_one_reviewed_instance_and_legal_stages(self):
        spec = self.base / "die.json"
        save(spec, dict(top="package", active=False, topology="3d", release="2026.1", manufacture="bare_die",
                        blocks=[dict(name="chip", role="die", instances=["u0", "u1"], features=["scan"],
                                     version="d1")]))
        opts = ["--spec", spec, "--unit", "chip", "--stage", "chip.rtl.drc", "--signal", "scan_en=d"]
        record = self.expert(*opts, topology="3d", version="d1", instance="u1")
        self.flow("plan", *opts, *self.authorize(record), status=1)
        record["groups"][0]["stage"] = "chip.rtl.drc"
        plan = self.flow("plan", *opts, *self.authorize(record))
        self.assertEqual(plan["expert"]["subject"]["instance"], "u1")
        self.assertEqual(plan["expert"]["uncovered_instances"], ["u0"])
        self.assertEqual(plan["expert"]["choices"], {"scan_en": "d"})
        for key, value in (("instance", "package"), ("design", "other"), ("version", "rev3"),
                           ("release", "2025.4"), ("sources", "4" * 64), ("topology", "flat")):
            other = dict(record, subject=dict(record["subject"], **{key: value}))
            self.flow("plan", *opts, *self.authorize(other), status=1)

    def test_expert_cannot_recommend_or_disclose_an_unlisted_input(self):
        extra = ", ".join(f"z{i}" for i in range(256))
        self.write("rtl/chip.sv", f"module chip(input sysclk, d, {extra}, zz_private); endmodule\n")
        opts = [*self.args, "--top", "chip"]
        record = self.expert(*opts)
        plan = self.flow("plan", *opts, "--signal", "scan_en=d", *self.authorize(record))
        self.assertGreater(plan["discovery"]["input_port_count"], 256)
        self.assertTrue(plan["discovery"]["input_ports_truncated"])
        self.assertEqual(plan["discovery"]["input_ports_returned"], 256)
        self.assertEqual(plan["expert"]["choices"], {})
        self.assertFalse(plan["expert"]["findings"][0]["complete"])
        for name in ("zz_private", "absent"):
            record["groups"][0]["candidates"][1] = name
            for row in record["observations"][2:]:
                row["candidate"] = name
            result = self.flow("plan", *opts, "--signal", "scan_en=" + name,
                               *self.authorize(record))["expert"]
            self.assertEqual(result["holds"]["prepare"], ["SIG-03"])
            self.assertEqual(result["findings"][0]["state"], "refuted")
            self.assertEqual(result["findings"][0]["counterexample"], ["L", "C"])
            self.assertEqual(result["findings"][1]["state"], "unknown")
            self.assertFalse(result["findings"][1]["visible"])
            self.assertNotIn(name, json.dumps(public(result)))

    def test_partial_inventory_retains_protocol_conflicts_and_blocks_clearance(self):
        record = self.expert()
        group = record["groups"][0]
        group["candidates"] = ["absent", "d"]
        for row in record["observations"][:2]:
            row["candidate"] = "absent"
        opts = [*self.args, "--signal", "scan_en=d"]
        expert = self.flow("plan", *opts, *self.authorize(record))["expert"]
        self.assertEqual(expert["holds"]["prepare"], ["SIG-03"])
        self.assertEqual(expert["choices"], {})
        self.assertEqual(expert["findings"][1]["state"], "supported")
        record["groups"].append(dict(group, window="L,C", candidates=["d"]))
        record["observations"].append(dict(record["observations"][2], group=1, id="Other", value="10"))
        expert = self.flow("plan", *opts, *self.authorize(record))["expert"]
        for row in expert["findings"][1:]:
            self.assertEqual(row["state"], "conflict")
            self.assertEqual(row["conflicts"]["want"], ["E1", "E3", "Other"])
        self.assertIn("SIG-03", expert["holds"]["prepare"])
        self.assertNotIn("absent", json.dumps(public(expert)))

    def test_oversize_shared_conflicts_stop_before_expanding_candidates(self):
        ports = [f"p{i}" for i in range(64)]
        self.write("rtl/chip.sv", f"module chip(input sysclk, {', '.join(ports)}); endmodule\n")
        opts = [*self.args, "--top", "chip"]
        record = self.expert(*opts)
        record["groups"] = [dict(record["groups"][0], window=f"F,w{i}", candidates=ports)
                            for i in range(64)]
        record["observations"] = [
            dict(record["observations"][0], group=i, candidate=port, id=f"E{i}_{port}",
                 value="01" if i % 2 else "11")
            for i in range(64) for port in ports
        ]
        with patch("dft_agent.checks.mapping._finding") as expand:
            with self.assertRaisesRegex(InputError, "引用"):
                assess(record, record["subject"], ["rtl.drc"], {})
            expand.assert_not_called()
        error = self.flow("build", *opts, *self.authorize(record), status=1)
        self.assertIn("引用", error["error"])
        self.assertFalse(self.out.exists())
