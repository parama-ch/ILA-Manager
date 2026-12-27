"""Import ILA configurations from Vivado TCL scripts."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from ila_manager.models import MAX_PROBES, Ila, Probe, ProbeType

TYPE_INT_TO_NAME: Dict[int, ProbeType] = {
    0: "DATA_AND_TRIGGER",
    1: "DATA",
    2: "TRIGGER",
}


def _unescape_tcl_dq(value: str) -> str:
    """Basic unescape for double-quoted Tcl string literals."""
    return (
        value.replace(r"\"", '"')
        .replace(r"\[", "[")
        .replace(r"\$", "$")
        .replace(r"\\", "\\")
    )


def _parse_int(
    raw: str,
    name: str,
    min_val: Optional[int] = None,
    max_val: Optional[int] = None,
) -> int:
    try:
        val = int(raw.strip())
    except (ValueError, TypeError):
        raise ValueError(f"Invalid integer for {name}: {raw!r}")
    if min_val is not None and val < min_val:
        raise ValueError(f"{name} ({val}) must be >= {min_val}")
    if max_val is not None and val > max_val:
        raise ValueError(f"{name} ({val}) must be <= {max_val}")
    return val


def _extract_tcl_vars(text: str) -> Dict[str, str]:
    """Extract simple 'set var value' assignments from a TCL script."""
    vars_map: Dict[str, str] = {}
    for m in re.finditer(
        r'^\s*set\s+([a-zA-Z0-9_]+)\s+(?:"((?:\\.|[^"\\])*)"|\{([^}]*)\}|([^\s;#]+))',
        text,
        re.MULTILINE,
    ):
        name = m.group(1)
        if m.group(2) is not None:
            vars_map[name] = _unescape_tcl_dq(m.group(2))
        elif m.group(3) is not None:
            vars_map[name] = m.group(3)
        elif m.group(4) is not None:
            vars_map[name] = m.group(4)
    return vars_map


def _resolve_tcl_token(token: str, tcl_vars: Dict[str, str]) -> str:
    clean = token.strip()
    if clean.startswith('"') and clean.endswith('"') and len(clean) >= 2:
        clean = _unescape_tcl_dq(clean[1:-1])
    elif clean.startswith("{") and clean.endswith("}") and len(clean) >= 2:
        clean = clean[1:-1]
    m_var = re.fullmatch(r"\$\{?([a-zA-Z0-9_]+)\}?", clean)
    if m_var and m_var.group(1) in tcl_vars:
        return tcl_vars[m_var.group(1)]
    return clean


def import_from_tcl(text: str) -> Optional[Ila]:
    """Parse a Vivado TCL script containing ILA IP properties and return an Ila object."""
    tcl_vars = _extract_tcl_vars(text)

    # 1. Module name from create_ip or get_ips (supports $var references)
    module_name = "ila_0"
    m_create = re.search(
        r'\bcreate_ip\b.*?-module_name\s+("(?:\\.|[^"\\])*"|\{[^}]*\}|\$\{?[a-zA-Z0-9_]+\}?|[a-zA-Z0-9_]+)',
        text,
    )
    if m_create:
        module_name = _resolve_tcl_token(m_create.group(1), tcl_vars)
    else:
        m_get = re.search(
            r'\[get_ips(?:\s+-quiet)?\s+("(?:\\.|[^"\\])*"|\{[^}]*\}|\$\{?[a-zA-Z0-9_]+\}?|[a-zA-Z0-9_]+)\]',
            text,
        )
        if m_get:
            module_name = _resolve_tcl_token(m_get.group(1), tcl_vars)

    # 2. Extract CONFIG properties from set_property -dict [list ...] [get_ips ...]
    # Clean continuation backslashes
    clean_text = text.replace("\\\n", " ")

    props: Dict[str, str] = {}
    prop_matches = re.finditer(
        r"CONFIG\.([a-zA-Z0-9_]+)\s*\{([^}]*)\}", clean_text
    )
    for pm in prop_matches:
        k = pm.group(1).upper()
        v = pm.group(2).strip()
        props[k] = v

    if not props:
        return None

    # Global options with safe bounds
    num_probes = _parse_int(props.get("C_NUM_OF_PROBES", "1"), "C_NUM_OF_PROBES", min_val=1, max_val=MAX_PROBES)
    pipe_stages = _parse_int(props.get("C_INPUT_PIPE_STAGES", "4"), "C_INPUT_PIPE_STAGES", min_val=0, max_val=64)
    data_depth = _parse_int(props.get("C_DATA_DEPTH", "1024"), "C_DATA_DEPTH", min_val=1)
    strg_qual = props.get("C_EN_STRG_QUAL", "0") in ("1", "true", "TRUE")
    same_mu_str = props.get("ALL_PROBE_SAME_MU", "true").lower()
    same_mu = same_mu_str in ("true", "1")
    same_mu_cnt = _parse_int(props.get("ALL_PROBE_SAME_MU_CNT", "1"), "ALL_PROBE_SAME_MU_CNT", min_val=1, max_val=16)

    # Build probes list
    probes: List[Probe] = []
    for i in range(num_probes):
        width = _parse_int(props.get(f"C_PROBE{i}_WIDTH", "1"), f"C_PROBE{i}_WIDTH", min_val=1, max_val=4096)
        type_code = _parse_int(props.get(f"C_PROBE{i}_TYPE", "0"), f"C_PROBE{i}_TYPE", min_val=0, max_val=2)
        mu_cnt = _parse_int(props.get(f"C_PROBE{i}_MU_CNT", str(same_mu_cnt)), f"C_PROBE{i}_MU_CNT", min_val=1, max_val=16)
        probe_type = TYPE_INT_TO_NAME.get(type_code, "DATA_AND_TRIGGER")

        probes.append(
            Probe(
                index=i,
                width=width,
                probe_type=probe_type,
                mu_cnt=mu_cnt,
            )
        )

    return Ila(
        name=module_name,
        pipe_stages=pipe_stages,
        data_depth=data_depth,
        same_mu=same_mu,
        same_mu_cnt=same_mu_cnt,
        strg_qual=strg_qual,
        probes=probes,
    )
