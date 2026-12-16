"""Render Tessent command drafts for the declared design and release. No process launch here.

The builder uses validated literal fields only. Generated paths are relative
to the root of an isolated job, independent of the script's own directory.
"""

from decimal import Decimal
from pathlib import PurePosixPath

from dft_agent.flow.graph import design_units
from dft_agent.flow.spec import AUX_INPUTS, TAP, resolve_features


def _word(value):
    return "{" + value + "}"


def _time(n):
    return format(Decimal(str(n)), "f") + "ns"


def _read(files):
    return [
        "read_verilog " + _word(f) + (" -format sv2012" if f.lower().endswith(".sv") else "") for f in files
    ]


def _libraries(u):
    return ["read_cell_library " + _word(f) for f in u.get("libraries", [])]


def _clocks(u, *, second=False):
    first = u.get("access_clocks")
    return [
        f"add_clocks {_word(pin)} -period {_time(ns)}"
        for pin, ns in sorted(u.get("clocks", {}).items())
        if first is None or (pin in first) != second
    ]


def _requirements(features):
    flags = []
    if "mbist" in features:
        flags.append("-memory_test on")
    if "repair" in features:
        flags.append("-memory_bisr_chains on")
    if "boundary_scan" in features:
        flags.append("-boundary_scan on")
    if any(f in features for f in ("edt", "occ", "ssn")):
        flags.append("-logic_test on")
    return ["set_dft_specification_requirements " + " ".join(flags)] if flags else []


def _logic_setup(u, features):
    result = ["add_dft_signals ltest_en"]
    if "edt" in features:
        result.append("add_dft_signals edt_mode")
    if "ssn" not in features:
        pins = u.get("signals", {})
        for signal in ["test_clock", "scan_en"] + (["edt_update"] if "edt" in features else []):
            if signal in pins:
                result.append(f"add_dft_signals {signal} -source_nodes {_word(pins[signal])}")
        clocks = "shift_capture_clock" + (" edt_clock" if "edt" in features else "")
        if (
            pins.get("test_clock")
            and pins.get("scan_en")
            and ("edt" not in features or pins.get("edt_update"))
        ):
            result.append(f"add_dft_signals {clocks} -create_from_other_signals")
    return result


def _access_spec(u):
    lines = []
    if u.get("boundary_segment_length"):
        lines.append(
            "set_config_value $spec/BoundaryScan/max_segment_length_for_logictest "
            + str(u["boundary_segment_length"])
        )
    edt, pins = u.get("edt", {}), u.get("signals", {})
    if edt.get("use_auxiliary_pins"):
        inputs = [*edt.get("input_pins", []), *(pins[k] for k in AUX_INPUTS if k in pins)]
        lines.extend(
            [
                "read_config_data -in_wrapper $spec/BoundaryScan -from_string {",
                "  AuxiliaryInputOutputPorts {",
                "    auxiliary_input_ports : " + ", ".join(inputs) + ";",
                "    auxiliary_output_ports : " + ", ".join(edt.get("output_pins", [])) + ";",
                "  }",
                "}",
            ]
        )
    return lines


def _channels(edt):
    for direction, tag in (("input", "EdtChannelsIn"), ("output", "EdtChannelsOut")):
        for i, name in enumerate(edt.get(direction + "_pins", []), 1):
            yield direction, f"{tag}({i})", _word(name), name


def _auxiliary_controls(u):
    edt = u.get("edt", {})
    if not edt.get("use_auxiliary_pins"):
        return []
    return [
        f"add_dft_control_points [get_auxiliary_pins {pin} -enable -direction {direction}] -dft_signal_source_name ltest_en"
        for direction, _, pin, _ in _channels(edt)
    ]


def _logic_spec(u, features):
    enabled = [k for k in ("edt", "occ", "ssn") if k in features]
    bindings = []
    lines = [
        "set spec [create_dft_specification -sri_sib_list " + _word(" ".join(enabled)) + "]",
        "read_config_data -in_wrapper $spec -from_string {",
    ]
    if "occ" in features:
        lines.extend(["  OCC {", "    ijtag_host_interface : Sib(occ);"])
        for ctrl, pin in sorted(u.get("occ", {}).items()):
            lines.append("    Controller(" + ctrl + ") { clock_intercept_node : " + pin + "; }")
        lines.append("  }")
    if "ssn" in features:
        lines.extend(["  SSN {", "    ijtag_host_interface : Sib(ssn);", "    DataPath(1) {"])
        width = u.get("ssn", {}).get("width")
        if width:
            lines.append(f"      output_bus_width : {width};")
        lines.extend(["      ScanHost(1) {}", "    }", "  }"])
    if "edt" in features:
        edt = u.get("edt", {})
        lines.extend(["  EDT {", "    ijtag_host_interface : Sib(edt);", "    Controller(c1) {"])
        if edt.get("min_length") and edt.get("max_length"):
            lines.append(f"      longest_chain_range : {edt['min_length']}, {edt['max_length']};")
        for k, prop in (
            ("chains", "scan_chain_count"),
            ("inputs", "input_channel_count"),
            ("outputs", "output_channel_count"),
        ):
            if edt.get(k):
                lines.append(f"      {prop} : {edt[k]};")
        if "ssn" not in features and (edt.get("input_pins") or edt.get("output_pins")):
            lines.append("      Connections +{")
            for direction, tag, pin, name in _channels(edt):
                if edt.get("use_auxiliary_pins"):
                    lines.append(f"        {tag} {{}}")
                    bindings.append(
                        f"set_config_value port_pin_name -in $spec/EDT/Controller(c1)/Connections/{tag} "
                        f"[get_single_name [get_auxiliary_pins {pin} -direction {direction}]]"
                    )
                else:
                    lines.append(f"        {tag} {{ port_pin_name : {name}; }}")
            lines.append("      }")
        lines.extend(["    }", "  }"])
    return [*lines, "}", *bindings]


def _site(s, key):
    path = s.get("site", {}).get(key)
    return ["source " + _word(path)] if path else []


def _database_setup(s):
    return [
        "file mkdir tsdb results",
        "set_tsdb_output_directory " + s["tsdb_output"],
        *["open_tsdb " + _word(db) for db in s["tsdb_reads"]],
    ]


def _insertion(stage, u):
    name = u["name"]
    task, features = stage["task"], stage["features"]
    drc = task == "rtl_drc"
    rtl = u.get("input") != "synthesized"
    previous = stage.get("previous_id")
    context = "-rtl" if rtl else "-no_rtl"
    lines = [
        f"set_context dft {context} -design_id {stage['design_id']}",
        *_database_setup(stage),
        *_libraries(u),
    ]
    if previous and rtl:
        lines.append(f"read_design {name} -design_id {previous}")
    else:
        if "mbist" in features and u.get("memory_libraries"):
            dirs = dict.fromkeys(str(PurePosixPath(f).parent) for f in u["memory_libraries"])
            lines.append(
                "set_design_sources -format tcd_memory -Y "
                + " ".join(map(_word, dirs))
                + " -extensions tcd_memory"
            )
        if previous:
            lines.append(f"read_verilog results/{name}_{previous}_mapped.vg")
            lines.append(f"read_design {name} -design_id {previous} -no_hdl")
        else:
            lines.extend(_read(u.get("rtl" if rtl else "netlist", [])))
    lines.append("set_current_design " + name)
    if not previous and u.get("level"):
        lines.append("set_design_level " + u["level"])
    if "boundary_scan" in features:
        lines.extend(_requirements(features))
        for function in TAP:
            if function in u.get("signals", {}):
                lines.append(
                    f"set_attribute_value {_word(u['signals'][function])} -name function -value {function}"
                )
    lines.extend(_site(stage, "pad_setup"))
    lines.extend(_site(stage, "instrument_setup"))
    if any(k in features for k in ("edt", "occ", "ssn")):
        lines.extend(_site(stage, "ssn_setup") or _logic_setup(u, features))
        lines.extend(_auxiliary_controls(u))
    if "boundary_scan" not in features:
        lines.extend(_requirements(features))
    lines.extend([*_clocks(u, second=bool(previous)), *_site(stage, "logic_setup"), "check_design_rules"])
    if not drc:
        if task == "logic":
            generated = _logic_spec(u, features)
            site_spec = _site(stage, "ssn_spec")
            lines.extend([generated[0], *site_spec] if site_spec else generated)
        else:
            lines.extend(
                ["set spec [create_dft_specification]", *_access_spec(u), *_site(stage, "repair_spec")]
            )
        lines.extend(
            [
                "report_config_data $spec",
                "process_dft_specification",
                "extract_icl" + (" -create_ijtag_graybox on" if not u["root"] else ""),
            ]
        )
        if rtl:
            lines.append(
                f"write_design_import_script results/{name}_{stage['design_id']}_import.tcl -format dc_shell -use_relative_path_to ."
            )
    return lines


def _instrument_verification(s, u):
    name, did = u["name"], s["design_id"]
    lines = [
        "set_context patterns -ijtag " + ("-rtl" if did.startswith("rtl") else "-no_rtl"),
        *_database_setup(s),
        *_libraries(u),
        f"read_design {name} -design_id {did}",
        f"set_current_design {name}",
        "check_design_rules",
        "create_patterns_specification",
        "process_patterns_specification",
    ]
    if u.get("simulation_libraries"):
        lines.append("set_simulation_library_sources -v " + " ".join(map(_word, u["simulation_libraries"])))
    return [*lines, "run_testbench_simulations", "check_testbench_simulations -report_status"]


def _synthesis(s, u):
    name, previous = u["name"], s["previous_id"]
    db = " ".join(map(_word, u.get("timing_libraries", [])))
    gate = u.get("input") == "synthesized"
    lines = [
        "file mkdir results work",
        f"set target_library [list {db}]",
        "set link_library [linsert $target_library 0 *]",
    ]
    for path in s["tsdb_reads"]:
        lines.append(
            f'if {{![file isdirectory {_word(path)}]}} {{puts stderr "Missing TSDB {path}"; exit 2}}'
        )
    if gate:
        lines.append(
            f"read_verilog {s['tsdb_reads'][0]}/dft_inserted_designs/{name}_{previous}.dft_inserted_design/{name}.vg"
        )
    else:
        lines.append("define_design_lib work -path work")
        if previous:
            lines.append(f"source results/{name}_{previous}_import.tcl")
        else:
            for f in u.get("rtl", []):
                fmt = "sverilog" if f.lower().endswith(".sv") else "verilog"
                lines.append(f"analyze -format {fmt} {_word(f)}")
        lines.append("elaborate " + name)
    lines.extend(["current_design " + name, "link", "check_design"])
    if previous and not gate:
        lines.extend(
            [
                f"source {s['tsdb_reads'][0]}/dft_inserted_designs/{name}_{previous}.dft_inserted_design/{name}.sdc",
                "tessent_set_default_variables",
                "set preserve [tessent_get_preserve_instances icl_extract]",
                "set_boundary_optimization $preserve false",
                "set_ungroup $preserve false",
                "set compile_seqmap_propagate_high_effort false",
                "set compile_delete_unloaded_sequential_cells false",
                "set optimize [tessent_get_optimize_instances]",
                "set_boundary_optimization $optimize true",
                "set size_only [tessent_get_size_only_instances]",
                "set_size_only -all_instances $size_only",
            ]
        )
    lines.extend(["source " + _word(f) for f in u.get("sdc", [])])
    dest = f"{previous}_mapped" if gate else "synthesized"
    return [
        *lines,
        "compile",
        "report_timing",
        f"write -format verilog -hierarchy -output results/{name}_{dest}.vg",
    ]


def _scan(s, u, features):
    name, previous, mode = u["name"], s["previous_id"], u.get("scan_mode")
    lines = ["set_context dft -scan -no_rtl -design_id gate", *_database_setup(s), *_libraries(u)]
    if u.get("input") == "synthesized":
        lines += (
            [f"read_verilog results/{name}_{previous}_mapped.vg"] if previous else _read(u.get("netlist", []))
        )
    else:
        lines.append(f"read_verilog results/{name}_synthesized.vg")
    if previous:
        lines.append(f"read_design {name} -design_id {previous} -no_hdl")
    lines.append(f"set_current_design {name}")
    signals = u.get("signals", {})
    if not previous:
        lines.extend(_clocks(u))
        for key in ("scan_en", "test_clock"):
            if signals.get(key):
                lines.append(f"add_dft_signals {key} -source_nodes {_word(signals[key])}")
    lines += ["check_design_rules", "report_clocks", "report_scan_segments"]
    if not u["root"]:
        lines += ["analyze_wrapper_cells", "report_wrapper_cells"]
    if "edt" in features:
        lines += [
            # In Tessent Shell 2025.4, even "set edt 5" is interpreted as an invalid command.
            "set dft_edt_icl [get_icl_instances * -filter {tessent_instrument_type==mentor::edt}]",
            "set dft_edt_instances [get_instances -of_icl_instances $dft_edt_icl]",
            'if {[sizeof_collection $dft_edt_instances] != 1} {error "Expected exactly one EDT controller"}',
        ]
        if mode:
            lines.append(f"add_scan_mode {mode} -edt_instances $dft_edt_instances")
    elif mode and signals.get("scan_in") and signals.get("scan_out"):
        lines.append(
            "add_scan_mode "
            + mode
            + " -si_connections "
            + _word(signals["scan_in"])
            + " -so_connections "
            + _word(signals["scan_out"])
        )
    gate = _word(s["write_artifacts"][0])
    return [
        *lines,
        "analyze_scan_chains",
        "report_scan_chains",
        "insert_test_logic -write_in_tsdb on",
        f'if {{![file isfile {gate}] || [file size {gate}] < 1}} {{error "Missing gate netlist in output TSDB"}}',
        "report_scan_chains",
        "report_scan_cells",
    ]


def _patterns(s, u):
    name, did = u["name"], s.get("design_id")
    fault = s.get("fault")
    imported = u.get("input") in ("scanned", "post_layout")
    lines = ["set_context patterns -scan", *_database_setup(s), *_libraries(u)]
    if imported:
        lines.extend(_read(u.get("netlist", [])))
    if did:
        lines.append(f"read_design {name} -design_id {did}" + (" -no_hdl" if imported else ""))
    lines.append("set_current_design " + name)
    mode = u.get("modes", {}).get(fault)
    internal = not u["root"] or u.get("level") == "physical_block"
    if mode:
        lines.append("set_current_mode " + mode + (" -type internal" if internal else ""))
    if u.get("scan_mode"):
        fast = "on" if fault == "transition" else "off"
        lines.append("import_scan_mode " + u["scan_mode"] + (f" -fast_capture_mode {fast}" if fault else ""))
    if fault and u.get("capture_ns") and internal and "ssn" in u["features"]:
        lines.append(
            "set_capture_timing_options -mode_type internal -capture_clock_period " + _time(u["capture_ns"])
        )
    lines.extend(
        [*_site(s, "pattern_setup"), *_site(s, "capture_setup"), "report_clocks", "check_design_rules"]
    )
    if fault:
        lines.extend(
            [
                "set_fault_type " + fault,
                *_site(s, "capture_analysis"),
                "create_patterns",
                "report_statistics -detailed_analysis",
                "write_tsdb_data",
            ]
        )
        for kind in ("parallel", "serial"):
            chain = kind == "serial" and fault == "stuck" and u.get("serial_chain_test")
            selected = "-pattern_sets chain scan" if chain else "-pattern_set scan"
            lines.append(
                f"write_patterns results/{name}_{fault}_{kind}.v -verilog -{kind} "
                "-parameter_list {SIM_COMPARE_SUMMARY 1 SIM_KEEP_PATH 1} " + selected
            )
    return lines


def _simulation(s, u):
    fault, name = s["fault"], u["name"]
    libs = u.get("simulation_libraries", [])
    netlist = (
        u.get("netlist", [])
        if u.get("input") in ("scanned", "post_layout")
        else [f"{s['tsdb_reads'][0]}/dft_inserted_designs/{name}_gate.dft_inserted_design/{name}.vg"]
    )
    tops = u.get("bench_tops", {}).get(fault, {})
    # Questa -onfinish stop raises a break even for a normal Verilog $finish.
    # Resume the macro (not the simulation), then check the reason before continuing.
    lines = ["onerror {quit -code 1 -force}", "onbreak {resume}"]
    for kind in ("parallel", "serial"):
        work = f"work_{name}_{fault}_{kind}"
        lines.append(f"transcript file results/{s['id']}.{kind}.log")
        lines.extend([f"vlib {work}", f"vmap {work} {work}"])
        for f in [*libs, *netlist, f"results/{name}_{fault}_{kind}.v"]:
            lines.append(f"vlog -work {work} " + ("-sv " if f.lower().endswith(".sv") else "") + _word(f))
        if tops.get(kind):
            # With both sets in one bench the normal final count is scan-only.
            # Starting at chain 0 and leaving the end open records the complete sequence.
            chain = kind == "serial" and fault == "stuck" and u.get("serial_chain_test")
            trace = " +CHAINTEST=1 +STARTPAT=0" if chain else ""
            lines += [
                f"vsim -L {work} {work}.{tops[kind]} -onfinish stop{trace}",
                "run -all",
                "if {[lindex [runStatus -full] 2] ne {$finish}} {quit -code 1 -force}",
                "quit -sim",
            ]
    return lines


def _retarget(s, u, core):
    name, child = u["name"], core["name"]
    fault, instance = s["fault"], s["instance"].split("/")[-1]
    mode = core.get("modes", {}).get(fault)
    key = f"rt_{instance}_{fault}"
    lines = ["set_context patterns -scan_retargeting", *_database_setup(s), *_libraries(u)]
    for design in (u, core):
        did = design.get("design_id") if design.get("input") in ("scanned", "post_layout") else "gate"
        if did:
            lines.append(f"read_design {design['name']} -design_id {did} -view ijtag_graybox")
    lines.extend([f"set_current_design {name}", f"set_current_mode {key}"])
    if mode:
        lines.append(f"add_core_instances -instances {_word(instance)} -core {child} -mode {mode}")
    return [
        *lines,
        "import_clocks",
        "# Review instance selection, clocks and test setup before DRC.",
        "check_design_rules",
        f"read_patterns -module {child} -fault_type {fault}",
        f"write_patterns results/{key}_parallel.v -verilog -parallel -pattern_set scan",
    ]


def emit(stage, spec):
    """Return (filename, body) or None for an explicit site review/delivery step."""
    units = design_units(spec)
    task, u = stage["task"], units[stage["design"]]
    file = "tessent.do"
    if task in ("rtl_drc", "access", "logic"):
        body = _insertion(stage, u)
    elif task == "access_sim":
        body = _instrument_verification(stage, u)
    elif task == "synthesis":
        file, body = "dc.tcl", _synthesis(stage, u)
    elif task == "scan":
        body = _scan(stage, u, resolve_features(u))
    elif task in ("verify", "layout", "patterns"):
        body = _patterns(stage, u)
    elif task == "simulation" and not stage.get("instance") and stage["fault"]:
        file, body = "questa.do", _simulation(stage, u)
    elif task == "retarget":
        body = _retarget(stage, u, units[stage["core"]])
    else:
        return None
    header = [
        "# DRAFT | " + stage["id"] + " | Review in an isolated job root.",
        "# Relative paths start at the job root. This file grants no execution authority.",
    ]
    if stage["missing"] or stage["blocked_by"]:
        # Questa can abort only the macro on error, then return 0 on stdin EOF.
        if file == "questa.do":
            header.append("onerror {quit -code 2 -force}")
        header += ["error {Incomplete stage. Review stage.json and regenerate from design facts.}"]
        # DC can continue after a top-level Tcl error in batch mode.
        if file == "dc.tcl":
            header.append("exit 2")
    return file, "\n".join([*header, *body, "quit -force" if file == "questa.do" else "exit", ""])
