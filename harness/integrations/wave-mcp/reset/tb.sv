`timescale 1ps/1ps
module tb;
  reg a, b, mask, clk;
  wire q0, q1;
  chip dut(a, b, mask, clk, q0, q1);
  initial begin
`ifdef CONTROL
    $dumpfile("control.vcd");
`else
    $dumpfile("overlap.vcd");
`endif
    $dumpvars(0,tb);
    clk=0; a=1; b=0; mask=0;
    #100 clk=1;
    #100 clk=0;
    #300 clk=1;
    #500 clk=0;
`ifdef CONTROL
    #30 a=0;
    #120 b=1;
`else
    #30 b=1;
    #120 a=0;
`endif
    #50 $display("t=%0t Y=%b R=%b Q=%b", $time, dut.gate.Y, dut.right.state.R, q1);
`ifdef CONTROL
    if (q1 !== 1'b1) $fatal(1, "unexpected clear");
`else
    if (q1 !== 1'b0) $fatal(1, "expected clear");
`endif
    #300 clk=1;
    #500 clk=0;
    #1 $finish;
  end
endmodule
