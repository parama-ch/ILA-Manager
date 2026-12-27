"""Tests for Verilog / SystemVerilog parser."""

from ila_manager.parser.verilog import parse_verilog

VERILOG_SAMPLE = """
module fifo_ctrl #(
    parameter DATA_WIDTH = 32,
    parameter DEPTH = 16
) (
    input clk,
    input rst_n,
    input wr_en,
    input [DATA_WIDTH-1:0] wr_data,
    output reg full,
    output reg [3:0] count
);

    localparam ADDR_BITS = 4;

    reg [DATA_WIDTH-1:0] mem [0:DEPTH-1];
    wire [ADDR_BITS-1:0] wr_ptr;
    reg [ADDR_BITS-1:0] rd_ptr;
    logic status_flag;
    logic [7:0] debug_bus;

    // module logic
endmodule
"""


def test_parse_verilog():
    modules = parse_verilog(VERILOG_SAMPLE, filename="fifo_ctrl.v")
    assert "fifo_ctrl" in modules
    signals = modules["fifo_ctrl"]
    sig_map = {s.name: s for s in signals}

    # Ports
    assert "clk" in sig_map
    assert sig_map["clk"].kind == "port_in"
    assert sig_map["clk"].type.computed_width() == 1

    assert "wr_data" in sig_map
    assert sig_map["wr_data"].type.kind == "vector"
    assert sig_map["wr_data"].type.left == 31
    assert sig_map["wr_data"].type.right == 0
    assert sig_map["wr_data"].type.computed_width() == 32

    assert "count" in sig_map
    assert sig_map["count"].kind == "port_out"
    assert sig_map["count"].type.computed_width() == 4

    # Internal nets
    assert "wr_ptr" in sig_map
    assert sig_map["wr_ptr"].type.computed_width() == 4

    assert "status_flag" in sig_map
    assert sig_map["status_flag"].type.computed_width() == 1

    assert "debug_bus" in sig_map
    assert sig_map["debug_bus"].type.computed_width() == 8

    # Unpacked memory array
    assert "mem" in sig_map
    assert sig_map["mem"].type.kind == "array"
    assert sig_map["mem"].type.left == 0
    assert sig_map["mem"].type.right == 15
    assert sig_map["mem"].type.element.computed_width() == 32
    assert sig_map["mem"].type.computed_width() == 16 * 32


def test_parse_verilog_non_ansi_and_sv_edge_cases():
    non_ansi = """
    module legacy_mod(clk, data, io_bus);
        input wire clk;
        output reg [7:0] data;
        inout wire [3:0] io_bus;
        reg reg_flag;
    endmodule
    """
    mods = parse_verilog(non_ansi, filename="legacy.v")
    sig_map = {s.name: s for s in mods["legacy_mod"]}
    assert "reg" not in sig_map
    assert sig_map["clk"].kind == "port_in"
    assert sig_map["data"].kind == "port_out"
    assert sig_map["data"].type.computed_width() == 8
    assert sig_map["io_bus"].kind == "port_inout"
    assert sig_map["io_bus"].type.computed_width() == 4
    assert sig_map["reg_flag"].kind == "signal"

    sv_ansi = """
    module sv_mod (
        input logic signed [15:0] x, y,
        output bit ready = 1'b0,
        input [3:0] nibble
    );
    endmodule
    """
    sv_mods = parse_verilog(sv_ansi, filename="sv_mod.sv")
    sv_map = {s.name: s for s in sv_mods["sv_mod"]}
    assert sv_map["x"].kind == "port_in"
    assert sv_map["x"].type.computed_width() == 16
    assert sv_map["y"].kind == "port_in"
    assert sv_map["y"].type.computed_width() == 16
    assert sv_map["ready"].kind == "port_out"
    assert sv_map["ready"].type.computed_width() == 1
    assert sv_map["nibble"].kind == "port_in"
    assert sv_map["nibble"].type.computed_width() == 4
