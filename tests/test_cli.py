"""Tests for the ila-manager CLI commands and security guards."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env is not None:
        merged_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "ila_manager", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=merged_env,
        timeout=20,
    )


def test_cli_generate_demo_project(tmp_path: Path):
    proj_path = REPO_ROOT / "examples" / "demo_project.ilaproj"
    res = _run_cli("generate", str(proj_path), "--ila", "ila_uart_rx", "--out", str(tmp_path))
    assert res.returncode == 0, res.stderr

    tcl_file = tmp_path / "ila_uart_rx.tcl"
    vhd_file = tmp_path / "ila_uart_rx_inst.vhd"
    v_file = tmp_path / "ila_uart_rx_inst.v"
    assert tcl_file.is_file()
    assert vhd_file.is_file()
    assert v_file.is_file()

    tcl_text = tcl_file.read_text(encoding="utf-8")
    assert 'set ila_name "ila_uart_rx"' in tcl_text
    assert "CONFIG.C_INPUT_PIPE_STAGES  {4}" in tcl_text

    vhd_text = vhd_file.read_text(encoding="utf-8")
    assert "u_ila_uart_rx : entity work.ila_uart_rx" in vhd_text
    assert "probe0(0) => rx_data" in vhd_text

    v_text = v_file.read_text(encoding="utf-8")
    assert "ila_uart_rx u_ila_uart_rx (" in v_text


def test_cli_parse_vhdl_and_verilog():
    res_vhdl = _run_cli("parse", str(REPO_ROOT / "examples" / "sample_uart_rx.vhd"))
    assert res_vhdl.returncode == 0, res_vhdl.stderr
    vhdl_data = json.loads(res_vhdl.stdout)
    assert "sample_uart_rx.rtl" in vhdl_data
    names_vhdl = {s["name"] for s in vhdl_data["sample_uart_rx.rtl"]}
    assert {"clk", "rx_byte", "state", "packet_cnt"} <= names_vhdl

    res_v = _run_cli("parse", str(REPO_ROOT / "examples" / "sample_fifo.v"))
    assert res_v.returncode == 0, res_v.stderr
    v_data = json.loads(res_v.stdout)
    assert "sample_fifo" in v_data
    by_name = {s["name"]: s for s in v_data["sample_fifo"]}
    assert by_name["clk"]["kind"] == "port_in"
    assert by_name["rd_data"]["kind"] == "port_out"


def test_cli_refuses_non_loopback_without_sandbox():
    clean_env = os.environ.copy()
    clean_env.pop("ILA_MANAGER_ROOT", None)
    clean_env.pop("ILA_MANAGER_STATELESS", None)
    res = subprocess.run(
        [sys.executable, "-m", "ila_manager", "serve", "--host", "0.0.0.0", "--no-browser"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=clean_env,
        timeout=20,
    )
    assert res.returncode == 2
    assert "Refusing to bind to non-loopback host" in res.stderr
