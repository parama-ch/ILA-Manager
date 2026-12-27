"""FastAPI web server and REST API for ILA Manager."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ila_manager.diff import compute_diff
from ila_manager.generators import generate_tcl, generate_verilog, generate_vhdl
from ila_manager.importers import import_from_hdl, import_from_tcl
from ila_manager.models import Ila, Project, Signal
from ila_manager.parser import parse_verilog, parse_vhdl_multi
from ila_manager.project_io import load_project, save_project

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_ALLOWED_HDL_EXTENSIONS = frozenset({".vhd", ".vhdl", ".v", ".sv"})


def _is_stateless() -> bool:
    return os.environ.get("ILA_MANAGER_STATELESS", "").strip().lower() in ("1", "true", "yes")


def _require_disk_access() -> None:
    if _is_stateless():
        raise HTTPException(status_code=403, detail="Filesystem access disabled in stateless mode")


def _validate_project_path(p: Path) -> None:
    if p.suffix.lower() != ".ilaproj":
        raise HTTPException(status_code=400, detail="Project file must have a .ilaproj extension")


def _extract_hostname(host_header: str) -> str:
    raw = host_header.strip()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end].lower() if end != -1 else raw.lower()
    if raw.count(":") == 1:
        return raw.rsplit(":", 1)[0].lower()
    return raw.lower()


def _parse_csv_env(name: str) -> set[str]:
    val = os.environ.get(name, "")
    return {item.strip() for item in val.split(",") if item.strip()}


def _resolve_under_root(path_str: str) -> Path:
    """Resolve path_str under ILA_MANAGER_ROOT when set; no-op when unset."""
    root_env = os.environ.get("ILA_MANAGER_ROOT")
    p = Path(path_str)
    if not root_env:
        return p
    root = Path(root_env).resolve()
    try:
        resolved = (p if p.is_absolute() else root / p).resolve()
        resolved.relative_to(root)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=403, detail="Path outside allowed root")
    return resolved


app = FastAPI(
    title="ILA Manager API",
    description="Backend API for Vivado ILA IP configuration and HDL port mapping",
    version="0.1.0",
)


@app.middleware("http")
async def _enforce_local_origin(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        allowed_hosts = set(_LOOPBACK_HOSTS)
        if "PYTEST_CURRENT_TEST" in os.environ:
            allowed_hosts.add("testserver")
        for h in _parse_csv_env("ILA_MANAGER_ALLOWED_HOSTS"):
            allowed_hosts.add(_extract_hostname(h))

        host_header = request.headers.get("host", "")
        if host_header:
            req_host = _extract_hostname(host_header)
            if req_host not in allowed_hosts:
                return JSONResponse(status_code=403, content={"detail": "Forbidden host header"})

        origin_header = request.headers.get("origin")
        if origin_header:
            allowed_origins = _parse_csv_env("ILA_MANAGER_ALLOWED_ORIGINS")
            if origin_header not in allowed_origins:
                parsed = urlparse(origin_header)
                origin_host = (parsed.hostname or "").lower()
                if parsed.scheme not in ("http", "https") or origin_host not in _LOOPBACK_HOSTS:
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "Cross-origin request blocked"},
                    )

    return await call_next(request)


# Static files path
WEB_DIR = Path(__file__).resolve().parent / "web"


# Request / Response Schemas
class FileContent(BaseModel):
    filename: str
    content: str


class ParseRequest(BaseModel):
    paths: Optional[List[str]] = None
    files: Optional[List[FileContent]] = None


class GenerateRequest(BaseModel):
    ila: Dict[str, Any]
    signals: Optional[List[Dict[str, Any]]] = None


class DiffRequest(BaseModel):
    ila: Dict[str, Any]
    signals: List[Dict[str, Any]]


class SaveProjectRequest(BaseModel):
    file_path: str
    project: Dict[str, Any]
    signals_by_unit: Optional[Dict[str, List[Dict[str, Any]]]] = None


class LoadProjectRequest(BaseModel):
    file_path: str


class ImportHdlRequest(BaseModel):
    content: str
    is_vhdl: bool = True


class ImportTclRequest(BaseModel):
    content: str


@app.post("/api/hdl/parse")
async def api_parse_hdl(req: ParseRequest) -> Dict[str, Any]:
    """Parse one or more HDL files provided by disk path or raw content using two-pass parsing."""
    units: Dict[str, List[Dict[str, Any]]] = {}
    parsed_files: List[str] = []
    vhdl_sources: List[Tuple[str, str]] = []
    verilog_sources: List[Tuple[str, str]] = []

    # 1. Parse from on-disk paths
    if req.paths:
        _require_disk_access()
        for path_str in req.paths:
            p = _resolve_under_root(path_str)
            ext = p.suffix.lower()
            if ext not in _ALLOWED_HDL_EXTENSIONS or not p.is_file():
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
                if ext in (".vhd", ".vhdl"):
                    vhdl_sources.append((str(p), text))
                else:
                    verilog_sources.append((str(p), text))
                parsed_files.append(str(p))
            except Exception:
                pass

    # 2. Parse from uploaded contents
    if req.files:
        for f in req.files:
            ext = Path(f.filename).suffix.lower()
            if ext in (".vhd", ".vhdl"):
                vhdl_sources.append((f.filename, f.content))
            else:
                verilog_sources.append((f.filename, f.content))
            parsed_files.append(f.filename)

    package_names: List[str] = []

    # Two-pass parsing for all gathered VHDL files
    if vhdl_sources:
        vhdl_units, pkgs = parse_vhdl_multi(vhdl_sources)
        package_names.extend(pkgs)
        for unit_name, sig_list in vhdl_units.items():
            units[unit_name] = [s.to_dict() for s in sig_list]

    # Parsing for Verilog files
    if verilog_sources:
        for fname, content in verilog_sources:
            parsed = parse_verilog(content, filename=fname)
            for unit_name, sig_list in parsed.items():
                units[unit_name] = [s.to_dict() for s in sig_list]

    return {"units": units, "files": parsed_files, "packages": package_names}


@app.post("/api/import/hdl-instance")
async def api_import_hdl_instance(req: ImportHdlRequest) -> List[Dict[str, Any]]:
    """Scan HDL content for existing ILA instances and return reconstructed Ila objects."""
    try:
        ilas = import_from_hdl(req.content, is_vhdl=req.is_vhdl)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid HDL instance: {exc}")
    return [ila.to_dict() for ila in ilas]


@app.post("/api/import/tcl")
async def api_import_tcl(req: ImportTclRequest) -> Optional[Dict[str, Any]]:
    """Parse a Vivado TCL script and extract the ILA configuration."""
    try:
        ila = import_from_tcl(req.content)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid TCL configuration: {exc}")
    if not ila:
        raise HTTPException(status_code=400, detail="No ILA configuration found in TCL script.")
    return ila.to_dict()


@app.post("/api/generate")
async def api_generate(req: GenerateRequest) -> Dict[str, str]:
    """Generate Vivado TCL, VHDL port map, and Verilog port map."""
    try:
        ila = Ila.from_dict(req.ila)
        signals = [Signal.from_dict(s) for s in (req.signals or [])]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid generation payload")

    tcl_code = generate_tcl(ila, signals=signals)
    vhdl_code = generate_vhdl(ila, signals=signals)
    verilog_code = generate_verilog(ila, signals=signals)

    return {
        "tcl": tcl_code,
        "vhdl": vhdl_code,
        "verilog": verilog_code,
    }


@app.post("/api/diff")
async def api_diff(req: DiffRequest) -> List[Dict[str, Any]]:
    """Check for discrepancies between ILA probes and current HDL signals."""
    try:
        ila = Ila.from_dict(req.ila)
        signals = [Signal.from_dict(s) for s in req.signals]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid diff payload")
    diff_items = compute_diff(ila, signals)
    return [d.to_dict() for d in diff_items]


@app.post("/api/project/save")
async def api_save_project(req: SaveProjectRequest) -> Dict[str, str]:
    """Save a project to a .ilaproj JSON file."""
    _require_disk_access()
    target = _resolve_under_root(req.file_path)
    _validate_project_path(target)
    try:
        project = Project.from_dict(req.project)
        sig_map = None
        if req.signals_by_unit:
            sig_map = {
                u: [Signal.from_dict(s) for s in slist]
                for u, slist in req.signals_by_unit.items()
            }
        save_project(project, str(target), signals_by_unit=sig_map)
        return {"status": "ok", "message": f"Saved project to {target.name}"}
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project directory not found")
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid project data")
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to save project")


@app.post("/api/project/load")
async def api_load_project(req: LoadProjectRequest) -> Dict[str, Any]:
    """Load a .ilaproj file and check for missing files."""
    _require_disk_access()
    target = _resolve_under_root(req.file_path)
    _validate_project_path(target)
    try:
        project, missing_files = load_project(str(target))
        return {
            "project": project.to_dict(),
            "missing_files": missing_files,
        }
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Project file not found")
    except PermissionError:
        raise HTTPException(status_code=403, detail="Permission denied")
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid project data")
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to load project")


@app.get("/api/fs/list")
async def api_fs_list(path: str = Query(".")) -> Dict[str, Any]:
    """List directory contents for the in-app file browser."""
    _require_disk_access()
    root_env = os.environ.get("ILA_MANAGER_ROOT")
    root = Path(root_env).resolve() if root_env else None
    target = _resolve_under_root(path).resolve()
    if not target.exists() or not target.is_dir():
        target = _resolve_under_root(".").resolve()

    items = []
    try:
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            # Skip hidden files
            if entry.name.startswith("."):
                continue
            is_dir = entry.is_dir()
            ext = entry.suffix.lower()
            is_hdl = ext in (".vhd", ".vhdl", ".v", ".sv", ".tcl", ".ilaproj")
            items.append({
                "name": entry.name,
                "path": str(entry),
                "is_dir": is_dir,
                "is_hdl": is_hdl,
                "size": entry.stat().st_size if not is_dir else 0,
            })
    except PermissionError:
        pass

    parent_path: Optional[str] = None
    if target.parent != target:
        if root is None:
            parent_path = str(target.parent)
        elif target != root and target.parent.is_relative_to(root):
            parent_path = str(target.parent)

    return {
        "current_path": str(target),
        "parent_path": parent_path,
        "items": items,
    }


@app.get("/api/i18n/{lang}")
async def api_i18n(lang: str) -> Dict[str, Any]:
    """Return translation dictionary for 'en' or 'th'."""
    if not re.fullmatch(r"[a-z]{2}", lang):
        raise HTTPException(status_code=404, detail="Unsupported language")
    i18n_file = WEB_DIR / "i18n" / f"{lang}.json"
    if not i18n_file.exists():
        i18n_file = WEB_DIR / "i18n" / "en.json"
    with open(i18n_file, "r", encoding="utf-8") as f:
        return json.load(f)


# Serve Web UI static files
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="static")
