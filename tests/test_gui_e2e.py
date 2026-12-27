"""End-to-end browser GUI tests using Playwright against a live local server."""

from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from ila_manager.server import app

REPO_ROOT = Path(__file__).resolve().parent.parent


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_port(host: str, port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"Server did not start on {host}:{port} within {timeout}s")


def _launch_browser(playwright):
    try:
        return playwright.chromium.launch(headless=True)
    except Exception:
        chrome = Path("/usr/bin/google-chrome")
        if chrome.exists():
            return playwright.chromium.launch(
                headless=True,
                executable_path=str(chrome),
                args=["--no-sandbox"],
            )
        raise


@pytest.mark.e2e
def test_gui_full_workflow(monkeypatch, tmp_path: Path):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        if os.environ.get("ILA_REQUIRE_E2E") == "1":
            pytest.fail("Playwright is required (ILA_REQUIRE_E2E=1) but not installed")
        pytest.skip("Playwright not installed")

    monkeypatch.setenv("ILA_MANAGER_ROOT", str(tmp_path))
    monkeypatch.delenv("ILA_MANAGER_STATELESS", raising=False)

    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        _wait_for_port("127.0.0.1", port)
        base_url = f"http://127.0.0.1:{port}"

        console_errors: list[str] = []
        page_errors: list[str] = []
        failed_responses: list[str] = []

        with sync_playwright() as p:
            browser = _launch_browser(p)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda res: failed_responses.append(f"{res.status} {res.url}") if res.status >= 400 else None,
            )

            page.goto(base_url, wait_until="networkidle")

            # 1. Default state & layout overflow check
            assert page.locator("#opt-pipe-stages").input_value() == "4"
            overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            assert overflow is False, "Horizontal overflow detected at 1440x900"

            # 2. Language toggle EN <-> TH & Theme toggle Dark <-> Light
            subtitle_before = page.locator("[data-i18n='app_subtitle']").text_content()
            page.click("#btn-lang-toggle")
            page.wait_for_function(
                "prev => document.querySelector(\"[data-i18n='app_subtitle']\").textContent !== prev",
                arg=subtitle_before,
            )
            page.click("#btn-lang-toggle")
            page.wait_for_function(
                "prev => document.querySelector(\"[data-i18n='app_subtitle']\").textContent === prev",
                arg=subtitle_before,
            )

            page.click("#btn-theme-toggle")
            assert page.locator("body").get_attribute("data-theme") == "light"
            page.click("#btn-theme-toggle")
            assert page.locator("body").get_attribute("data-theme") == "dark"

            # 3. Upload VHDL package + entity/arch and verify badges/search/filter
            page.set_input_files(
                "#hdl-file-input",
                [
                    str(REPO_ROOT / "examples" / "axis_pkg.vhd"),
                    str(REPO_ROOT / "examples" / "sample_uart_rx.vhd"),
                ],
            )
            page.wait_for_function(
                "() => document.getElementById('select-target-unit').value === 'sample_uart_rx.rtl'"
            )
            assert page.locator(".signal-item .badge-in").count() > 0
            assert page.locator(".signal-item .badge-out").count() > 0
            assert page.locator(".signal-item .badge-sig").count() > 0

            page.fill("#signal-search", "rx_byte")
            assert page.locator(".signal-item").count() >= 1
            page.fill("#signal-search", "")
            page.click(".filter-btn[data-filter='ports']")
            assert page.locator(".signal-item .badge-sig").count() == 0
            page.click(".filter-btn[data-filter='signals']")
            assert page.locator(".signal-item .badge-in").count() == 0
            page.click(".filter-btn[data-filter='all']")

            # 4. Upload Verilog file and verify normalized badge classes
            page.set_input_files("#hdl-file-input", str(REPO_ROOT / "examples" / "sample_fifo.v"))
            page.select_option("#select-target-unit", "sample_fifo")
            page.wait_for_function(
                "() => document.querySelectorAll('.signal-item .badge-in').length > 0"
            )
            assert page.locator(".signal-item .badge-out").count() > 0
            assert page.locator(".signal-item .badge-input").count() == 0
            assert page.locator(".signal-item .badge-output").count() == 0

            # 5. Switch back to VHDL, add probes, reorder, swap, slice + pre-fill, options
            page.select_option("#select-target-unit", "sample_uart_rx.rtl")
            for sig_name in ("rx_valid", "rx_byte", "state"):
                row = page.locator(".signal-item", has=page.locator(".signal-name", has_text=sig_name)).first
                row.locator("button[title='Append to ILA']").click()

            assert page.locator(".probe-row").count() == 3
            assert "rx_valid" in page.locator(".probe-row").nth(0).text_content()

            # Reorder probe1 (rx_byte) up to probe0
            page.locator(".probe-row").nth(1).locator("button[title='Move Up']").click()
            assert "rx_byte" in page.locator(".probe-row").nth(0).text_content()

            # Swap probe0 and probe2 via modal
            page.click("#btn-swap-probes")
            page.locator("#modal-swap").wait_for(state="visible")
            page.select_option("#swap-select-a", "0")
            page.select_option("#swap-select-b", "2")
            page.click("#btn-confirm-swap")
            assert "state" in page.locator(".probe-row").nth(0).text_content()
            assert "rx_byte" in page.locator(".probe-row").nth(2).text_content()

            # Configure bit-slice on rx_byte (probe2) and verify pre-fill on re-open
            page.locator(".probe-row").nth(2).locator(".probe-mapping-expr").click()
            page.locator("#modal-slice").wait_for(state="visible")
            page.fill("#slice-input-range", "7 downto 4")
            page.fill("#slice-input-width", "")
            page.click("#btn-confirm-slice")
            assert "rx_byte(7 downto 4)" in page.locator(".probe-row").nth(2).text_content()
            assert page.locator(".probe-row").nth(2).locator("input[type='number']").first.input_value() == "4"

            page.locator(".probe-row").nth(2).locator(".probe-mapping-expr").click()
            page.locator("#modal-slice").wait_for(state="visible")
            assert page.locator("#slice-input-range").input_value() == "7 downto 4"
            assert page.locator("#slice-input-width").input_value() == "4"
            page.keyboard.press("Escape")
            page.locator("#modal-slice").wait_for(state="hidden")

            # Options wiring: depth 131072, same_mu_cnt=2, strg_qual=true, run_ooc=false
            page.select_option("#opt-data-depth", "131072")
            page.fill("#opt-same-mu-cnt", "2")
            page.locator("#opt-same-mu-cnt").dispatch_event("change")
            page.check("#opt-strg-qual")
            page.uncheck("#opt-run-ooc")

            page.wait_for_function(
                "() => { const t = document.getElementById('code-output').textContent; "
                "return t.includes('131072') && t.includes('ALL_PROBE_SAME_MU_CNT {2}') "
                "&& t.includes('C_EN_STRG_QUAL       {1}') && !t.includes('launch_runs'); }"
            )
            tcl_text = page.locator("#code-output").text_content()
            assert "CONFIG.C_DATA_DEPTH         {131072}" in tcl_text
            assert "CONFIG.ALL_PROBE_SAME_MU_CNT {2}" in tcl_text
            assert "CONFIG.C_EN_STRG_QUAL       {1}" in tcl_text
            assert "launch_runs" not in tcl_text

            # Individual MU disables same_mu_cnt input
            page.check("#opt-mu-indiv")
            page.wait_for_function(
                "() => document.getElementById('code-output').textContent.includes('{false}')"
            )
            assert page.locator("#opt-same-mu-cnt").is_disabled()

            # Check VHDL and Verilog output tabs
            page.click(".tab-btn[data-tab='vhdl']")
            page.wait_for_function(
                "() => document.getElementById('code-output').textContent.includes('entity work.')"
            )
            page.click(".tab-btn[data-tab='verilog']")
            page.wait_for_function(
                "() => document.getElementById('code-output').textContent.includes('u_ila_')"
            )
            page.click(".tab-btn[data-tab='tcl']")

            # 6. Import Existing modal with multiline TCL and multiline VHDL
            demo_tcl = (REPO_ROOT / "examples" / "demo_ila_0.tcl").read_text(encoding="utf-8")
            page.click("#btn-import-existing")
            page.locator("#modal-import").wait_for(state="visible")
            page.fill("#import-code-input", demo_tcl)
            page.click("#btn-confirm-import")
            page.locator("#modal-import").wait_for(state="hidden")
            page.wait_for_function(
                "() => document.getElementById('opt-ila-name').value === 'ila_uart_rx'"
            )
            assert page.locator(".probe-row").count() == 5

            vhdl_inst = """
            u_ila_vhdl_imp : entity work.ila_vhdl_imp
                port map (
                    clk => clk,
                    probe0(0) => rx_valid,
                    probe1 => rx_byte(7 downto 0)
                );
            """
            page.click("#btn-import-existing")
            page.locator("#modal-import").wait_for(state="visible")
            page.fill("#import-code-input", vhdl_inst)
            page.click("#btn-confirm-import")
            page.locator("#modal-import").wait_for(state="hidden")
            page.wait_for_function(
                "() => document.getElementById('opt-ila-name').value === 'ila_vhdl_imp'"
            )
            assert page.locator(".probe-row").count() == 2

            # 7. Upload .tcl and .ilaproj directly through Drop Zone input
            page.set_input_files("#hdl-file-input", str(REPO_ROOT / "examples" / "demo_ila_0.tcl"))
            page.wait_for_function(
                "() => document.getElementById('opt-ila-name').value === 'ila_uart_rx'"
            )
            page.set_input_files("#hdl-file-input", str(REPO_ROOT / "examples" / "demo_project.ilaproj"))
            page.wait_for_function(
                "() => document.querySelectorAll('.probe-row').length === 5"
            )

            # 8. Save & Open project modal with server folder browser + Diff Review modal
            page.click("#btn-save-proj")
            page.locator("#modal-project").wait_for(state="visible")
            page.fill("#project-path-input", "saved_e2e.ilaproj")
            page.click("#btn-confirm-project")
            page.locator("#modal-project").wait_for(state="hidden")
            assert (tmp_path / "saved_e2e.ilaproj").is_file()

            page.click("#btn-open-proj")
            page.locator("#modal-project").wait_for(state="visible")
            page.click("#btn-fs-browse-toggle")
            page.locator(".fs-browser-item", has_text="saved_e2e.ilaproj").wait_for(state="visible")
            page.locator(".fs-browser-item", has_text="saved_e2e.ilaproj").click()
            page.click("#btn-confirm-project")
            page.locator("#modal-project").wait_for(state="hidden")
            assert page.locator(".probe-row").count() == 5

            # Re-upload modified sample_uart_rx.vhd (rx_byte widened 8 -> 16 bits) to trigger Diff Review
            orig_uart = (REPO_ROOT / "examples" / "sample_uart_rx.vhd").read_text(encoding="utf-8")
            mod_uart = orig_uart.replace(
                "rx_byte     : out std_logic_vector(7 downto 0);",
                "rx_byte     : out std_logic_vector(15 downto 0);",
            )
            mod_file = tmp_path / "sample_uart_rx.vhd"
            mod_file.write_text(mod_uart, encoding="utf-8")
            page.set_input_files("#hdl-file-input", str(mod_file))
            page.locator("#modal-diff").wait_for(state="visible")
            assert "rx_byte" in page.locator("#diff-items-container").text_content()
            page.click("#btn-apply-diff")
            page.locator("#modal-diff").wait_for(state="hidden")
            assert page.locator(".probe-row").nth(2).locator("input[type='number']").first.input_value() == "16"

            browser.close()

        assert console_errors == [], f"Browser console errors: {console_errors}"
        assert page_errors == [], f"Uncaught page errors: {page_errors}"
        assert failed_responses == [], f"Failed HTTP responses: {failed_responses}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
