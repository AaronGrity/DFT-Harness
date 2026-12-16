`timescale 1ps/1ps
module state_cell(input wire CK, output reg Q);
  always @(posedge CK) Q <= 1'b0;
endmodule

module wrapper(input wire sel, bypass, clk, output wire scan_out);
  wire from_cell, chosen;
  state_cell u_state(.CK(clk), .Q(from_cell));
  assign chosen = sel ? from_cell : bypass;
  assign scan_out = ~chosen;
endmodule
