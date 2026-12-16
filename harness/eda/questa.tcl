# Questa SIM 2024.2, classic Wave window. Only a saved, open and read-only WLF.
source [file join [file dirname [file normalize [info script]]] common.tcl]
namespace eval ::dft_native {variable tool questa}

proc ::dft_native::window {} {
    # Query only. "view wave" can open a new pane, so never call it here.
    set panes [info commands .*.wf]
    if {[llength $panes] != 1 || ![string match .*.wave*.pw.wf [lindex $panes 0]] ||
        ![winfo viewable [lindex $panes 0]]} {
        error "Display one Wave pane in Questa SIM before using dft_focus."
    }
    return [lindex $panes 0]
}

proc ::dft_native::open_file {path} {
    # The name alone cannot identify a file replaced after it was opened. Check
    # the descriptor in THIS viewer only. Do not inspect any other processes.
    file stat $path saved
    set matches 0
    foreach fd [glob -nocomplain /proc/[pid]/fd/*] {
        if {[catch {file stat $fd opened}]} {continue}
        if {$opened(dev) != $saved(dev) || $opened(ino) != $saved(ino)} {continue}
        set f [open /proc/[pid]/fdinfo/[file tail $fd] r]
        try {set detail [read $f]} finally {close $f}
        if {![regexp {flags:[ \t]+([0-7]+)} $detail -> flags] ||
            [scan $flags %o mode] != 1 || ($mode & 3) != 0} {
            error "This WLF is not open read-only."
        }
        incr matches
    }
    if {!$matches} {error "WLF does not match the open file. Reopen the saved run manually."}
}

proc ::dft_native::state {} {
    window
    if {$::vish_version ne "2024.2" ||
        ![regexp {^Questa Sim(-64)? vsim 2024\.2 } [vsimVersionString]]} {
        error "Only Questa SIM 2024.2 is enabled."
    }
    set names [dataset list]
    set ds [lindex $names 0]
    if {[llength $names] != 1 || ![regexp {^[A-Za-z_][A-Za-z0-9_.-]{0,127}$} $ds] ||
        [dataset info exists sim] || $ds eq "sim" || [dataset info name $ds] ne $ds} {
        error "Open exactly one offline WLF. Live simulation is unsupported."
    }
    set file [dataset info file $ds]
    if {[file pathtype $file] ne "absolute"} {set file [file join [pwd] $file]}
    open_file $file
    return [list $::vish_version $ds $file $::resolution 0 [DatasetTime $ds]]
}

proc ::dft_register {record} {
    catch {::dft_unregister}
    if {[file pathtype $record] ne "absolute"} {set record [file join [pwd] $record]}
    return [::dft_native::enroll $record {*}[::dft_native::state]]
}

proc ::dft_native::time_literal {ticks} {
    if {![regexp {^[0-9]{1,19}$} $ticks] ||
        ![regexp {^([1-9][0-9]{0,5})(fs|ps|ns|us|ms|s)$} $::resolution -> scale unit]} {
        error "Unsupported WLF precision."
    }
    return [format "%s%s" [expr {$ticks * $scale}] $unit]
}

proc ::dft_native::signal {ds name bit} {
    if {![regexp {^(/[a-zA-Z_][a-zA-Z0-9_]{0,127})+$} $name] ||
        ![regexp {^(scalar|[0-9]{1,10})$} $bit]} {error "Invalid signal."}
    set base [format "%s:%s" $ds $name]
    set decl [string trim [describe $base]]
    if {$bit eq "scalar"} {
        if {![regexp {^(Register|Net|Logic|Wire)$} $decl]} {error "An exact bit is required for a vector."}
    } else {
        if {![regexp {^(Register|Net|Logic|Wire) \[([0-9]+):([0-9]+)\]$} $decl -> type a b] ||
            $bit < min($a,$b) || $bit > max($a,$b)} {error "Unknown vector width or bit outside the signal."}
        set name [format {%s[%s]} $name $bit]
    }
    set full [format "%s:%s" $ds $name]
    set found [find signals $full]
    if {[llength $found] != 1 || [lindex $found 0] ni [list $name $full]} {
        error "No unique matching signal and bit in this dataset."
    }
    return $full
}

proc ::dft_native::sample {full when} {
    set value [string tolower [examine -time $when -radix binary $full]]
    if {$value ni {0 1 x z}} {error "No single-bit data at the requested time."}
    return $value
}

proc ::dft_native::verify_view {path pane group full cursor start end mark} {
    if {![eqTime [wave cursor time -window $pane $cursor] $mark]} {return 0}
    lassign [wave zoom range -window $pane] left right
    if {![eqTime $left $start] || ![eqTime $right $end]} {return 0}
    # Read the viewer's export as data. Tcl list operations never evaluate it.
    write format wave $path
    if {[file size $path] > 8388608} {return 0}
    set channel [open $path r]
    set found 0
    try {
        while {[gets $channel line] >= 0} {
            if {[string first $group $line] < 0 || ![string match "add wave *" $line]} {continue}
            set ix [lsearch -exact $line -group]
            if {$ix >= 0 && [lsearch -exact $line -expand] >= 0 && [lindex $line [expr {$ix + 1}]] eq $group &&
                [lindex $line end] in [list $full [lindex [split $full :] 1]]} {incr found}
        }
    } finally {
        close $channel
    }
    return [expr {$found == 1}]
}

proc ::dft_focus {token} {
    set current [::dft_native::begin $token]
    set pane [::dft_native::window]
    set fields [::dft_native::exchange consume $token $::dft_native::ref {*}$current]
    lassign $fields name bit lo hi at observed kind
    if {[llength $fields] != 7 || $kind ni {reported divergence} || $observed ni {0 1 x z}} {
        error "Invalid WLF marker."
    }
    set start [::dft_native::time_literal $lo]
    set end [::dft_native::time_literal $hi]
    set mark [::dft_native::time_literal $at]
    set full [::dft_native::signal [lindex $current 1] $name $bit]
    ::dft_native::sample $full $start
    ::dft_native::sample $full $end
    if {[::dft_native::sample $full $mark] ne $observed} {
        error "Recorded value disagrees with the open WLF."
    }
    if {[::dft_native::state] ne $current || [::dft_native::window] ne $pane} {
        error "Wave window or dataset changed."
    }
    set label [expr {$kind eq "reported" ? "report" : "diff"}]
    set group [format "DFT_%s_%x" $label [clock microseconds]]
    set path [::dft_native::temporary]
    try {
        add wave -window $pane -position top -expand -group $group $full
        set cursor [wave cursor add -window $pane -time $mark -name $group]
        wave zoom range -window $pane $start $end
        if {[catch {::dft_native::verify_view $path $pane $group $full $cursor $start $end $mark} ok] || !$ok} {
            return "DFT  Wave update requested. Verify the group, cursor and range manually."
        }
        return "DFT  $kind located in $group at $mark."
    } finally {
        file delete -- $path
    }
}
