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


def test_api_blocks_cross_origin_and_no_cors_headers():
    for method, url, kwargs in (
        ("GET", "/api/fs/list", {"params": {"path": "."}}),
        ("POST", "/api/project/save", {"json": {"file_path": "x.ilaproj", "project": {}}}),
        ("POST", "/api/generate", {"json": {"ila": {"name": "ila_0", "probes": []}}}),
    ):
        res = client.request(method, url, headers={"Origin": "https://evil.example"}, **kwargs)
        assert res.status_code == 403
        assert "access-control-allow-origin" not in {k.lower() for k in res.headers}

    # Opaque 'null' origin must also fail closed
    res_null = client.get("/api/fs/list", headers={"Origin": "null"})
    assert res_null.status_code == 403


def test_api_blocks_untrusted_host_header():
    res = client.get("/api/fs/list", headers={"Host": "evil.example:8765"})
    assert res.status_code == 403
    assert "Forbidden host" in res.json()["detail"]

    res_local = client.get("/api/i18n/en", headers={"Host": "127.0.0.1:8765"})
    assert res_local.status_code == 200


def test_api_project_extension_and_missing_file_no_path_leak(monkeypatch, tmp_path):
    monkeypatch.setenv("ILA_MANAGER_ROOT", str(tmp_path))

    res_save_bad = client.post(
        "/api/project/save",
        json={"file_path": "notes.txt", "project": {"version": 1, "source_files": [], "ilas": []}},
    )
    assert res_save_bad.status_code == 400

    res_load_bad = client.post("/api/project/load", json={"file_path": "notes.txt"})
    assert res_load_bad.status_code == 400

    missing_path = str(tmp_path / "does_not_exist.ilaproj")
    res_missing = client.post("/api/project/load", json={"file_path": missing_path})
    assert res_missing.status_code == 404
    assert str(tmp_path) not in res_missing.text


def test_api_fs_list_clamps_parent_path_at_root(monkeypatch, tmp_path):
    monkeypatch.setenv("ILA_MANAGER_ROOT", str(tmp_path))
    sub = tmp_path / "child"
    sub.mkdir()

    res_root = client.get("/api/fs/list", params={"path": "."})
    assert res_root.status_code == 200
    assert res_root.json()["parent_path"] is None

    res_child = client.get("/api/fs/list", params={"path": str(sub)})
    assert res_child.status_code == 200
    assert res_child.json()["parent_path"] == str(tmp_path.resolve())


def test_api_stateless_mode_blocks_disk_allows_memory(monkeypatch):
    monkeypatch.setenv("ILA_MANAGER_STATELESS", "1")

    assert client.get("/api/fs/list").status_code == 403
    assert client.post("/api/project/save", json={"file_path": "a.ilaproj", "project": {}}).status_code == 403
    assert client.post("/api/project/load", json={"file_path": "a.ilaproj"}).status_code == 403
    assert client.post("/api/hdl/parse", json={"paths": ["/etc/passwd"]}).status_code == 403

    res_mem = client.post("/api/generate", json={"ila": {"name": "ila_0", "probes": []}})
    assert res_mem.status_code == 200
    assert "create_ip" in res_mem.json()["tcl"]

    res_parse = client.post(
        "/api/hdl/parse",
        json={"files": [{"filename": "t.v", "content": "module t(input clk); endmodule"}]},
    )
    assert res_parse.status_code == 200
    assert "t" in res_parse.json()["units"]


def test_api_importer_dos_bounds_return_400():
    tcl_dos = """
    set ila_name "ila_dos"
    set_property -dict [list CONFIG.C_NUM_OF_PROBES {99999999}] [get_ips $ila_name]
    """
    res_tcl = client.post("/api/import/tcl", json={"content": tcl_dos})
    assert res_tcl.status_code == 400

    vhdl_dos = """
    u_ila : entity work.ila_0 port map (
        clk => clk,
        probe99999999 => sig_a
    );
    """
    res_vhdl = client.post("/api/import/hdl-instance", json={"content": vhdl_dos, "is_vhdl": True})
    assert res_vhdl.status_code == 400

    v_dos = "ila_0 u_ila_0 (.clk(clk), .probe99999999(sig_a));"
    res_v = client.post("/api/import/hdl-instance", json={"content": v_dos, "is_vhdl": False})
    assert res_v.status_code == 400


def test_i18n_en_and_th_keys_match():
    en = client.get("/api/i18n/en").json()
    th = client.get("/api/i18n/th").json()
    assert set(en.keys()) == set(th.keys())
    assert len(en) >= 70
