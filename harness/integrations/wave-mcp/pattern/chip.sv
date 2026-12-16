`timescale 1ps/1ps
module scan_ff(input wire D, SI, SE, CK, R, output wire Q);
  reg state;
  always @(posedge CK or posedge R)
    if (R) state <= 0;
    else state <= SE ? SI : D;
  buf(Q, state);
  specify
    (CK => Q) = (1, 1);
    (R => Q) = (1, 1);
  endspecify
endmodule

module chip(input wire clk, mid_clk, rst, se, data, spare, noise, unmask, output wire so);
  wire blocked, d0, q0, q1, q2;
  and (blocked, noise, unmask);
  xor #3 (d0, data, blocked);
  scan_ff ff0(.CK(clk), .R(rst), .D(d0), .SI(spare), .SE(se), .Q(q0));
  scan_ff ff1(.CK(mid_clk), .R(rst), .D(spare), .SI(q0), .SE(se), .Q(q1));
  scan_ff ff2(.CK(clk), .R(rst), .D(spare), .SI(q1), .SE(se), .Q(q2));
  buf #4 (so, q2);
endmodule
