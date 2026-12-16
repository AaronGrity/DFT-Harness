# Data-only bridge. Source the tool-specific adapter by its trusted absolute path.
# No commands, paths or object names from the user are evaluated by Tcl.
if {[llength [info commands ::dft_focus]] || [llength [info commands ::dft_register]] ||
    [llength [info commands ::dft_unregister]] || [namespace exists ::dft_native]} {
    error "DFT adapter already loaded or command name in use."
}
namespace eval ::dft_native {
    variable root [file dirname [file dirname [file normalize [info script]]]]
    variable ref ""
    variable tool
    variable python /usr/bin/python3.9
    if {![file executable $python]} {set python /usr/bin/python3}
}

proc ::dft_native::encode {value} {
    if {$value eq ""} {return -}
    binary scan [encoding convertto utf-8 $value] H* encoded
    return $encoded
}

proc ::dft_native::decode {value} {
    if {$value eq "-"} {return ""}
    if {![regexp {^([0-9a-f]{2})+$} $value]} {error "Invalid DFT response."}
    return [encoding convertfrom utf-8 [binary format H* $value]]
}

proc ::dft_native::exchange {op args} {
    variable python
    variable root
    variable tool
    set wire [encode [pid]]
    foreach value $args {append wire " " [encode $value]}
    if {[string length $wire] > 12582912} {error "DFT input too large. Inspect manually."}
    if {[file isfile [file join $root dft.pyz]]} {
        set entry [list $python -IB [file join $root dft.pyz]]
    } elseif {[file isfile [file join $root agent.py]]} {
        set entry [list $python -EsB [file join $root agent.py]]
    } else {
        error "Missing installed DFT helper."
    }
    # Untrusted values travel only in the encoded stdin payload. Tcl exec also
    # recognises redirections in a list of arguments, so keep argv fixed.
    set failed [catch {exec {*}$entry focus $tool $op << $wire} response]
    set first [lindex [split $response "\n"] 0]
    if {[regexp {^ERROR ([a-f0-9]+)$} $first -> message]} {
        error [decode $message]
    }
    if {$failed || [string length $response] > 32768 ||
        ![regexp {^OK( [a-f0-9-]+)+$} $response]} {
        error "DFT helper failed. Check EDA.md and use manual navigation."
    }
    set result {}
    foreach value [lrange [split $response " "] 1 end] {
        lappend result [decode $value]
    }
    return $result
}

proc ::dft_native::enroll {args} {
    variable ref
    set value [lindex [exchange register {*}$args] 0]
    if {![regexp {^r[0-9a-f]{40}$} $value]} {error "Invalid DFT registration."}
    set ref $value
    puts "DFT  /attach $ref"
    return $ref
}

proc ::dft_native::check {token} {
    variable ref
    if {$ref eq ""} {error "No valid registration. Run dft_register in this session."}
    if {![regexp {^t[0-9a-f]{40}$} $token]} {error "Invalid DFT token."}
}

proc ::dft_unregister {} {
    set old $::dft_native::ref
    set ::dft_native::ref ""
    if {$old ne ""} {::dft_native::exchange discard $old}
    return
}

proc ::dft_native::temporary {} {
    # Only after the Python side has verified the private directory.
    set directory [file join $::env(HOME) .dft-focus]
    if {[info exists ::env(DFT_FOCUS_DIR)]} {set directory $::env(DFT_FOCUS_DIR)}
    close [file tempfile path [file join $directory check-XXXXXXXX]]
    return $path
}

proc ::dft_native::begin {token} {
    variable ref
    check $token
    if {[catch {state} reason]} {
        # Even a viewer that cannot describe its state must not reuse a request.
        catch {exchange cancel $token $ref}
        error $reason
    }
    return $reason
}
