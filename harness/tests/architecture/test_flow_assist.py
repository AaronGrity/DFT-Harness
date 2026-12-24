"""A missed model tool call must not hide a scoped decision or widen disclosure."""
import json
import shutil
import subprocess
import unittest

from tests.architecture import test_codex_setup
from tests.flow.review_samples import review, save
from tests.flow.test_prepare import design
from dft_agent.core.records import sha

QUESTION = "当前工程 rtl.drc 选的 scan_en 是否合适，有唯一推荐端口吗，能准备作业吗？"


class Assist(unittest.TestCase):
    setUp = test_codex_setup.CodexSetup.setUp
    cli = test_codex_setup.CodexSetup.cli
    setup = test_codex_setup.CodexSetup.setup

    def project(self):
        root = self.root / "chip '$(touch injected)'"
        args = design(root)
        info = self.cli("flow", "plan", *args, "--format", "json")
        subject = dict(design="chip", instance="chip", version="rev3", topology="flat",
                       release="2026.1", sources=sha(info["discovery"]["sources"]))
        self.root = root
        self.config = root / ".codex/config.toml"
        self.record = review(subject, "required")
        self.spec = self.home / "chosen.json"
        self.path = self.home / "review.json"
        self.choices = dict(top="chip", level="chip", version="rev3", release="2026.1", topology="flat",
                            manufacture="wafer", input="rtl", features=["scan"], signals={"scan_en": "clk"})
        return self.save()

    def save(self):
        save(self.spec, self.choices)
        self.pin = save(self.path, self.record)
        return ["--spec", self.spec, "--expert-review", self.path, "--expert-sha256", self.pin]

    def register(self, *opts):
        return self.setup("--project", "--flow", "--auto-check", "--flow-spec", self.spec,
                          "--flow-review", self.path, "--flow-review-sha256", self.pin, *opts)

    def hook(self, command, prompt=QUESTION, **changes):
        event = dict(hook_event_name="UserPromptSubmit", cwd=str(self.root), prompt=prompt)
        event.update(changes)
        p = subprocess.run(["/bin/sh", "-c", command], cwd=self.root, env=self.env,
                           input=json.dumps(event), text=True, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.root / "injected").exists())
        return json.loads(p.stdout) if p.stdout else {}

    def ask(self, *options, question=QUESTION):
        return self.cli("flow", "assist", "--root", self.root, "--question", question, *options)

    def test_protocol_changes_recompute_the_selected_decision_and_position(self):
        a = self.ask(*self.project())
        self.assertEqual(a["choices"], {"scan_en": "d"})
        self.assertEqual(a["selected"], {"scan_en": "clk"})
        self.assertEqual(a["holds"], {"build": [], "prepare": ["SIG-03"]})
        self.assertEqual(a["missing"], ["expert.prepare.SIG-03", "job_directory"])
        self.assertEqual(a["findings"][0]["violation_at"], 3)
        self.assertFalse(a["execution_authorized"] or a["signoff_granted"])
        self.assertIn("scan_en=d", a["summary"])
        for row in self.record["observations"]:
            if row["field"] == "want":
                row["value"] = "0111"
        b = self.ask(*self.save())
        self.assertEqual(b["choices"], {"scan_en": "clk"})
        self.assertEqual(b["holds"]["prepare"], [])
        self.assertEqual(b["missing"], ["job_directory"])
        self.assertNotIn("violation_at", b["findings"][0])

    def test_hook_keeps_selected_evidence_recommendation_and_job_state_distinct(self):
        self.project()
        self.register()
        text = self.config.read_text()
        command = json.loads(text.split("[[hooks.UserPromptSubmit.hooks]]")[1].split('command = ')[1].splitlines()[0])
        response = self.hook(command)
        context = response["hookSpecificOutput"]["additionalContext"]
        fields = json.loads(context.splitlines()[1])
        self.assertEqual(fields["choices"], {"scan_en": "d"})
        self.assertEqual(fields["selected"], {"scan_en": "clk"})
        self.assertEqual(fields["selected_findings"], [
            dict(role="scan_en", candidate="clk", rule="SIG-03", state="refuted", evidence_ref="G0", violation_at=3)
        ])
        self.assertIn("scan_en=clk SIG-03 G0 有反例", response["systemMessage"])
        self.assertEqual(fields["preparation_state"], "blocked")
        self.assertIn("job_directory", fields["missing"])
        self.assertNotIn("0111", context)
        self.assertNotIn(str(self.home), context)

    def test_required_checks_and_local_card_share_the_review_decision(self):
        self.project()
        self.choices["signals"]["scan_en"] = "d"
        self.record["groups"][0].update(level="verified", action="advise")
        opts = [*self.save(), "--require-review", "scan_en=SIG-03", "--out", ".draft", "--job-out", ".job"]
        result = self.ask(*opts)
        self.assertEqual(result["next_check"], dict(action="obtain_required_review", requirement="scan_en=SIG-03"))
        self.assertEqual(result["preparation_state"], "blocked")
        self.register("--flow-require-review", "scan_en=SIG-03", "--flow-window-checks")
        cmd = self.config.read_text().split("[[hooks.UserPromptSubmit.hooks]]")[1].split('command = ')[1]
        hook = self.hook(json.loads(cmd.splitlines()[0]))
        self.assertIn("required.scan_en=SIG-03", hook["systemMessage"])
        card = subprocess.run([*self.cmd, "flow", "assist", "--root", self.root, "--question", QUESTION,
                               *opts, "--format", "openui"], cwd=self.root, env=self.env, capture_output=True,
                              text=True, check=True, timeout=15).stdout
        self.assertTrue(card.startswith("root = Card("))
        self.assertIn("required.scan_en=SIG-03", card)
        self.assertNotIn(self.pin, card)
        self.assertNotIn("0111", card)
        self.assertNotIn(str(self.home), card)

    def test_reset_windows_keep_real_counterexample_and_missing_observation_separate(self):
        self.project()
        self.choices["signals"] = {"reset":"d"}
        self.record["groups"][0].update(role="reset", rule="SIG-06", candidates=["d"])
        self.record["observations"] = [
            dict(id=f"w{i}", group=0, candidate="d", field=k, origin="logic", value=v, ref="a"*64)
            for i,(k,v) in enumerate([("model","or_n"),("shift","1?"),("follow","11")])]
        q = "检查本工程的复位信号。"
        view = self.ask(*self.save(), question=q)
        row = view["findings"][0]
        self.assertEqual(row["windows"], {"shift":"unknown","follow":"refuted"})
        self.assertEqual(row["missing_window"], "shift")
        self.assertEqual(view["next_check"]["violation_window"], "follow")
        self.assertNotIn("1?", str(view))
        self.record["observations"][1]["value"] = "11"
        self.record["observations"][2]["value"] = "01"
        ok = self.ask(*self.save(), question=q)
        self.assertEqual(ok["findings"][0]["state"], "supported")
        self.assertEqual(ok["findings"][0]["windows"], {"shift":"supported","follow":"supported"})
        self.assertNotIn("violation_window", ok["findings"][0])

    def test_supported_input_cannot_override_an_unavailable_job_directory(self):
        self.project()
        self.choices["signals"]["scan_en"] = "d"
        opts = self.save()
        view = self.ask(*opts)
        self.assertEqual(view["choices"], {"scan_en": "d"})
        self.assertEqual(view["preparation_state"], "blocked")
        self.assertIn("当前不能准备作业", view["summary"])
        view = self.ask(*opts, "--out", ".draft", "--job-out", ".job")
        self.assertEqual(view["preparation_state"], "review_required")
        self.assertIn("等待工程师复核", view["summary"])
        self.assertFalse(view["execution_authorized"])
        self.assertFalse(view["signoff_granted"])

    def test_reconnecting_disables_hook_without_dropping_flow_or_user_hooks(self):
        self.project()
        self.config.parent.mkdir()
        original = (b'[[hooks.SessionStart]]\n[[hooks.SessionStart.hooks]]\n'
                    b'type = "command"\ncommand = "echo hello"\n')
        self.config.write_bytes(original)
        self.register()
        self.assertTrue(self.cli("host", "--json")["hosts"]["codex"]["auto_check"])
        self.setup("--project", "--flow")
        self.assertFalse(self.cli("host", "--json")["hosts"]["codex"]["auto_check"])
        self.assertIn("dft_flow_plan", test_codex_setup.server(self.config, "dft_flow")["enabled_tools"])
        self.setup("--project", "--remove")
        self.assertEqual(self.config.read_bytes(), original)

    def test_missing_is_not_a_violation_and_masks_are_skipped(self):
        self.project()
        rows = self.record["observations"]
        for row in rows:
            if row["field"] == "want":
                row["value"] = "0-00"
        rows[1]["value"] = "?Z0X"
        a = self.ask(*self.save())
        self.assertEqual(a["findings"][0]["violation_at"], 4)
        self.assertEqual(a["findings"][0]["missing_at"], 1)
        rows[1]["value"] = "0Z?0"
        b = self.ask(*self.save())
        self.assertEqual(b["findings"][0]["missing_at"], 3)
        self.assertNotIn("violation_at", b["findings"][0])
        self.assertEqual(b["choices"], {})
        self.assertIn("缺测", b["summary"])
        rows.append(dict(rows[1], id="extra", value="0101"))
        c = self.ask(*self.save())
        self.assertEqual(c["findings"][0]["state"], "conflict")
        self.assertNotIn("violation_at", c["findings"][0])
        self.assertIn("冲突", c["summary"])

    def test_clock_witness_uses_one_row_and_never_merges_open_gates(self):
        self.project()
        self.choices["signals"] = {"test_clock": "clk"}
        self.record["groups"][0].update(rule="SIG-07", role="test_clock")
        self.record["observations"] = rows = []
        for candidate, paths in (("clk", [[1,0,1],[1,1,0]]), ("d", [[0,1,1],[1,1,1]])):
            for k,v in dict(stable=True, paths=paths, exhaustive=True).items():
                rows.append(dict(id="w"+str(len(rows)), group=0, candidate=candidate, field=k,
                                 origin="logic", value=v, ref="3"*64))
        view = self.ask(*self.save(), question="本工程的 test_clock 选对了吗？")
        self.assertEqual(view["choices"], {"test_clock": "d"})
        self.assertNotIn("witness_at", view["findings"][0])
        self.choices["signals"] = {"test_clock": "d"}
        view = self.ask(*self.save(), question="本工程的 test_clock 选对了吗？")
        self.assertEqual(view["findings"][0]["witness_at"], 2)

    def test_no_private_data_or_unchecked_override(self):
        self.project()
        g = self.record["groups"][0]
        g.update(source_kind="internal", candidates=["private_x","private_y"],
                 window="secret_a,secret_b,secret_c,secret_d")
        for row in self.record["observations"]:
            row["candidate"] = "private_x" if row["candidate"] == "clk" else "private_y"
        self.choices["signals"]["scan_en"] = "internal/private_x"
        denied = self.ask(*self.save(), question=QUESTION+" --stage top.run --out raw-secret -p other")
        self.assertEqual(denied["kind"], "guidance")
        self.assertNotIn("raw-secret", str(denied))
        self.assertNotIn("selected", denied)
        a = self.ask(*self.save())
        raw = json.dumps(a)
        for token in ("private_", "raw-secret", "secret_a", "top.run", "0111", "observations", self.pin):
            self.assertNotIn(token, raw)
        self.assertEqual(a["findings"], [])
        self.assertEqual(a["choices"], {})
        self.assertEqual(a["holds"]["prepare"], ["SIG-03"])
        self.assertIn("signals", a["coverage_gaps"])

    def test_no_site_evidence_or_stale_record_never_becomes_support(self):
        args = self.project()
        view = self.ask("--spec", self.spec)
        self.assertEqual(view["kind"], "unbound")
        self.assertEqual(view["choices"], {})
        self.assertIn("未绑定", view["summary"])
        self.path.write_text("{}")
        blocked = self.ask(*args)
        self.assertEqual(blocked["kind"], "blocked")
        self.assertNotIn("choices", blocked)
        self.assertNotIn(str(self.home), str(blocked))
        self.assertFalse(blocked["execution_authorized"])

    def test_ordinary_and_debug_questions_do_not_read_an_unavailable_project(self):
        missing = ["--spec", self.home / "not-there"]
        for q in ("介绍一下 Linux 的扫描工具", "帮我查一下明天的天气", "reset password", "scan the repo"):
            self.assertEqual(self.ask(*missing, question=q)["kind"], "unrelated")
        for q, topic in (("Tessent C4 违规怎么 debug", "drc"), ("IJTAG 网络怎么排查", "ijtag"),
                         ("MBIST 读回失败", "mbist"), ("OCC 捕获脉冲怎么查", "occ"),
                         ("EDT 通道", "edt"), ("scan chain 断链", "scan"),
                         ("ATPG coverage 掉了", "atpg"), ("分析波形 X", "wave")):
            view = self.ask(*missing, question=q)
            self.assertEqual(view["kind"], "guidance")
            self.assertIn(topic, view["topics"])
            self.assertTrue(view["next"])
            self.assertNotIn("choices", view)
        self.assertEqual(self.ask(*missing, question="只问原理，不读工程，scan_en 有什么用？")["kind"], "guidance")

    def test_opt_in_real_hook_survives_shell_quoting_and_is_reversible(self):
        self.project()
        self.register("--dry-run")
        self.assertFalse(self.config.exists())
        setup = self.register()
        self.assertTrue(setup["auto_check"])
        self.assertFalse(self.register()["changed"])
        self.assertTrue(self.cli("host","--json")["hosts"]["codex"]["auto_check"])
        text = self.config.read_text()
        command = json.loads(text.split("[[hooks.UserPromptSubmit.hooks]]")[1].split('command = ')[1].splitlines()[0])
        refused = self.hook(command, QUESTION+" untrusted-token")
        self.assertNotIn("untrusted-token", str(refused))
        self.assertNotIn("scan_en=d", str(refused))
        answer = self.hook(command, QUESTION)
        result = answer["hookSpecificOutput"]
        self.assertEqual(result["hookEventName"], "UserPromptSubmit")
        self.assertIn("scan_en=d", answer["systemMessage"])
        self.assertIn(answer["systemMessage"], result["additionalContext"])
        self.assertIn("SIG-03", answer["systemMessage"])
        self.assertNotIn("untrusted-token", str(result))
        self.assertEqual(self.hook(command, "review my Python"), {})
        self.assertEqual(self.hook(command, cwd=str(self.home)), {})
        self.assertEqual(self.hook(command, hook_event_name="Stop"), {})
        self.spec.write_text("{}")
        blocked = self.hook(command)
        self.assertNotIn("scan_en=d", str(blocked))
        self.assertIn("核验失败", blocked["systemMessage"])
        self.setup("--project", "--remove")
        self.assertFalse(self.config.exists())

    def test_hook_is_never_installed_by_default_or_outside_project_flow(self):
        self.setup("--global", "--auto-check", rc=1)
        self.setup("--project", "--auto-check", rc=1)
        self.setup("--project", "--flow")
        self.assertNotIn("UserPromptSubmit", self.config.read_text())
        self.assertFalse(self.cli("host","--json")["hosts"]["codex"]["auto_check"])

    def test_refuses_conflicting_hook_toml_without_changing_the_project(self):
        self.config.parent.mkdir()
        for original in (b"hooks = {}\n", b"hooks.UserPromptSubmit = []\n",
                         b'[hooks]\n"UserPromptSubmit" = []\n', b"[hooks.UserPromptSubmit]\n"):
            with self.subTest(config=original):
                self.config.write_bytes(original)
                self.setup("--project", "--flow", "--auto-check", rc=1)
                self.assertEqual(self.config.read_bytes(), original)
                self.assertFalse(self.skill.exists())

    def test_allows_a_feature_flag_and_an_existing_prompt_hook(self):
        self.config.parent.mkdir()
        original = (b"[features]\nhooks = true\n[[hooks.UserPromptSubmit]]\n"
                    b'[[hooks.UserPromptSubmit.hooks]]\ntype = "command"\ncommand = "echo user"\n')
        self.config.write_bytes(original)
        self.setup("--project", "--flow", "--auto-check")
        self.assertEqual(self.config.read_text().count("[[hooks.UserPromptSubmit]]"), 2)
        self.setup("--project", "--remove")
        self.assertEqual(self.config.read_bytes(), original)

    def test_known_input_gaps_are_specific_and_auto_check_never_creates_outputs(self):
        self.project()
        opts = ["--out", ".draft", "--job-out", ".job"]
        result = self.ask(*opts)
        self.assertEqual(set(result["required_inputs"]), {"features", "release", "level", "version",
                                                          "manufacture", "topology"})
        self.assertIn("release", result["summary"])
        ready = self.ask(*opts, *self.save())
        self.assertEqual(ready["missing"], ["expert.prepare.SIG-03"])
        self.assertFalse((self.root / ".draft").exists())
        self.assertFalse((self.root / ".job").exists())

    def test_unrelated_text_negated_permissions_and_other_stage_do_not_trigger_inventory(self):
        missing = ["--spec", self.home / "unavailable"]
        for q in ("更新项目的扫描工具", "Scan engineering project files", "Dofile naming in Stata"):
            self.assertEqual(self.ask(*missing, question=q)["kind"], "unrelated")
        for q in ("不要读取本工程 rtl.drc，讲讲 scan_en", "Do not access the project, describe DFT flow",
                  "不访问项目，如何设置 scan_en", "仅解释 DFT flow", "Review die_b.rtl.drc scan_en in our design"):
            self.assertEqual(self.ask(*missing, question=q)["kind"], "guidance", q)
        view = self.ask(*self.project(), question="Is our selected scan_en supported?")
        self.assertEqual(view["choices"], {"scan_en":"d"})

    def test_affected_domains_include_an_evidence_request_and_counterexample(self):
        for topic in ("OCC", "EDT", "IJTAG", "MBIST", "scan chain"):
            view = self.ask(question="怎么排查 "+topic)
            probe = view["checks"][0]
            self.assertTrue(probe["evidence"] and probe["counterexample"])
            self.assertIn(probe["counterexample"], " ".join(view["next"]))
            self.assertNotIn("choices", view)

    def test_cropped_rows_retain_selected_counterexample_in_auto_check_only(self):
        self.project()
        original = self.record["groups"][0]
        for i in range(1, 35):
            self.record["groups"].append(dict(original, mode="mode"+str(i)))
            for r in self.record["observations"][:4]:
                self.record["observations"].append(dict(r, group=i, id=r["id"]+"_"+str(i)))
        out = self.ask(*self.save())
        self.assertTrue(out["partial"])
        self.assertEqual(out["holds"]["prepare"], ["SIG-03"])
        self.assertIn("SIG-03",out["summary"])
        self.assertIn("不完整",out["summary"])
        self.assertLessEqual(len(out["findings"]),32)

    def test_claude_hook_emitted_uninstalled_and_pinned(self):
        args = self.project()
        config = self.cli("flow","assist","--root",self.root,*args,"--emit-hook","claude")
        cmd = config["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        self.assertIn("scan_en=d", self.hook(cmd)["systemMessage"])
        self.assertFalse((self.root / ".claude").exists())
        self.spec.write_text("{}")
        self.assertIn("核验失败", self.hook(cmd)["systemMessage"])

    @unittest.skipUnless(shutil.which("node"), "Node required for Pi adapter")
    def test_pi_extension_calls_the_same_hook(self):
        args = self.project()
        p = subprocess.run([*self.cmd,"flow","assist","--root",self.root,*args,"--emit-hook","pi"],
                           env=self.env,cwd=self.root,capture_output=True,check=True,timeout=15)
        module = self.home / "hook.mjs"
        module.write_bytes(p.stdout)
        js = """
        import register from './hook.mjs'
        const fire = {}
        register({on:(event,cb)=>fire[event]=cb})
        const result = await fire.before_agent_start({prompt:"当前工程 rtl.drc 的 scan_en 选对了吗？"},
                                                     {cwd:process.argv[1]})
        console.log(JSON.stringify(result))
        """
        r = subprocess.run([shutil.which("node"),'--input-type=module','-e',js,str(self.root)],
                           cwd=self.home,env=self.env,capture_output=True,check=True,text=True,timeout=15)
        self.assertIn("scan_en=d",json.loads(r.stdout)["message"]["content"])
