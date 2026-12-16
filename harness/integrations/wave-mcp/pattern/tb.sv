`timescale 1ps/1ps
module tb;
  reg clk=0, mid_clk=0, rst=0, se=0, data=0, spare=0, noise=1'bx, unmask=0;
  wire so;
  chip dut(.*);
  string mode;
  initial begin
    if (!$value$plusargs("mode=%s", mode)) $finish;
    $dumpfile({mode, ".vcd"});
    $dumpvars(0, tb);
    $sdf_annotate("scan.sdf", dut);
    #5 rst=1;
    #25 rst=0;
    #30 data=1;
    #10 if (mode=="unknown" || mode=="multi" || mode=="replay") data=1'bx;
        if (mode=="multi") unmask=1;
        if (mode=="wrong") data=0;
        if (mode=="enable") se=1;
        if (mode=="se_x") se=1'bx;
    #10 if (mode=="replay") data=1;
    #14 if (mode=="timing") data=1'bx;
    #41 if (mode=="reset") rst=1;
    #15 rst=0;
    #10 se=1;
    #180;
    if (mode=="replay") $display("Replayed original compare at strobe");
    if (so !== 1'b1) begin
      $display("%0dps: Simulated response %b pattern 7 cycle 41", $time, so);
      $display("%0dps: Expected  response 1 pattern 7 cycle 41", $time);
      $display("%0dps: Mismatch at pin 0 name so, Simulated %b, Expected 1", $time, so);
      $display("%0dps: Mismatch on chain: serial0 at shift cycle: 2", $time);
      $display("Number of miscompares = 1");
    end else $display("Number of miscompares = 0");
    #80 $finish;
  end
  initial begin
    #100 clk=1; mid_clk=1;
    #30 clk=0; mid_clk=0;
    #70 clk=1; if (mode!="clock") mid_clk=1;
    #30 clk=0; mid_clk=0;
    #70 if (mode!="mainclock") clk=1; mid_clk=1;
    #30 clk=0; mid_clk=0;
    #70 clk=1; mid_clk=1;
  end
endmodule
