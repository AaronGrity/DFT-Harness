`timescale 1ps/1ps
module select_tb;
  reg sel, bypass, clk;
  wire scan_out;
  wrapper dut(sel, bypass, clk, scan_out);
  initial begin
    $dumpfile("select.vcd");
    $dumpvars(0,select_tb);
    sel=0; bypass=0; clk=0;
    #200 begin sel=1; bypass=1'bx; end
    #1 if (scan_out !== 1'bx) $fatal(1, "missing initial X");
    #199 clk=1;
    #1 if (scan_out !== 1) $fatal(1, "unselected X leaked");
    #99 clk=0;
    #1 $finish;
  end
endmodule
