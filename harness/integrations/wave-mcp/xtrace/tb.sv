`timescale 1ps/1ps
module tb;
  reg scan_a, scan_b, ena, enb, clk;
  wire scan_out;
  chip dut(scan_a, scan_b, ena, enb, clk, scan_out);
  initial begin
`ifdef MASKED
    $dumpfile("masked.vcd");
`elsif MULTI
    $dumpfile("multi.vcd");
`elsif HIGHZ
    $dumpfile("highz.vcd");
`else
    $dumpfile("single.vcd");
`endif
    $dumpvars(0, tb);
    scan_a=0; scan_b=0; ena=0; enb=0; clk=0;
    #100 clk=1;
    #100 begin clk=0; scan_a=1'bx; end
`ifdef HIGHZ
    #150 scan_b=1'bz;
`else
    #150 scan_b=1'bx;
`endif
    #150;
`ifndef MASKED
    enb=1;
`endif
`ifdef MULTI
    ena=1;
`endif
    #14 if (scan_out !== 0) $fatal(1,"early change");
    #2;
`ifdef MASKED
    if (scan_out !== 0) $fatal(1,"mask failed");
`else
    if (scan_out !== 1'bx) $fatal(1,"expected X");
`endif
    #84 clk=1;
    #100 clk=0;
    #100 begin scan_a=0; scan_b=0; end
    #100 if (scan_out !== 0) $fatal(1,"did not recover");
    #100 clk=1;
    #5 $finish;
  end
endmodule
