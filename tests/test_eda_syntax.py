"""EDA compilation checks for generated VHDL, Verilog, and example TCL."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from ila_manager.generators.verilog import generate_verilog
from ila_manager.generators.vhdl import generate_vhdl
from ila_manager.models import FieldStep, Ila, IndexStep, Probe, ProbeMapping, RangeStep
from ila_manager.parser.verilog import parse_verilog
from ila_manager.parser.vhdl import parse_vhdl_multi

REPO_ROOT = Path(__file__).resolve().parent.parent


def _require_tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        if os.environ.get("ILA_REQUIRE_EDA") == "1":
            pytest.fail(f"Required EDA tool '{name}' not found on PATH (ILA_REQUIRE_EDA=1)")
        pytest.skip(f"EDA tool '{name}' not installed")
    return path


def test_demo_tcl_has_no_unescaped_brackets_in_quotes():
    demo_tcl = (REPO_ROOT / "examples" / "demo_ila_0.tcl").read_text(encoding="utf-8")
    for lineno, line in enumerate(demo_tcl.splitlines(), start=1):
        if '"' in line:
            assert not re.search(r"(?<!\\)\[ILA-Manager\]", line), (
                f"Unescaped [ILA-Manager] in examples/demo_ila_0.tcl:{lineno}"
            )


@pytest.mark.eda
def test_vhdl_examples_and_generated_instantiation_compile_with_ghdl(tmp_path: Path):
    ghdl = _require_tool("ghdl")

    axis_pkg = (REPO_ROOT / "examples" / "axis_pkg.vhd").read_text(encoding="utf-8")
    uart_rx = (REPO_ROOT / "examples" / "sample_uart_rx.vhd").read_text(encoding="utf-8")

    (tmp_path / "axis_pkg.vhd").write_text(axis_pkg, encoding="utf-8")
    (tmp_path / "sample_uart_rx.vhd").write_text(uart_rx, encoding="utf-8")

    tb_src = """
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
use work.axis_pkg.all;

entity tb_ila_all_types is
    port (
        clk : in std_logic
    );
end entity tb_ila_all_types;

architecture rtl of tb_ila_all_types is
    type state_t is (s_idle, s_run, s_wait, s_done);
    type toggle_t is (t_off, t_on);
    signal sig_bit      : std_logic := '0';
    signal sig_vec      : std_logic_vector(15 downto 0) := (others => '0');
    signal sig_u        : unsigned(7 downto 0) := (others => '0');
    signal sig_s        : signed(7 downto 0) := (others => '0');
    signal sig_bool     : boolean := false;
    signal sig_pos_int  : integer range 0 to 100 := 0;
    signal sig_neg_int  : integer range -100 to 100 := 0;
    signal sig_plain    : integer := 0;
    signal sig_1b_int   : integer range 0 to 1 := 0;
    signal sig_enum     : state_t := s_idle;
    signal sig_1b_enum  : toggle_t := t_off;
    signal sig_arr      : byte_buffer_t := (others => (others => '0'));
    signal sig_rec      : axis_stream_t := (
        tdata  => (others => '0'),
        tkeep  => (others => '0'),
        tvalid => '0',
        tlast  => '0'
    );
begin
    -- PLACEHOLDER
end architecture rtl;
"""
    units, _ = parse_vhdl_multi([("axis_pkg.vhd", axis_pkg), ("tb_ila_all_types.vhd", tb_src)])
    signals = units["tb_ila_all_types.rtl"]
    sig_map = {s.name: s for s in signals}

    ila = Ila(
        name="ila_test",
        clock="clk",
        probes=[
            Probe(index=0, mapping=ProbeMapping(signal="sig_bit"), width=1),
            Probe(
                index=1,
                mapping=ProbeMapping(signal="sig_vec", path=[RangeStep(left=15, right=8, ascending=False)]),
                width=8,
            ),
            Probe(index=2, mapping=ProbeMapping(signal="sig_u"), width=8),
            Probe(index=3, mapping=ProbeMapping(signal="sig_s"), width=8),
            Probe(index=4, mapping=ProbeMapping(signal="sig_bool"), width=1),
            Probe(index=5, mapping=ProbeMapping(signal="sig_pos_int"), width=sig_map["sig_pos_int"].type.computed_width()),
            Probe(index=6, mapping=ProbeMapping(signal="sig_neg_int"), width=sig_map["sig_neg_int"].type.computed_width()),
            Probe(index=7, mapping=ProbeMapping(signal="sig_plain"), width=sig_map["sig_plain"].type.computed_width()),
            Probe(index=8, mapping=ProbeMapping(signal="sig_1b_int"), width=1),
            Probe(index=9, mapping=ProbeMapping(signal="sig_enum"), width=sig_map["sig_enum"].type.computed_width()),
            Probe(index=10, mapping=ProbeMapping(signal="sig_1b_enum"), width=1),
            Probe(index=11, mapping=ProbeMapping(signal="sig_arr", path=[IndexStep(index=2)]), width=8),
            Probe(index=12, mapping=ProbeMapping(signal="sig_rec", path=[FieldStep(field="tdata")]), width=32),
        ],
    )

    gen = generate_vhdl(ila, signals=signals)

    decl_marker = "-- [Place in architecture declarative region (before 'begin')]"
    stmt_marker = "-- [Place in architecture statement region (after 'begin')]"
    inst_marker = "u_ila_test : entity work.ila_test"

    decls = gen.split(decl_marker, 1)[1].split(stmt_marker, 1)[0].strip()
    stmts = gen.split(stmt_marker, 1)[1].split(inst_marker, 1)[0].strip()
    inst = inst_marker + gen.split(inst_marker, 1)[1]

    stub_ports = ["        clk : in std_logic"]
    for p in ila.probes:
        stub_ports.append(f"        probe{p.index} : in std_logic_vector({p.width - 1} downto 0)")
    stub_vhdl = (
        "library ieee;\n"
        "use ieee.std_logic_1164.all;\n"
        "entity ila_test is\n"
        "    port (\n"
        + ";\n".join(stub_ports)
        + "\n    );\n"
        "end entity ila_test;\n"
        "architecture stub of ila_test is\nbegin\nend architecture stub;\n"
    )
    (tmp_path / "ila_test.vhd").write_text(stub_vhdl, encoding="utf-8")

    wrapped = tb_src.replace(
        "begin\n    -- PLACEHOLDER",
        f"{decls}\nbegin\n{stmts}\n{inst}",
    )
    (tmp_path / "tb_ila_all_types.vhd").write_text(wrapped, encoding="utf-8")

    for fname in ("axis_pkg.vhd", "sample_uart_rx.vhd", "ila_test.vhd", "tb_ila_all_types.vhd"):
        res = subprocess.run(
            [ghdl, "-a", "--std=08", fname],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res.returncode == 0, f"GHDL failed on {fname}:\n{res.stdout}\n{res.stderr}"


@pytest.mark.eda
def test_verilog_example_and_generated_instantiation_compile_with_iverilog(tmp_path: Path):
    iverilog = _require_tool("iverilog")

    fifo_text = (REPO_ROOT / "examples" / "sample_fifo.v").read_text(encoding="utf-8")
    (tmp_path / "sample_fifo.v").write_text(fifo_text, encoding="utf-8")

    parsed = parse_verilog(fifo_text, filename="sample_fifo.v")
    signals = parsed["sample_fifo"]

    ila = Ila(
        name="ila_v_test",
        clock="clk",
        probes=[
            Probe(index=0, mapping=ProbeMapping(signal="wr_en"), width=1),
            Probe(
                index=1,
                mapping=ProbeMapping(signal="wr_data", path=[RangeStep(left=15, right=8, ascending=False)]),
                width=8,
            ),
            Probe(index=2, mapping=ProbeMapping(signal="count"), width=5),
            Probe(index=3, mapping=ProbeMapping(signal="memory", path=[IndexStep(index=2)]), width=32),
        ],
    )
    gen = generate_verilog(ila, signals=signals)

    wrapper = f"""
module ila_v_test (
    input wire clk,
    input wire [0:0] probe0,
    input wire [7:0] probe1,
    input wire [4:0] probe2,
    input wire [31:0] probe3
);
endmodule

module tb_v_wrap;
    wire clk = 1'b0;
    wire wr_en = 1'b0;
    wire [31:0] wr_data = 32'd0;
    wire [4:0] count = 5'd0;
    wire [31:0] memory [0:15];
    assign memory[2] = 32'd0;
{gen}
endmodule
"""
    (tmp_path / "tb_v_wrap.sv").write_text(wrapper, encoding="utf-8")

    res = subprocess.run(
        [iverilog, "-g2012", "-t", "null", "sample_fifo.v", "tb_v_wrap.sv"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, f"iverilog failed:\n{res.stdout}\n{res.stderr}"
