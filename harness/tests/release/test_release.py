"""Release tests use disposable snapshots only. Never approve with a release engine."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from dft_agent.core import resources
from dft_agent.runs import qualification as q

from tests import samples
from tests.runs import test_history
from tests.runs.test_supervision import BINARY, LocalPilot, sha

ENGINE = BINARY.parents[1] / "release/dft-supervisor"
KNOWLEDGE_REFERENCES = [
    "references/index.md", "references/tessent/commands.md", "references/tessent/versions.md",
    "references/tessent/shell-basics.md", "references/tessent/common-errors.md",
    "references/methodology/scan.md", "references/methodology/atpg.md", "references/methodology/occ.md",
    "references/methodology/edt.md", "references/methodology/mbist.md", "references/methodology/ijtag.md",
    "references/methodology/ssn.md", "references/methodology/multi-die.md",
    "references/debug/drc.md", "references/debug/waveform-x.md", "references/debug/first-miscompare.md",
    "references/debug/coverage.md", "references/debug/chain-debug.md", "references/debug/debug-playbooks.md",
    "references/handoff/block-delivery.md", "references/handoff/eco-recheck.md",
    "references/handoff/signoff-checklist.md",
]


class KnowledgePackRelease(unittest.TestCase):
    def test_cli_package_contains_every_knowledge_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "dft.pyz"
            proc = subprocess.run(
                [sys.executable, "-IB", resources.HOME / "build.py", "--cli-only", "--out", out],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with zipfile.ZipFile(out) as app:
                for relative in KNOWLEDGE_REFERENCES:
                    self.assertIn("skills/tessent-dft-assistant/" + relative, app.namelist())


def package(out, rc=0):
    p = subprocess.run([sys.executable, "-B", resources.HOME / "build.py", "--engine", ENGINE,
                        "--out", out], capture_output=True)
    if p.returncode != rc:
        raise AssertionError(p.stderr)


@unittest.skipUnless(ENGINE.exists(), "build release for installation tests")
class Release(unittest.TestCase):
    def test_linux_bundle_does_not_embed_packaging_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = resources.HOME.parent / "packaging/release.sh"
            env = dict(PATH="/usr/bin:/bin", LANG="C.UTF-8", HOME=tmp, TMPDIR=tmp, DFT_PYTHON=sys.executable)
            build = subprocess.run([script, root / "dist", ENGINE], cwd=root, env=env,
                                   capture_output=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stderr)
            bundle, = (root / "dist").glob("*.tar.gz")
            with bundle.open("rb") as f:
                self.assertEqual(f.read(8)[4:], bytes(4), "gzip must not record the wall clock")

    def test_root_launcher_prefers_the_moved_pair_and_exports_portable_host_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            install = base / "original"
            install.mkdir()
            shutil.copy2(resources.HOME.parent / "dft", install / "dft")
            package(install / "console")
            runtime = install / "runtime/env/bin"
            runtime.mkdir(parents=True)
            (runtime / "python").symlink_to(sys.executable)
            moved = install.rename(base / "新位置 Agent")
            design = base / "独立工程"
            design.mkdir()
            entry = design / "dft"
            entry.symlink_to(moved / "dft")
            (design / "dft.pyz").write_text("raise RuntimeError('wrong archive')")
            env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": str(design)}
            check = subprocess.check_output([entry, "doctor"], cwd=design, env=env, timeout=20)
            self.assertTrue(json.loads(check)["pair_compatible"])
            subprocess.run(
                [entry, "connect", "--example", "--out", "hosts"],
                capture_output=True, cwd=design, env=env, check=True, timeout=20,
            )
            pi = json.loads((design / "hosts/.pi/mcp.json").read_bytes())["mcpServers"]["dft"]
            claude = json.loads((design / "hosts/.mcp.json").read_bytes())["mcpServers"]["dft"]
            codex = (design / "hosts/.codex/config.toml").read_text(encoding="utf-8")
            self.assertEqual(claude["type"], "stdio")
            self.assertEqual(claude["command"], pi["command"])
            self.assertEqual(claude["args"], pi["args"])
            for value in (str(moved / "console/dft.pyz"), str(moved / "runtime/env/bin/python")):
                self.assertIn(value, [pi["command"], *pi["args"]])
                self.assertIn(value, codex)
            self.assertNotIn(str(install), codex)
            self.assertNotIn(str(design), codex)
            self.assertEqual({f.name for f in moved.iterdir()}, {"console", "dft", "runtime"})

    def test_installed_context_and_recovery(self):
        from tests.console import test_light_terminal
        from tests.console.test_light_prompt import DETAIL

        with tempfile.TemporaryDirectory() as tmp:
            install = Path(tmp) / "安装 路径"
            subprocess.run([sys.executable, "-B", resources.HOME / "build.py", "--engine", ENGINE,
                            "--cli-only", "--out", install], capture_output=True, check=True)
            with zipfile.ZipFile(install / "dft.pyz") as content:
                for name in ("dft_agent/core/watch.py", "dft_agent/console/facts.py", "dft_agent/console/prompt.py", "dft_agent/console/tty.py",
                             "dft_agent/eda/questa.py", "dft_agent/diagnostics/coverage.py"):
                    self.assertEqual(content.read(name), (resources.HOME / name).read_bytes())
            with patch.object(test_light_terminal, "LAUNCH", install / "dft"):
                terminal = test_light_terminal.PromptTerminal()
                terminal.setUp()
                self.addCleanup(terminal.doCleanups)
                path = terminal.home / "native.log"
                path.write_text("// command: set_drc_handling C4 ignore\n" + DETAIL)
                path.with_suffix(".exit").write_text("139")
                start = terminal.start("--log", path, "-q", "C4-2")
                for field in ("忽略", "139", "C4-2", "报错端 L7"):
                    self.assertIn(field, start)
                terminal.send("去 Tessent\r")
                self.assertIn("C4-2", terminal.until("展开路径"))
                terminal.send("规划 Flow top=wrong top=second RTL EDT\r")
                terminal.until("冲突")
                terminal.send("规划 Flow top=correct RTL EDT\r")
                terminal.until("仅预览")
                terminal.send("生成命令\r")
                self.assertIn("--top correct --input rtl", terminal.until("review-01"))
                terminal.finish()
                self.assertFalse((terminal.home / "review-01").exists())
            for name, text in (("CONSOLE.md", "恢复输入"), ("EDA.md", "跨文件"),
                               ("VALIDATION.md", "site-review.json"), ("QUICKSTART.md", "sim.transition")):
                self.assertIn(text, (install / name).read_text(encoding="utf-8"))
            guide = (install / "EDA.md").read_text(encoding="utf-8")
            self.assertIn("/opt/dft/console", guide)
            self.assertNotIn(str(resources.HOME.parent), guide)
            self.assertEqual((install / "VALIDATION.md").read_bytes(), (resources.HOME / "VALIDATION.md").read_bytes())

    def test_installed_prompt_and_native_helpers(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            install = Path(tmp)/"离线 控制台"
            runtime = Path(tmp)/"空目录"
            runtime.mkdir()
            subprocess.run([sys.executable, "-B", resources.HOME/"build.py", "--engine", ENGINE, "--cli-only",
                            "--out", install], capture_output=True, check=True)
            sums = (install / "SHA256SUMS").read_text().splitlines()
            for name in ("LICENSE", "THIRD_PARTY_NOTICES.txt", "fonts/LICENSE-APACHE", "fonts/NOTICE"):
                root = resources.HOME if name.startswith("fonts/") else resources.HOME.parent
                self.assertEqual((install / name).read_bytes(), (root / name).read_bytes())
                self.assertIn(f"{sha(install / name)}  {name}", sums)
            for name in ("EDA.md", "eda/common.tcl", "eda/tessent.tcl", "eda/questa.tcl"):
                self.assertTrue((install/name).is_file(), name)
                self.assertIn(name, (install/"SHA256SUMS").read_text())
            with zipfile.ZipFile(install/"dft.pyz") as z:
                for name in ("dft_agent/eda/session.py", "dft_agent/eda/store.py", "dft_agent/eda/tessent.py", "dft_agent/eda/questa.py",
                             "dft_agent/console/tty.py", "dft_agent/console/prompt.py", "dft_agent/console/facts.py"):
                    self.assertIn(name, z.namelist())
                self.assertFalse([name for name in z.namelist() if name.endswith((".html",".js",".css"))])
            env = {**os.environ, "DFT_PYTHON":sys.executable, "DISPLAY":"", "HOME": str(runtime)}
            for args in (["--plain"],["wave-record","--help"],["doctor"]):
                subprocess.run([install/"dft", *args], cwd=runtime, capture_output=True, check=True, env=env)
            self.assertEqual(list(runtime.iterdir()), [])

    def test_installed_tcl_with_non_ascii_path_and_no_display(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("Tcl interpreter unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            install = Path(tmp)/"芯片 工具"
            package(install)
            for tool in ("tessent", "questa"):
                t = tkinter.Tcl()
                t.call("source", str(install/"eda"/(tool+".tcl")))
                self.assertEqual(t.eval("set ::dft_native::tool"),tool)
                self.assertEqual(t.eval("set ::dft_native::root"),str(install))
                self.assertIn("dft_focus", t.eval("info commands dft_focus"))
                error = "Invalid DFT record" if tool == "tessent" else "Expected one offline WLF"
                with self.assertRaisesRegex(tkinter.TclError, error):
                    t.call("::dft_native::exchange","register", "bad; quit")

    def test_portable_and_honest(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, out = Path(tmp)/"first", Path(tmp)/"standalone"
            package(first)
            package(first, 1)
            package(out)
            self.assertEqual((first/"SHA256SUMS").read_bytes(), (out/"SHA256SUMS").read_bytes())
            shutil.rmtree(first)
            subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=out, check=True, capture_output=True)
            self.assertNotIn(b"DFT_TEST_CONTROL", (out/"dft-supervisor").read_bytes())
            with zipfile.ZipFile(out/"dft.pyz") as z:
                self.assertFalse([n for n in z.namelist() if n.startswith(("test_", "runs/"))
                                  or n.endswith((".v", ".log", ".key", ".pyz"))])
            def cli(*args):
                return json.loads(subprocess.check_output([sys.executable, "-I", "-B", "dft.pyz", *args],
                                                          cwd=out, env={"PATH": "/no-cargo"}))
            self.assertTrue(cli("doctor")["pair_compatible"])
            snapshot = test_history.History()
            snapshot.setUp()
            self.addCleanup(snapshot.doCleanups)
            snapshot.project()
            self.assertTrue(cli("verify", snapshot.run_dir)["complete"])
            self.assertFalse(cli("qualify", "--records", snapshot.root, "--release", "2025.4")["pilot"])
            for name in ("flat", "tam", "chiplet", "hybrid"):
                self.assertTrue(cli("plan", "-p", "examples/"+name+".json")["synthetic"])
            for name, count in [("stack", 12), ("ssn", 15)]:
                base = samples.design(self, name)
                self.assertEqual(len(cli("plan", "-p", name, "--root", base)["stages"]), count)
            index = out/"site-review.json"
            report = out/"tam.review.md"
            report.write_text("reviewed fixture")
            report.chmod(0o600)
            def review():
                versions = json.loads((out/"versions.json").read_bytes())
                index.write_text(json.dumps(dict(schema=1, checker_sha256=sha(out/"dft.pyz"),
                    engine_sha256=versions["engine_sha256"], runs=[], replays={"tam":sha(report)})))
                index.chmod(0o600)
                return cli("qualify", "--records", out, "--release", "2025.4")["replays"]
            self.assertEqual(review(), ["tam"])
            report.write_text("modified")
            self.assertFalse(cli("qualify", "--records", out, "--release", "2025.4")["replays"])
            (out/"dft-supervisor").unlink()
            self.assertFalse(cli("doctor")["pair_compatible"])
            self.assertFalse(cli("qualify", "--records", out, "--release", "2025.4")["pilot"])
            self.assertTrue(cli("plan", "-p", "examples/flat.json")["synthetic"])

    def test_release_requires_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"package"
            package(out)
            (out/"versions.json").unlink()
            # Trap execv before loading the real pair. Never enter its control path.
            trap = """
import os, sys
sys.path.insert(0, "dft.pyz")
os.execv = lambda *args: sys.exit(99)
from dft_agent.cli import main as agent
sys.exit(agent.main())
"""
            for action in ("approve", "run"):
                p = subprocess.run([sys.executable, "-I", "-B", "-c", trap, action, "--plan", "dummy"],
                                   cwd=out, capture_output=True)
                self.assertEqual(p.returncode, 1)
                self.assertIn(b"unsafe installation", p.stderr)

    def test_reviewed_snapshot(self):
        # Entire fixture including the installation is ephemeral. No authorization or EDA.
        with tempfile.TemporaryDirectory() as tmp:
            out, folder = Path(tmp)/"install", Path(tmp)/"records/mock"
            package(out)
            folder.mkdir(parents=True)
            checker = sha(out/"dft.pyz")
            stages, records, upstream = [], [], {}
            for sid, n in (("01", 2), ("02", 6)):
                attempt = folder / f"attempts/{sid}/1-fixture"
                case = attempt/"case"
                case.mkdir(parents=True)
                (case/"job").write_text("fixture only")
                (case/(sid+".icl")).write_text("test output")
                (attempt/"tool.log").write_text(
                    f"Tessent Shell 2025.4\n// command: set_current_design hub\nStarting {n} simulations\n"
                    f"unscheduled 0 queued 0 running 0 pass {n} fail 0\n// command: exit\n")
                stages.append(dict(id=sid, script="job", script_sha256=sha(case/"job"), tool="tessent",
                                   needs=["01"] if sid=="02" else [], reads=[], writes=[sid+".icl"],
                                   checks=dict(design="hub", sims=n, outputs=[sid+".icl"])))
            test_history.save(folder/"plan.json", dict(schema=1, run_id="mock", stages=stages,
                              synthetic=False, checker_sha256=checker))
            plan_hash = sha(folder/"plan.json")
            for stage in stages:
                sid = stage["id"]
                attempt = folder / f"attempts/{sid}/1-fixture"
                common = dict(schema=1, stage_id=sid, attempt=1, token="fixture",
                              run_id="mock", plan_sha256=plan_hash)
                receipt = dict(common, native_exit=0, signal=None, log_sha256=sha(attempt/"tool.log"),
                               finished_at=int((attempt/"tool.log").stat().st_mtime)+1)
                test_history.save(attempt/"receipt.json", receipt)
                test_history.save(attempt/"manifest.json", dict(common, inputs={}, upstream=upstream,
                    started_ns=1, files={sid+".icl":sha(attempt/"case"/(sid+".icl"))}))
                manifest = sha(attempt/"manifest.json")
                records.append(dict(common, id=sid, job_state="finished", receipt=receipt, rule_version=1,
                                    manifest_sha256=manifest, upstream=upstream, inputs={}, status="PASS"))
                upstream = {sid: manifest}
            test_history.save(folder/"published.json", dict(schema=1, run_id="mock", plan_sha256=plan_hash,
                              stages=records, job_state="finished"))
            approved = dict(category="stack", run_id="mock", release="2025.4",
                            pilot_inputs=dict(design="hub", simulations={"01": 2, "02": 6}), plan_sha256=plan_hash,
                            published_sha256=sha(folder/"published.json"))
            index = out/"site-review.json"
            site = dict(schema=1, checker_sha256=checker, engine_sha256=sha(out/"dft-supervisor"),
                        runs=[approved], replays={})
            def result():
                test_history.save(index, site)
                index.chmod(0o600)
                return json.loads(subprocess.check_output([sys.executable, "-I", "-B", "dft.pyz", "qualify",
                    "--records", folder.parent, "--release", "2025.4"], cwd=out))
            self.assertTrue(result()["stack_pilot"])
            log = attempt/"tool.log"
            log.write_text("other attempt")
            self.assertFalse(result()["stack_pilot"])
            for key in q.REPLAYS:
                report = out/(key+".review.md")
                report.write_text("same report")
                report.chmod(0o600)
                site["replays"][key] = sha(report)
            self.assertFalse(result()["replays"])


@unittest.skipUnless(ENGINE.exists() and BINARY.exists(), "build release and debug")
class OfflineJob(LocalPilot):
    def test_offline_short_job(self):
        package(self.base/"install")
        # Use only the debug supervisor in an isolated PTY fixture.
        # Legacy unmarked archive is reserved here for the debug control path.
        plan = self.freeze_plan([("one", [], ":")])
        self.approve(plan)
        self.assertEqual(self.invoke("run", "--plan", plan)["stages"][0]["status"], "PASS")
        self.cli[-1] = str(self.base/"install/dft.pyz")
        self.assertTrue(self.invoke("verify", self.run_dir)["complete"])
        self.assertFalse(self.invoke("qualify", "--records", self.run_dir.parent,
                                     "--release", "2025.4")["pilot"])


class Qualification(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.records, self.reviews, self.runs = [], [], {}
        for name, stages in [("flat", ["flat.insert"]), ("ssn", q.SSN_STAGES), ("stack", ["01", "02"])]:
            folder = self.base/name
            folder.mkdir()
            self.records.append(dict(schema=1, directory=str(folder)))
            steps, rows = [], []
            for i, sid in enumerate(stages):
                tool = {"core.dc": "dc", "core.sim": "questa"}.get(sid, "tessent")
                stage = dict(id=sid, tool=tool, script="insert.do", script_sha256="e"*64,
                             needs=stages[max(0,i-1):i],
                             reads=["cell.db"], checks={"outputs": ["cell.icl"]})
                steps.append(stage)
                row = dict(id=sid, status="PASS", recorded="PASS", exit=0, tessent="2025.4",
                           artifacts={"cell.icl": "a"*64, "cell.tcd": "c"*64}, checked_drc=True,
                           stage_design={"ssn":"filter_unit","flat":"logic_shell","stack":"hub"}[name],
                           simulations=[[0,0,0,2 if sid in ("core.insert","01") else 6,0]], transcripts={str(n): {} for n in range(5)},
                           vector_hash_origin="generation")
                if sid in q.SSN_STAGES[4:6]:
                    fault = sid.split(".")[1]
                    mode = "filter_" + fault
                    bench = sid+".v"
                    stage["checks"].update(mode=mode, fault_model=fault, benches=[bench], vector_format="single")
                    row.update(mode=mode, fault_model=fault, atpg_test_patterns=50,
                               artifacts={bench:"b"*64, bench+".0.vec":"f"*64})
                if sid == "core.sim":
                    inputs = {k:v for r in rows[4:6] for k,v in r["artifacts"].items()}
                    stage["reads"] = list(inputs)
                    row["evidence_ids"] = [k+"#"+v for k,v in inputs.items()]
                rows.append(row)
            plan = dict(schema=1, run_id=name, synthetic=False, checker_sha256="a"*64, stages=steps,
                        baseline={"root": "/verified/site/cpu"}, input_manifest={"cell.db": "b"*64})
            (folder/"plan.json").write_text(json.dumps(plan))
            (folder/"published.json").write_text(name)
            self.reviews.append(dict(run_id=name, category=name, release="2025.4",
                                     plan_sha256=sha(folder/"plan.json"), published_sha256=sha(folder/"published.json"),
                                     library="cell.db" if name=="ssn" else ""))
            if name == "flat":
                self.reviews[-1]["source_root"] = "/verified/site/cpu"
                pins = dict(design="logic_shell", script="insert.do", script_sha256="e"*64, icl="cell.icl")
            elif name == "stack":
                pins = dict(design="hub", simulations={"01": 2, "02": 6})
            else:
                pins = dict(design="filter_unit", modes=dict(stuck="filter_stuck", transition="filter_transition"),
                            simulations={"core.insert": 2, "core.icl": 6, "core.sim": 5})
            self.reviews[-1]["pilot_inputs"] = pins
            self.runs[folder] = dict(run_id=name, plan_sha256=sha(folder/"plan.json"), stages=rows,
                                     attempts=rows, differences=[], job_state="finished",
                                     request=dict(complete=True), complete=True)
        self.review = dict(schema=1, checker_sha256="a"*64, runs=self.reviews,
                           replays=["tam", "chiplet", "hybrid", "retarget-pass", "simulation-incomplete"])

    def test_untrusted(self):
        old = [dict(status="PASS", real=True, synthetic=False, release="2025.4")]
        self.assertFalse(q.matrix(old, "2025.4")["pilot"])
        self.assertEqual(q.matrix(old, "2025.4")["2.5D"], "未完成真实 EDA 验证")

    def test_flat_pilot_requires_the_reviewed_source_directory(self):
        record = self.reviews[0]
        self.assertEqual(record["category"], "flat")
        with patch.object(q, "_review", return_value=self.review), patch.object(q, "read_run", self.runs.get):
            def pilot():
                return q.matrix(self.records, "2025.4")["flat_pilot"]

            with patch.dict(record):
                record.pop("source_root", None)
                self.assertFalse(pilot())
            for root in ("", ".", "/", "cpu", "/another/site", "/approved/../cpu", None):
                with self.subTest(root=root), patch.dict(record, source_root=root):
                    self.assertFalse(pilot())
            self.assertTrue(pilot())

    def test_site_pilot_requires_independent_design_inputs(self):
        with patch.object(q, "_review", return_value=self.review), patch.object(q, "read_run", self.runs.get):
            for review in self.reviews:
                original = review["pilot_inputs"]
                for key in original:
                    with self.subTest(category=review["category"], key=key), patch.dict(original):
                        original.pop(key)
                        self.assertFalse(q.matrix(self.records, "2025.4")["pilot"])
                with patch.dict(original, design="different_design"):
                    self.assertFalse(q.matrix(self.records, "2025.4")["pilot"])
            counts = next(r for r in self.reviews if r["category"] == "ssn")["pilot_inputs"]["simulations"]
            for stage in counts:
                for wrong in (True, 0, -1, 99):
                    with self.subTest(stage=stage, count=wrong), patch.dict(counts, {stage: wrong}):
                        self.assertFalse(q.matrix(self.records, "2025.4")["pilot"])
            for key, value in [("script_sha256", None), ("script_sha256", "f"*64), ("icl", "../cell.icl"), ("script", "wrong.do")]:
                with patch.dict(self.reviews[0]["pilot_inputs"], {key: value}):
                    self.assertFalse(q.matrix(self.records, "2025.4")["flat_pilot"])

    def test_pilot(self):
        with patch.object(q, "_review", return_value=self.review), patch.object(q, "read_run", self.runs.get):
            def check(records=None, release="2025.4"):
                return q.matrix(records or self.records, release)
            self.assertTrue(check()["pilot"])
            self.assertFalse(check()["flat_full"])
            self.assertFalse(check(release="2026.1")["pilot"])
            self.assertFalse(check(self.records+self.records)["pilot"])
            self.assertFalse(check(self.records[1:])["pilot"])
            flat = self.runs[self.base/"flat"]
            for target, key, value in [
                (self.runs[self.base/"ssn"]["stages"][5], "mode", "filter_stuck"),
                (self.runs[self.base/"ssn"]["stages"][5], "fault_model", "stuck"),
                (self.runs[self.base/"ssn"]["stages"][6], "evidence_ids", ["unrelated.vec#"+"f"*64]),
                (flat,"plan_sha256","b"*64), (flat,"job_state","uncertain"),
                (flat["stages"][0],"simulations",[]), (flat["stages"][0],"exit",None),
                (flat["stages"][0],"tessent","2026.1"), (flat["stages"][0],"artifacts",{}),
                (self.review,"replays",[]), (self.reviews[1],"library","unapproved.db"),
                (self.runs[self.base/"stack"]["stages"][1],"simulations",[[0,0,0,3,0]])]:
                with self.subTest(key=key), patch.dict(target, {key:value}):
                    self.assertFalse(check()["pilot"])
            (self.base/"ssn/published.json").write_text("stale")
            self.assertFalse(check()["pilot"])

    def test_full_roles_and_mixed_sources(self):
        folder = self.base / "ssn"
        roles = dict(zip(q.FULL["ssn"], q.SSN_STAGES))
        self.reviews[1]["roles"] = roles
        with patch.object(q, "_review", return_value=self.review), patch.object(q, "read_run", self.runs.get):
            def check():
                return q.matrix(self.records, "2025.4")["ssn_full"]
            self.assertFalse(check())  # Core-only cannot stand in for top and other cores.
            plan = json.loads((folder/"plan.json").read_bytes())
            for role in roles:
                sid = "additional."+role
                roles[role] = sid
                plan["stages"].append(dict(id=sid, tool="tessent"))
                row = dict(self.runs[folder]["stages"][0], id=sid)
                self.runs[folder]["stages"].append(row)
            (folder/"plan.json").write_text(json.dumps(plan))
            self.reviews[1]["plan_sha256"] = self.runs[folder]["plan_sha256"] = sha(folder/"plan.json")
            self.assertFalse(check())  # disconnected copies
            with patch.dict(roles, top=roles["other_cores"]):
                self.assertFalse(check())
            with patch.dict(self.runs[folder], complete=False):
                self.assertFalse(check())
            with patch.dict(self.runs[folder], attempts=self.runs[self.base/"stack"]["stages"]):
                self.assertFalse(check())
            with patch.dict(self.review, runs=self.reviews + [self.reviews[1]]):
                self.assertFalse(check())
            (folder/"plan.json").write_text("{}")
            self.assertFalse(check())

    def test_role_evidence(self):
        for category, names in q.FULL.items():
            with self.subTest(category=category):
                roles = {role: "flat.insert" if role=="insert" else role for role in names}
                review = dict(roles=roles, configuration="wafer",
                              instances={"instance1":"T/u1", "instance2":"T/u2"},
                              directions={k:[k+".A", k+".B"] for k in q.DIRECTIONS.get(category, ())})
                stages, rows = {}, {}
                pilots = {"stack":["02"], "ssn":["core.scan", "core.stuck", "core.transition"]}
                for sid in pilots.get(category, []) + list(roles.values()):
                    bench = sid+".v"
                    files = {bench:"a"*64}
                    checks = dict(outputs=[bench])
                    if sid in q.PATTERNS[category] or sid in ("core.stuck", "core.transition"):
                        checks.update(benches=[bench], vector_format="single")
                        files[bench+".0.vec"] = "b"*64
                    stages[sid] = dict(tool="dc" if sid=="synthesis" else "tessent",
                                       configuration="wafer", checks=checks, needs=[], reads=[])
                    rows[sid] = dict(artifacts=files, vector_hash_origin="generation", evidence_ids=[],
                                     simulations=[[0,0,0,2,0]], atpg_test_patterns=10)
                for a,b in q.TRANSFERS[category]:
                    src, dst = a[1:] if a.startswith("@") else roles[a], roles[b]
                    stages[dst]["needs"].append(src)
                    for path, digest in rows[src]["artifacts"].items():
                        stages[dst]["reads"].append(path)
                        rows[dst]["evidence_ids"].append(path+"#"+digest)

                def full():
                    return q._full(category, review, dict(complete=True), rows, stages)

                self.assertTrue(full())
                pattern = rows[q.PATTERNS[category][0]]
                with patch.dict(pattern, vector_hash_origin="verification_only"):
                    self.assertFalse(full())
                with patch.dict(stages[dst], needs=[]):
                    self.assertFalse(full())
                with patch.dict(rows[dst], evidence_ids=[]):
                    self.assertFalse(full())
                with patch.dict(stages[dst], configuration="other"):
                    self.assertFalse(full())
                for flag in ("sampled", "fault_injection"):
                    with patch.dict(stages[dst]["checks"], {flag:True}):
                        self.assertFalse(full())
                if review["directions"]:
                    with patch.dict(review, directions={}):
                        self.assertFalse(full())
