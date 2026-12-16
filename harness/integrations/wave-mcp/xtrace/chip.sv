`timescale 1ps/1ps
module compactor(input wire a, b, pass_a, pass_b, output wire y);
  wire left, right;
  and #10 mask_a(left, a, pass_a);
  and #10 mask_b(right, b, pass_b);
  xor #5 compact(y, left, right);
endmodule

module chip(input wire scan_a, scan_b, ena, enb, clk, output wire scan_out);
  compactor u_compact(.a(scan_a), .b(scan_b), .pass_a(ena), .pass_b(enb), .y(scan_out));
endmodule
