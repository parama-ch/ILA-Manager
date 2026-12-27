"""Tests for Vivado TCL generator."""

from ila_manager.generators.tcl import generate_tcl
from ila_manager.models import Ila, Probe


def test_tcl_generator_default_pipe_stages():
    ila = Ila(
        name="my_ila",
        clock="clk",
        pipe_stages=4,  # default is 4!
        data_depth=2048,
        same_mu=True,
        same_mu_cnt=2,
        probes=[
            Probe(index=0, width=1, probe_type="DATA_AND_TRIGGER"),
            Probe(index=1, width=16, probe_type="DATA"),
            Probe(index=2, width=32, probe_type="TRIGGER"),
        ],
    )

    tcl = generate_tcl(ila)

    # Check existence check
    assert 'if {[llength [get_ips -quiet $ila_name]] == 0}' in tcl
    assert 'create_ip -name ila -vendor xilinx.com -library ip -module_name $ila_name' in tcl

    # Check properties
    assert "CONFIG.C_NUM_OF_PROBES      {3}" in tcl
    assert "CONFIG.C_INPUT_PIPE_STAGES  {4}" in tcl
    assert "CONFIG.C_DATA_DEPTH         {2048}" in tcl
    assert "CONFIG.ALL_PROBE_SAME_MU    {true}" in tcl
    assert "CONFIG.ALL_PROBE_SAME_MU_CNT {2}" in tcl

    # Check probe types: 0 = DATA_AND_TRIGGER, 1 = DATA, 2 = TRIGGER
    assert "CONFIG.C_PROBE0_WIDTH {1}  CONFIG.C_PROBE0_TYPE {0}" in tcl
    assert "CONFIG.C_PROBE1_WIDTH {16}  CONFIG.C_PROBE1_TYPE {1}" in tcl
    assert "CONFIG.C_PROBE2_WIDTH {32}  CONFIG.C_PROBE2_TYPE {2}" in tcl

    # Check targets and synthesis run
    assert "generate_target all" in tcl
    assert "launch_runs ${ila_name}_synth_1" in tcl


def test_tcl_generator_individual_mu():
    ila = Ila(
        name="my_ila",
        same_mu=False,
        probes=[
            Probe(index=0, width=1, mu_cnt=1),
            Probe(index=1, width=8, mu_cnt=4),
        ],
    )

    tcl = generate_tcl(ila)
    assert "CONFIG.ALL_PROBE_SAME_MU    {false}" in tcl
    assert "CONFIG.C_PROBE0_MU_CNT {1}" in tcl
    assert "CONFIG.C_PROBE1_MU_CNT {4}" in tcl


def test_tcl_generator_injection_escaping():
    import re

    from ila_manager.models import ProbeMapping, Signal, TypeNode

    bad_name = 'ila_[exec rm -rf /]_$env(HOME)_{braces}_"quotes"\n[exec evil]'
    bad_dir = '/tmp/[exec rm -rf /]/$env(HOME)/{dir}/"sub"\nexec pwn'
    bad_sig = 'sig_[exec rm -rf /]_$env(HOME)_{sig}_"q"\nexec pwn'

    ila = Ila(
        name=bad_name,
        ip_dir=bad_dir,
        probes=[
            Probe(
                index=0,
                width=1,
                mapping=ProbeMapping(signal=bad_sig),
            ),
        ],
    )
    signals = [
        Signal(
            name=bad_sig,
            kind="signal",
            type=TypeNode(kind="unknown"),
            line=1,
        )
    ]

    tcl = generate_tcl(ila, signals=signals)

    assert "if {[llength [get_ips -quiet $ila_name]] == 0}" in tcl
    assert "CONFIG.C_INPUT_PIPE_STAGES  {4}" in tcl

    expected_name = r'ila_\[exec rm -rf /]_\$env(HOME)_{braces}_\"quotes\"\n\[exec evil]'
    expected_dir = r'/tmp/\[exec rm -rf /]/\$env(HOME)/{dir}/\"sub\"\nexec pwn'
    assert f'set ila_name "{expected_name}"' in tcl
    assert f'-dir "{expected_dir}"' in tcl

    assert '# Vivado ILA Configuration Script: ila_[exec rm -rf /]_$env(HOME)_{braces}_"quotes" [exec evil]' in tcl
    assert "# WARNING: Probe 0 ('sig_[exec rm -rf /]_$env(HOME)_{sig}_\"q\" exec pwn') has an unresolved type; defaulted to 1 bit(s)." in tcl

    live_lines = [
        line for line in tcl.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    live_tcl = "\n".join(live_lines)
    assert not re.search(r"(?<!\\)\[exec rm -rf /\]", live_tcl)
    assert not re.search(r"(?<!\\)\[exec evil\]", live_tcl)
    assert not re.search(r"(?<!\\)\$env\(HOME\)", live_tcl)
    assert not re.search(r'(?<!\\)"quotes"', live_tcl)
    assert not re.search(r'(?<!\\)"sub"', live_tcl)
    assert not any(line.lstrip().startswith("exec pwn") for line in live_lines)


def test_tcl_generator_ordinary_names_unchanged():
    from ila_manager.models import ProbeMapping, Signal, TypeNode

    ila = Ila(
        name="ila_ordinary",
        ip_dir="/proj/ip",
        probes=[
            Probe(
                index=0,
                width=8,
                mapping=ProbeMapping(signal="rx_data"),
            ),
        ],
    )
    signals = [
        Signal(
            name="rx_data",
            kind="signal",
            type=TypeNode(kind="unknown"),
            line=10,
        )
    ]

    tcl = generate_tcl(ila, signals=signals)

    assert "# Vivado ILA Configuration Script: ila_ordinary" in tcl
    assert "# WARNING: Probe 0 ('rx_data') has an unresolved type; defaulted to 8 bit(s)." in tcl
    assert 'set ila_name "ila_ordinary"' in tcl
    assert 'create_ip -name ila -vendor xilinx.com -library ip -module_name $ila_name -dir "/proj/ip"' in tcl
    assert "if {[llength [get_ips -quiet $ila_name]] == 0}" in tcl
    assert "CONFIG.C_INPUT_PIPE_STAGES  {4}" in tcl

