`timescale 1ps/1ps
module cone(input wire A, B, mask, output wire Y);
  wire both_high;
  and g1(both_high, A, B);
  nor g2(Y, both_high, mask);
endmodule

module ff(input wire CK, R, output reg Q);
  always @(posedge CK or posedge R)
    if (R) Q <= #8 0;
    else Q <= #8 1;
endmodule

module lane(input wire clk, rst_n, output wire q);
  wire reset;
  not #5 i_reset(reset, rst_n);
  ff state(.CK(clk), .R(reset), .Q(q));
endmodule

module chip(input wire a, b, mask, clk, output wire q0, q1);
  wire suspect, branch;
  cone gate(.A(a), .B(b), .mask(mask), .Y(suspect));
  buf #10 fanout(branch, suspect);
  lane left(.clk(clk), .rst_n(branch), .q(q0));
  lane right(.clk(clk), .rst_n(branch), .q(q1));
endmodule
