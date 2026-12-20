"""Tests for FastAPI backend REST endpoints."""

from fastapi.testclient import TestClient

from ila_manager.server import app

client = TestClient(app)


def test_api_parse_hdl_content():
    vhdl_sample = """
    library ieee;
    use ieee.std_logic_1164.all;
    entity top is
        port (
            clk   : in  std_logic;
            data  : out std_logic_vector(7 downto 0)
        );
    end entity top;
    """
    res = client.post(
        "/api/hdl/parse",
        json={"files": [{"filename": "top.vhd", "content": vhdl_sample}]},
    )
    assert res.status_code == 200
    data = res.json()
    assert "top" in data["units"]
    signals = data["units"]["top"]
    assert len(signals) == 2
    assert signals[0]["name"] == "clk"
    assert signals[1]["name"] == "data"


def test_api_generate_code():
    req_body = {
        "ila": {
            "name": "ila_test",
            "pipe_stages": 4,
            "data_depth": 1024,
            "same_mu": True,
            "same_mu_cnt": 1,
            "probes": [
                {"index": 0, "width": 1, "probe_type": "DATA_AND_TRIGGER"},
                {"index": 1, "width": 8, "probe_type": "DATA"},
            ],
        },
        "signals": [
            {"name": "clk", "kind": "port_in", "type": {"kind": "bit", "base": "std_logic"}, "line": 1},
        ],
    }

    res = client.post("/api/generate", json=req_body)
    assert res.status_code == 200
    data = res.json()
    assert "create_ip -name ila" in data["tcl"]
    assert "CONFIG.C_INPUT_PIPE_STAGES  {4}" in data["tcl"]
    assert "u_ila_test : entity work.ila_test" in data["vhdl"]
    assert "ila_test u_ila_test (" in data["verilog"]


def test_api_i18n():
    res_en = client.get("/api/i18n/en")
    assert res_en.status_code == 200
    assert "app_title" in res_en.json()

    res_th = client.get("/api/i18n/th")
    assert res_th.status_code == 200
    assert "app_title" in res_th.json()


def test_api_fs_list_root_jail(monkeypatch, tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "top.vhd").write_text("", encoding="utf-8")

    monkeypatch.setenv("ILA_MANAGER_ROOT", str(tmp_path))

    res_outside_abs = client.get("/api/fs/list", params={"path": str(tmp_path.parent)})
    assert res_outside_abs.status_code == 403

    res_outside_rel = client.get("/api/fs/list", params={"path": "../"})
    assert res_outside_rel.status_code == 403

    res_inside_dot = client.get("/api/fs/list", params={"path": "."})
    assert res_inside_dot.status_code == 200

    res_inside_sub = client.get("/api/fs/list", params={"path": str(sub)})
    assert res_inside_sub.status_code == 200
    assert any(item["name"] == "top.vhd" for item in res_inside_sub.json()["items"])


def test_api_project_save_load_root_jail(monkeypatch, tmp_path):
    monkeypatch.setenv("ILA_MANAGER_ROOT", str(tmp_path))
    sample_project = {"name": "test_proj", "hdl_files": [], "ilas": []}

    res_save_abs = client.post(
        "/api/project/save",
        json={"file_path": str(tmp_path.parent / "evil.ilaproj"), "project": sample_project},
    )
    assert res_save_abs.status_code == 403

    res_save_trav = client.post(
        "/api/project/save",
        json={"file_path": "../evil.ilaproj", "project": sample_project},
    )
    assert res_save_trav.status_code == 403

    res_load_abs = client.post(
        "/api/project/load",
        json={"file_path": str(tmp_path.parent / "evil.ilaproj")},
    )
    assert res_load_abs.status_code == 403

    res_load_trav = client.post(
        "/api/project/load",
        json={"file_path": "../evil.ilaproj"},
    )
    assert res_load_trav.status_code == 403

    proj_file = tmp_path / "proj.ilaproj"
    res_save_ok = client.post(
        "/api/project/save",
        json={"file_path": "proj.ilaproj", "project": sample_project},
    )
    assert res_save_ok.status_code == 200
    assert proj_file.is_file()

    res_load_ok = client.post(
        "/api/project/load",
        json={"file_path": str(proj_file)},
    )
    assert res_load_ok.status_code == 200
    assert "ilas" in res_load_ok.json()["project"]


def test_api_i18n_invalid_lang():
    for bad_lang in ("xyz", "EN", "..", "%2e%2e"):
        res = client.get(f"/api/i18n/{bad_lang}")
        assert res.status_code == 404


def test_api_unset_root_unchanged(monkeypatch, tmp_path):
    monkeypatch.delenv("ILA_MANAGER_ROOT", raising=False)

    res_list = client.get("/api/fs/list", params={"path": str(tmp_path)})
    assert res_list.status_code == 200

    res_list_parent = client.get("/api/fs/list", params={"path": str(tmp_path.parent)})
    assert res_list_parent.status_code == 200

    proj_path = tmp_path / "unset_root.ilaproj"
    res_save = client.post(
        "/api/project/save",
        json={
            "file_path": str(proj_path),
            "project": {"name": "unset_proj", "hdl_files": [], "ilas": []},
        },
    )
    assert res_save.status_code == 200

    res_load = client.post(
        "/api/project/load",
        json={"file_path": str(proj_path)},
    )
    assert res_load.status_code == 200
    assert "ilas" in res_load.json()["project"]

