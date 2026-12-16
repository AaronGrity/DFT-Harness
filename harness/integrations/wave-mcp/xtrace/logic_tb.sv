`timescale 1ps/1ps
module logic_tb;
  reg a,b,s;
  reg [3:0] states;
  wire va, vn, vo, vr, vx, ve, vi, vb, vm, vw;
  and g1(va, a, b);
  nand g2(vn, a, b);
  or g3(vo, a, b);
  nor g4(vr, a, b);
  xor g5(vx, a, b);
  xnor g6(ve, a, b);
  not g7(vi, a);
  buf g8(vb, a);
  assign vm = s ? a : b;
  assign vw = a;
  integer i,j,k;
  initial begin
    states=4'bzx10;
    for(i=0;i<4;i=i+1) for(j=0;j<4;j=j+1) for(k=0;k<4;k=k+1) begin
      a=states[i]; b=states[j]; s=states[k];
      #1 $display("%b%b%b %b%b%b%b%b%b%b%b%b%b",a,b,s,va,vn,vo,vr,vx,ve,vi,vb,vm,vw);
    end
    $finish;
  end
endmodule
