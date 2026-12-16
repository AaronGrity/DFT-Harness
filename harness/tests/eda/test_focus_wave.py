"""Bound what can reach an already open Wave window. Synthetic receipts only."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dft_agent.console.prompt import Conversation
from dft_agent.console.workspace import Source, Workspace
from dft_agent.eda import questa as focus_wave
from dft_agent.eda.store import Store


def file_ref(path, line=None):
    out = dict(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if line:
        out["line"] = line
    return out


def manifest(base, *, first=True):
    wlf = base / "match.wlf"
    log = base / "sim.log"
    reference = base / "ref.log"
    wlf.write_bytes(b"synthetic offline data")
    log.write_text(
        "first line\n# DFT_MARK j1 divergence /tb/dut/value 1 15ns 0 1\n# DFT_MARK j1 reported /tb/dut/value 1 22ns 0 1\n"
    )
    reference.write_text("DFT_REF j1 /tb/dut/value 1 15ns 0\n")
    markers = {"reported": dict(time=22, unit="ns", expected="0", observed="1", proof=file_ref(log, 3))}
    if first:
        markers["divergence"] = dict(
            time=15,
            unit="ns",
            expected="0",
            observed="1",
            proof=file_ref(log, 2),
            reference=file_ref(reference, 1),
        )
    return dict(
        schema=1,
        project="sample",
        design="tb",
        revision="rev2",
        job="j1",
        dut="/tb/dut",
        signal="/tb/dut/value",
        bit=1,
        wave=file_ref(wlf),
        window=dict(start=8, end=31, unit="ns"),
        markers=markers,
    )


def split_evidence(base, extra=""):
    data = manifest(base)
    report = base / "observed.log"
    observed = "DFT_MARK j1 reported /tb/dut/value 1 30ns 0 1\n"
    report.write_text(observed)
    sim = base / "sim.log"
    sim.write_text("first line\n# DFT_MARK j1 divergence /tb/dut/value 1 15ns 0 1\n" + extra)
    data["markers"]["reported"].update(time=30, proof=file_ref(report, 1))
    data["markers"]["divergence"]["proof"] = file_ref(sim, 2)
    return data


class OfflineWave(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.record = self.base / "任务.json"
        self.wave = self.base / "match.wlf"
        self.data = manifest(self.base)
        self.state = ("2024.2", "view", str(self.wave), "1ps", "0", "40000")

    def register(self):
        self.record.write_text(json.dumps(self.data))
        return focus_wave.capture(str(self.record), *self.state)

    def test_record_command_never_guesses_or_overwrites(self):
        from tests.console.test_console import cli

        args = [
            "wave-record",
            "--project",
            "sample",
            "--job",
            "j1",
            "--revision",
            "rev2",
            "--dut",
            "/tb/dut",
            "--wave",
            self.wave,
            "--log",
            self.base / "sim.log",
            "--window",
            "8",
            "31",
            "--unit",
            "ns",
        ]
        ref = ["--reference", self.base / "ref.log"]
        out = self.base / "view.json"
        cli(*args, *ref, "--out", out)
        self.assertEqual(json.loads(out.read_text()), self.data)
        self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        focus_wave.capture(str(out), *self.state)
        cli(*args, *ref, "--out", out, status=1)
        only = self.base / "only.json"
        cli(*args, "--out", only)
        self.assertEqual(list(json.loads(only.read_text())["markers"]), ["reported"])
        broken = self.base / "fail.json"
        cli(*args, "--out", broken, "--dut", "/tb/other", status=1)
        self.assertFalse(broken.exists())
        (self.base / "sim.log").write_text("NO MARKER\n")
        cli(*args, "--out", broken, status=1)
        self.assertFalse(broken.exists())

    def test_different_file_and_units(self):
        doc = self.register()
        alt = self.base / "wrong.wlf"
        alt.write_bytes(self.wave.read_bytes())
        for i, bad in enumerate(("2024.1", "sim", str(alt), "1ns", "10000", "30000")):
            with self.subTest(index=i), self.assertRaises(ValueError):
                focus_wave.resolve(doc, "reported", *self.state[:i], bad, *self.state[i + 1 :])
        for resolution in ("3ns", "1zz", "0ps", "0.5ns"):
            with self.subTest(precision=resolution), self.assertRaises(ValueError):
                focus_wave.capture(str(self.record), *self.state[:3], resolution, "0", "50")
        with self.assertRaises(ValueError):
            focus_wave.capture(str(self.record), *self.state[:-1], "25000")
        self.wave.write_bytes(b"another simulation")
        with self.assertRaises(ValueError):
            focus_wave.resolve(doc, "reported", *self.state)

    def test_dataset_time_can_include_explicit_units(self):
        self.register()
        for stop in ("40000 ps", "40 ns", "0.04 us"):
            state = (*self.state[:3], "10ps", "0", stop)
            doc = focus_wave.capture(str(self.record), *state)
            result = focus_wave.resolve(doc, "divergence", *state)
            self.assertEqual(result[2:5], ("800", "3100", "1500"))
        for stop in ("40001 ps", "4e4 ps", "3 ps", "0.040001 us"):
            with self.assertRaises(ValueError):
                focus_wave.capture(str(self.record), *self.state[:3], "10ps", "0", stop)

    def test_unknown_bit_and_two_markers(self):
        doc = self.register()
        answer = " ".join(focus_wave.inspect(doc).answer)
        for part in ("15 ns", "22 ns", "首次分歧", "报告", "1"):
            self.assertIn(part, answer)
        a = focus_wave.resolve(doc, "reported", *self.state)
        b = focus_wave.resolve(doc, "divergence", *self.state)
        self.assertIn("15000", b)
        for field in ("/tb/dut/value", "1", "8000", "31000", "22000"):
            self.assertIn(field, a)
        del self.data["bit"]
        with self.assertRaises(ValueError):
            self.register()
        for bit in (None, "1", True, -1, 0, 1.5, 2, 2**50, "1;exit"):
            self.data["bit"] = bit
            with self.subTest(bit=bit), self.assertRaises(ValueError):
                self.register()

    def test_mismatched_material_and_no_reference(self):
        doc = self.register()
        proof = self.base / "sim.log"
        proof.write_text("different")
        with self.assertRaises(ValueError):
            focus_wave.validate(doc, "reported")
        self.data = manifest(self.base)
        del self.data["markers"]["divergence"]["reference"]
        with self.assertRaises(ValueError):
            self.register()
        self.data = manifest(self.base, first=False)
        doc = self.register()
        with self.assertRaises(ValueError):
            focus_wave.validate(doc, "divergence")
        self.assertNotIn("15 ns", " ".join(focus_wave.inspect(doc).answer))
        for key, value in (("time", 15), ("observed", "0"), ("unit", "ps"), ("time", True)):
            self.data = manifest(self.base)
            self.data["markers"]["reported"][key] = value
            with self.assertRaises(ValueError):
                self.register()

    def test_conflicting_marker_rows_are_not_first(self):
        log = self.base / "sim.log"
        log.write_text(log.read_text() + "# DFT_MARK j1 reported /tb/dut/value 1 10ns 0 1\n")
        self.data["markers"]["reported"]["proof"] = file_ref(log, 3)
        self.data["markers"]["divergence"]["proof"] = file_ref(log, 2)
        with self.assertRaises(ValueError):
            self.register()

    def test_conflicting_across_referenced_files_even_with_valid_digests(self):
        for row in (
            "# DFT_MARK j1 reported /tb/dut/value 1 22ns 0 1\n",
            "DFT_MARK j1 reported /tb/dut/value 1 30000ps 1 0\n",
            "DFT_MARK j1 reported /tb/dut/value 01 22ns 0 1\n",
            "#  DFT_MARK  j1 reported /tb/dut/value 1 22ns 0 1\n",
        ):
            self.data = split_evidence(self.base, row)
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.register()
        self.data = split_evidence(self.base)
        observed = self.base / "observed.log"
        observed.write_text(observed.read_text() + "DFT_MARK j1 divergence /tb/dut/value 1 14ns 0 1\n")
        self.data["markers"]["reported"]["proof"] = file_ref(observed, 1)
        with self.assertRaises(ValueError):
            self.register()

    def test_unrelated_jobs_signals_bits_and_unreferenced_files_do_not_conflict(self):
        self.data = split_evidence(
            self.base,
            (
                "DFT_MARK j2 reported /tb/dut/value 1 22ns 0 1\n"
                "DFT_MARK j1 reported /tb/dut/another 1 22ns 0 1\n"
                "DFT_MARK j1 reported /tb/dut/value 2 22ns 0 1\n"
            ),
        )
        (self.base / "not-used.log").write_text("DFT_MARK j1 reported /tb/dut/value 1 22ns 0 1\n")
        doc = self.register()
        self.assertEqual(focus_wave.resolve(doc, "reported", *self.state)[4], "30000")

    def test_one_read_per_physical_proof_and_independent_reference(self):
        sim = self.base / "sim.log"
        alias = self.base / "also.log"
        os.link(sim, alias)
        self.data["markers"]["reported"]["proof"] = file_ref(alias, 3)
        with patch.object(focus_wave, "_read", wraps=focus_wave._read) as reads:
            self.register()
        self.assertEqual(sum(c.args[0] in (alias, sim) for c in reads.call_args_list), 1)
        self.data["markers"]["reported"]["proof"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.register()
        self.data = split_evidence(self.base)
        report = self.base / "observed.log"
        report.write_text(report.read_text() + (self.base / "ref.log").read_text())
        self.data["markers"]["reported"]["proof"] = file_ref(report, 1)
        self.data["markers"]["divergence"]["reference"] = file_ref(report, 2)
        with self.assertRaises(ValueError):
            self.register()

    def test_bridge_scans_validated_proofs_once_per_native_operation(self):
        from dft_agent.eda.bridge import _request

        def bridge(operation, *fields):
            frame = " ".join(s.encode().hex() for s in (str(os.getpid()), *fields)).encode()
            with patch.object(focus_wave, "_read", wraps=focus_wave._read) as reads:
                result = _request("questa", operation, frame)
            for file in ("sim.log", "ref.log", self.wave.name):
                selected = [c for c in reads.call_args_list if c.args[0].name == file]
                self.assertEqual(len(selected), 1)
                self.assertTrue(selected[0].kwargs.get("digest", True))
            return result

        self.record.write_text(json.dumps(self.data))
        with patch.dict(os.environ, DFT_FOCUS_DIR=str(self.base / "records")):
            (ref,) = bridge("register", str(self.record), *self.state)
            store = Store()
            token = store.prepare(store.read(ref), "reported")
            self.addCleanup(store.revoke, token)
            self.assertEqual(bridge("consume", token, ref, *self.state)[4], "22000")

    def chat(self):
        env = patch.dict(os.environ, DFT_FOCUS_DIR=str(self.base / "records"))
        env.start()
        self.addCleanup(env.stop)
        record = self.register()
        ref = Store().register("questa", os.getpid(), record)
        c = Conversation(Workspace(Source(root=self.base)))
        self.addCleanup(c.close)
        self.assertIn("22 ns", " ".join(c.submit("/attach " + ref)))
        return c

    def test_each_wave_input_is_rechecked_before_return_even_after_help(self):
        for name in ("sim.log", "ref.log", "match.wlf", self.record.name):
            with self.subTest(name=name):
                self.data = manifest(self.base)
                c = self.chat()
                c.submit("看依据")
                c.submit("/help")
                path = self.base / name
                replacement = self.base / "replacement"
                replacement.write_bytes(path.read_bytes())
                replacement.replace(path)
                for command in ("返回", "返回", "看波形", "准备定位", "首次报告错配", "刷新"):
                    answer = " ".join(c.submit(command))
                    self.assertNotIn("22 ns", answer)
                    self.assertNotIn("dft_focus ", answer)
                    self.assertNotIn("/tb/dut", answer)
                self.assertIsNone(c.live)
                self.assertFalse(c.history)

    def test_link_loop_invalidates_live_record_and_pending_request(self):
        c = self.chat()
        c.submit("准备定位")
        token = next(x.split()[1] for x in c.submit("首次报告错配") if x.startswith("dft_focus "))
        reference = self.base / "ref.log"
        reference.unlink()
        reference.symlink_to(reference.name)
        for query in ("看依据", "返回", "准备定位"):
            answer = " ".join(c.submit(query))
            self.assertIn("失效", answer)
            self.assertNotIn("22 ns", answer)
        self.assertFalse((Store().root / token).exists())
        self.assertIsNone(c.live)
        self.assertFalse(c.history)

    def test_viewing_pages_never_streams_waveform_and_changed_proof_retires_token(self):
        c = self.chat()
        with patch.object(focus_wave, "_read", wraps=focus_wave._read) as reads:
            for q in ("看波形", "看依据", "返回", "准备定位"):
                c.submit(q)
            token = next(x.split()[1] for x in c.submit("首次报告错配") if x.startswith("dft_focus "))
        self.assertFalse(
            any(x.args[0] == self.wave and x.kwargs.get("digest", True) for x in reads.call_args_list)
        )
        store = Store()
        self.assertTrue((store.root / token).exists())
        (self.base / "sim.log").write_text("new evidence\n")
        result = " ".join(c.submit("1"))
        self.assertNotIn("首次报告错配", result)
        self.assertNotIn("选择要定位", result)
        self.assertFalse((store.root / token).exists())
        self.assertNotIn("22 ns", " ".join(c.submit("看波形")))
        self.assertIsNone(c.live)
        self.assertNotIn("现场登记", c.label)

    def test_replaced_saved_file_and_invalid_scopes(self):
        for field, bad in [
            ("signal", "/tb/dut/value;exit"),
            ("signal", "/tb/dut/*"),
            ("signal", "/tb/dut/value[1]"),
            ("signal", "/tb/dut/$key"),
            ("signal", "/tb/dut/value\n"),
            ("signal", "/tb/dut2/value"),
            ("dut", "/tb/die1"),
            ("dut", "/tb/dut/../"),
            ("design", "other"),
            ("job", "wrong"),
            ("script", "evil"),
            ("schema", True),
        ]:
            self.data = manifest(self.base)
            self.data[field] = bad
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                self.register()
        self.data = manifest(self.base)
        doc = self.register()
        tmp = self.base / "tmp.wlf"
        tmp.write_bytes(self.wave.read_bytes())
        tmp.replace(self.wave)
        with self.assertRaises(ValueError):
            focus_wave.resolve(doc, "reported", *self.state)
        self.wave.rename(tmp)
        self.wave.symlink_to(tmp)
        with self.assertRaises(ValueError):
            self.register()

    def test_no_marker_no_query_and_select_explicitly(self):
        with patch.dict(os.environ, DFT_FOCUS_DIR=str(self.base / "records")):
            record = self.register()
            store = Store()
            ref = store.register("questa", os.getpid(), record)
            c = Conversation(Workspace(Source(root=self.base)))
            c.start()
            lines = c.submit("关联现场 " + ref)
            self.assertIn("Questa", " ".join(lines))
            self.assertIn("FSDB", " ".join(c.submit("去 Verdi")))
            c.submit("看波形")
            self.assertIn("选择", " ".join(c.submit("准备定位")))
            out = c.submit("首次分歧")
            token = next(s.split()[1] for s in out if s.startswith("dft_focus "))
            self.assertEqual(store.consume(token, "questa", ref, os.getpid())[1], "divergence")
            c.close()
        self.data["markers"] = {}
        with self.assertRaises(ValueError):
            self.register()


class TclWindow(unittest.TestCase):
    def test_cross_log_conflict_cannot_change_view(self):
        import tkinter

        path = Path(self.record.payload["path"])
        data = split_evidence(path.parent, "# DFT_MARK j1 reported /tb/dut/value 1 22ns 0 1\n")
        path.write_text(json.dumps(data))
        with self.assertRaises(tkinter.TclError):
            self.t.call("dft_register", str(path))
        self.assertEqual(self.t.eval("llength $::seen"), "0")

    def setUp(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("Tcl interpreter unavailable")
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        directory = base / "hand off"
        env = patch.dict(os.environ, DFT_FOCUS_DIR=str(directory))
        env.start()
        self.addCleanup(env.stop)
        data = manifest(base)
        path = base / "wave input.json"
        path.write_text(json.dumps(data))
        t = self.t = tkinter.Tcl()
        t.setvar("env(DFT_FOCUS_DIR)", str(directory))
        t.setvar("::testwave", str(base / "match.wlf"))
        t.eval(r"""
            set ::resolution 1ps
            set ::vish_version 2024.2
            set ::fh [open $::testwave rb]
            set ::ds offline
            set ::seen {}
            set ::found 1
            set ::value 1
            set ::visible 1
            proc vsimVersionString {} {return "Questa Sim-64 vsim 2024.2 Simulator 2024.05"}
            proc .main_pane.wave.interior.cs.body.pw.wf args {}
            proc winfo args {return $::visible}
            proc dataset {cmd args} {
                if {$cmd eq "list"} {return $::ds}
                if {[lindex $args 0] eq "exists"} {return 0}
                if {[lindex $args 0] eq "name"} {return $::ds}
                return $::testwave
            }
            proc DatasetTime args {return 40000}
            proc describe args {return "Net \[3:0\]\n"}
            proc find {cmd obj} {
                if {!$::found} {return {}}
                return [list [lindex [split $obj :] end]]
            }
            proc examine args {return $::value}
            proc eqTime {a b} {return [expr {$a eq $b}]}
            proc add args {
                if {[lsearch -exact $args -expand]<0} {error {new group collapsed}}
                lappend ::seen add
                set ::group [lindex $args [expr {1+[lsearch -exact $args -group]}]]
                set ::signal [lindex $args end]
            }
            proc wave {type op args} {
                if {$op eq "add"} {
                    lappend ::seen cursor
                    set ::mark [lindex $args [expr {1+[lsearch -exact $args -time]}]]
                    return 2
                }
                if {$op eq "time"} {return $::mark}
                if {$op eq "active"} {return 2}
                if {$op eq "range"} {
                    if {[llength $args]>2} {
                        lappend ::seen zoom
                        set ::bounds [lrange $args end-1 end]
                    }
                    return $::bounds
                }
            }
            proc write {sub what file args} {
                set chan [open $file w]
                puts $chan [list add wave -noupdate -expand -group $::group [lindex [split $::signal :] end]]
                close $chan
            }
        """)
        self.addCleanup(t.eval, "close $::fh")
        t.call("source", str(Path(__file__).resolve().parents[2] / "eda" / "questa.tcl"))
        self.ref = t.call("dft_register", str(path))
        self.store = Store()
        self.record = self.store.read(self.ref)

    def test_preflight_before_mutation(self):
        import tkinter

        t = self.t
        for var, value in (
            ("ds", "wrong"),
            ("ds", "first second"),
            ("found", 0),
            ("visible", 0),
            ("value", 0),
            ("resolution", "1ns"),
        ):
            old = t.getvar("::" + var)
            t.setvar("::" + var, value)
            stale = self.store.prepare(self.record, "divergence")
            with self.subTest(field=var), self.assertRaises(tkinter.TclError):
                t.call("dft_focus", stale)
            t.setvar("::" + var, old)
            with self.assertRaises(ValueError):
                self.store.consume(stale, "questa", self.ref, os.getpid())
            self.assertEqual(t.eval("llength $::seen"), "0")
        token = self.store.prepare(self.record, "divergence")
        self.assertIn("located", t.call("dft_focus", token))
        self.assertEqual(t.getvar("::signal"), "offline:/tb/dut/value[1]")
        self.assertEqual(t.eval("set ::seen"), "add cursor zoom")
        with self.assertRaises(tkinter.TclError):
            t.call("dft_focus", token)
