# Tessent Shell 2025.4, patterns -scan, analysis. Never opens a viewer or runs DRC.
source [file join [file dirname [file normalize [info script]]] common.tcl]
namespace eval ::dft_native {
    variable tool tessent
    variable epoch 0
    variable events {system_mode_transition.pre create_flat_model.pre set_current_mode.pre
                     set_context.pre delete_design.pre exit.pre}
}

proc ::dft_native::invalidate {args} {
    # A transition can recreate identical results, including the occurrence numbers.
    # Never interrupt a tool command, even if the shared directory has disappeared.
    catch {incr ::dft_native::epoch}
    catch {::dft_unregister}
    return
}

proc ::dft_native::hooks {install} {
    variable events
    set handler ::dft_native::invalidate
    set active [report_registered_callbacks $events -return_dictionary]
    foreach event $events {
        if {![dict exists $active $event] || [lsearch -exact [dict get $active $event] $handler] < 0} {
            if {!$install} {error "DRC history unavailable. Register again."}
            register_callback $event $handler
        }
    }
    if {[lsearch -exact [trace info execution ::set_current_design] [list enter $handler]] < 0} {
        if {!$install} {error "Design tracking unavailable. Register again."}
        trace add execution ::set_current_design enter $handler
    }
    if {$install} {hooks 0}
}

proc ::dft_native::capture {cmd} {
    set output ""
    if {[catch_output $cmd -output output] != 0} {error "Cannot read current DRC state."}
    return $output
}

proc ::dft_native::connected {} {
    set status [capture {open_visualizer -connection_status}]
    if {![regexp -line {^//[ ]+Client: connected[ ]*$} $status]} {
        error "No connected Tessent Visualizer. Inspect manually in the original session."
    }
}

proc ::dft_native::state {} {
    variable epoch
    hooks 0
    if {![regexp {^Version data: Tessent Shell (2025\.4)[ \t]} [capture report_version_data] -> version]} {
        error "Unsupported Tessent release. Only 2025.4 is enabled."
    }
    set context [get_context -full]
    set system [get_system_mode]
    if {$context ne "patterns -scan -no_rtl" || $system ne "analysis"} {
        error "Requires patterns -scan, non-RTL, analysis and a completed C4 report."
    }
    set obj [get_current_design]
    set design [get_name_list $obj]
    if {[llength $design] != 1} {error "Expected one current design."}
    set id [lindex [get_attribute_value_list $obj -name design_id] 0]
    if {$id eq ""} {set id direct}
    set oid [lindex [get_attribute_value_list $obj -name object_id] 0]
    set fmt [lindex [get_attribute_value_list $obj -name format] 0]
    if {$oid eq "" || $fmt eq ""} {error "Missing current model identity."}
    set mode [get_current_mode]
    set summary [capture {report_drc_rules -fails_summary}]
    set detail [capture {report_drc_rules C4 -verbose}]
    return [list $version $epoch [lindex $design 0] "$id:$oid:$fmt" $context $system $mode $summary $detail]
}

proc ::dft_register {project job revision instance} {
    catch {::dft_unregister}
    ::dft_native::hooks 1
    incr ::dft_native::epoch
    set state [::dft_native::state]
    return [::dft_native::enroll $project $job $revision $instance {*}$state]
}

proc ::dft_native::verify_view {path id sourceGate sinkGate} {
    # Read back the tool's flat-schematic callouts as inert text. Never source this export.
    write_schematic_dofile $path -replace -display flat_schematic
    if {[file size $path] > 8388608} {return 0}
    set stream [open $path r]
    try {
        set marked {}
        while {[gets $stream line] >= 0} {
            if {[regexp {^ *add_schematic_callout \[list ([0-9]+)\] -message "\((C4-[0-9]+)\) } $line -> gate label]
                && $id eq $label} {
                lappend marked $gate
            }
        }
        # Gate IDs alone cannot distinguish two different inputs on the same gate.
        return [expr {$sourceGate ne $sinkGate && $sourceGate in $marked && $sinkGate in $marked}]
    } finally {
        close $stream
    }
}

proc ::dft_focus {token} {
    set state [::dft_native::begin $token]
    set result [::dft_native::exchange consume $token $::dft_native::ref {*}$state]
    lassign $result id src dst
    if {[llength $result] != 3 || ![regexp {^C4-[1-9][0-9]{0,8}$} $id] ||
        ![regexp {^[0-9]{1,12}$} $src] || ![regexp {^[0-9]{1,12}$} $dst]} {
        error "Invalid C4 object."
    }
    set path [::dft_native::temporary]
    try {
        ::dft_native::connected
        analyze_drc_violation $id -append
        if {[catch {::dft_native::verify_view $path $id $src $dst} confirmed] || !$confirmed} {
            return "DFT  $id requested. View not confirmed, please verify manually."
        }
        return "DFT  $id located in the flat schematic. Root cause remains open."
    } finally {
        file delete -- $path
    }
}
