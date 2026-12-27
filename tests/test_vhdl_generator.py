"""Tests for VHDL direct entity port-map generator."""

from ila_manager.generators.vhdl import generate_vhdl
from ila_manager.models import (
    Ila,
    Probe,
    ProbeMapping,
    RangeStep,
    Signal,
    TypeNode,
)


def test_vhdl_generator_direct_entity_and_1bit_syntax():
    signals = [
        Signal(name="rx_valid", kind="signal", type=TypeNode(kind="bit", base="std_logic"), line=1),
        Signal(
            name="rx_data",
            kind="signal",
            type=TypeNode(kind="vector", left=15, right=0, base="std_logic_vector"),
            line=2,
        ),
        Signal(
            name="pkt_cnt",
            kind="signal",
            type=TypeNode(kind="vector", left=7, right=0, base="unsigned"),
            line=3,
        ),
        Signal(
            name="int_cnt",
            kind="signal",
            type=TypeNode(kind="integer", left=0, right=255, base="integer"),
            line=4,
        ),
    ]

    ila = Ila(
        name="ila_0",
        clock="clk_100mhz",
        probes=[
            # Probe 0: 1-bit signal -> MUST generate probe0(0) => rx_valid
            Probe(index=0, mapping=ProbeMapping(signal="rx_valid"), width=1),
            # Probe 1: 8-bit slice of 16-bit vector -> probe1 => rx_data(15 downto 8)
            Probe(
                index=1,
                mapping=ProbeMapping(
                    signal="rx_data",
                    path=[RangeStep(left=15, right=8, ascending=False)],
                ),
                width=8,
            ),
            # Probe 2: unsigned vector -> probe2 => std_logic_vector(pkt_cnt)
            Probe(index=2, mapping=ProbeMapping(signal="pkt_cnt"), width=8),
            # Probe 3: integer -> uses intermediate signal
            Probe(index=3, mapping=ProbeMapping(signal="int_cnt"), width=8),
            # Probe 4: unmapped
            Probe(index=4, mapping=None, width=1),
        ],
    )

    vhdl = generate_vhdl(ila, signals=signals)

    # 1. Direct entity instantiation (no component declaration)
    assert "u_ila_0 : entity work.ila_0" in vhdl
    assert "port map (" in vhdl
    assert "clk" in vhdl and "clk_100mhz" in vhdl

    # 2. Strict 1-bit vector mapping syntax: probe0(0) => rx_valid
    assert "probe0(0)" in vhdl
    assert "rx_valid" in vhdl

    # 3. Vector slice: probe1 => rx_data(15 downto 8)
    assert "probe1" in vhdl
    assert "rx_data(15 downto 8)" in vhdl

    # 4. Unsigned conversion
    assert "std_logic_vector(pkt_cnt)" in vhdl

    # 5. Intermediate signal for integer
    assert "signal ila_ila_0_p3 : std_logic_vector(7 downto 0);" in vhdl
    assert "ila_ila_0_p3 <= std_logic_vector(to_unsigned(int_cnt, 8));" in vhdl
    assert "probe3" in vhdl and "ila_ila_0_p3" in vhdl

    # 6. Unmapped probe commented
    assert "-- probe4" in vhdl and "<unmapped>" in vhdl


def test_vhdl_generator_boolean_signed_and_1bit_intermediates():
    signals = [
        Signal(name="flag_b", kind="signal", type=TypeNode(kind="boolean", base="boolean"), line=1),
        Signal(
            name="int_signed",
            kind="signal",
            type=TypeNode(kind="integer", left=-100, right=100, base="integer range -100 to 100"),
            line=2,
        ),
        Signal(
            name="int_unconst",
            kind="signal",
            type=TypeNode(kind="integer", left=None, right=None, base="integer"),
            line=3,
        ),
        Signal(
            name="int_1bit",
            kind="signal",
            type=TypeNode(kind="integer", left=0, right=1, base="integer range 0 to 1"),
            line=4,
        ),
        Signal(
            name="enum_1bit",
            kind="signal",
            type=TypeNode(kind="enum", enum_literals=["OFF", "ON"], base="toggle_t"),
            line=5,
        ),
    ]

    ila = Ila(
        name="ila_types",
        probes=[
            Probe(index=0, mapping=ProbeMapping(signal="flag_b"), width=1),
            Probe(index=1, mapping=ProbeMapping(signal="int_signed"), width=8),
            Probe(index=2, mapping=ProbeMapping(signal="int_unconst"), width=32),
            Probe(index=3, mapping=ProbeMapping(signal="int_1bit"), width=1),
            Probe(index=4, mapping=ProbeMapping(signal="enum_1bit"), width=1),
        ],
    )

    vhdl = generate_vhdl(ila, signals=signals)
    assert "signal ila_ila_types_p0 : std_logic;" in vhdl
    assert "ila_ila_types_p0 <= '1' when flag_b else '0';" in vhdl
    assert "probe0(0) => ila_ila_types_p0," in vhdl

    assert "signal ila_ila_types_p1 : std_logic_vector(7 downto 0);" in vhdl
    assert "to_signed(int_signed, 8)" in vhdl

    assert "signal ila_ila_types_p2 : std_logic_vector(31 downto 0);" in vhdl
    assert "to_signed(int_unconst, 32)" in vhdl

    assert "signal ila_ila_types_p3 : std_logic_vector(0 downto 0);" in vhdl
    assert "probe3(0) => ila_ila_types_p3(0)," in vhdl

    assert "signal ila_ila_types_p4 : std_logic_vector(0 downto 0);" in vhdl
    assert "probe4(0) => ila_ila_types_p4(0)" in vhdl
