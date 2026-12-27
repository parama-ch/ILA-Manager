/**
 * Application Entrypoint
 */

import { currentLang, setLanguage, t } from "./i18n.js";
import { state } from "./state.js";
import {
  parseHdlFiles,
  loadProject,
  saveProject,
  importHdlInstance,
  importTcl,
  listDirectory,
} from "./api.js";
import { initSignalsPanel, updateUnitSelector, renderSignals } from "./signals.js";
import { initProbesPanel, renderProbes, closeModals } from "./probes.js";
import { initOptionsPanel, syncOptionsFromState } from "./options.js";
import { initOutputPanel, refreshGeneratedCode, showToast } from "./output.js";
import { initDiffModal, runDiffCheck } from "./diff.js";

let projectModalMode = "save"; // "save" | "open"
let fsParentPath = null;

function formatApiError(err) {
  const raw = err && err.message ? err.message : String(err);
  try {
    const parsed = JSON.parse(raw);
    if (parsed && parsed.detail) return parsed.detail;
  } catch {
    // plain text error
  }
  return raw;
}

function setInlineError(elId, message) {
  const el = document.getElementById(elId);
  if (!el) return;
  if (message) {
    el.textContent = message;
    el.classList.remove("hidden");
  } else {
    el.textContent = "";
    el.classList.add("hidden");
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  // 1. Initialize language (default to browser language or 'en')
  const browserLang = navigator.language.startsWith("th") ? "th" : "en";
  await setLanguage(browserLang);

  // 2. Initialize panels
  initSignalsPanel();
  initProbesPanel();
  initOptionsPanel();
  initOutputPanel();
  initDiffModal();
  initImportModal();
  initProjectModal();
  initModalDismissHandlers();

  // 3. State change subscriber
  state.subscribe(() => {
    renderProbes();
    syncOptionsFromState();
    refreshGeneratedCode();
  });

  // Initial render
  updateUnitSelector();
  renderProbes();
  syncOptionsFromState();
  refreshGeneratedCode();

  // 4. Header buttons
  // Language toggle
  document.getElementById("btn-lang-toggle").addEventListener("click", async () => {
    const nextLang = currentLang === "en" ? "th" : "en";
    await setLanguage(nextLang);
    updateUnitSelector();
    renderProbes();
    renderSignals();
  });

  // Theme toggle
  document.getElementById("btn-theme-toggle").addEventListener("click", () => {
    const body = document.body;
    const isLight = body.getAttribute("data-theme") === "light";
    body.setAttribute("data-theme", isLight ? "dark" : "light");
  });

  // Save Project modal
  document.getElementById("btn-save-proj").addEventListener("click", () => {
    openProjectModal("save");
  });

  // Open Project modal
  document.getElementById("btn-open-proj").addEventListener("click", () => {
    openProjectModal("open");
  });

  // Import Existing ILA modal
  document.getElementById("btn-import-existing").addEventListener("click", () => {
    setInlineError("import-error", "");
    document.getElementById("import-code-input").value = "";
    document.getElementById("modal-import").classList.remove("hidden");
  });

  // 5. Drag & Drop File Loader
  setupFileDrop();
});

function initModalDismissHandlers() {
  document.querySelectorAll(".modal-overlay").forEach((overlay) => {
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) {
        closeModals();
      }
    });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModals();
    }
  });
}

async function importSnippetText(text) {
  const trimmed = (text || "").trim();
  if (!trimmed) {
    throw new Error(t("import_empty_error", "Please paste HDL or TCL content before importing."));
  }

  if (
    trimmed.includes("create_ip") ||
    trimmed.includes("set_property") ||
    trimmed.includes("CONFIG.")
  ) {
    const ila = await importTcl(trimmed);
    state.project.ilas[state.currentIlaIndex] = ila;
    state.notify();
    showToast(`Imported ILA '${ila.name}' from TCL!`);
    return;
  }

  const isVhdl =
    trimmed.includes("entity ") ||
    trimmed.includes("port map") ||
    trimmed.includes("=>") ||
    /\bdownto\b/i.test(trimmed);
  const ilas = await importHdlInstance(trimmed, isVhdl);
  if (ilas && ilas.length > 0) {
    state.project.ilas[state.currentIlaIndex] = ilas[0];
    state.notify();
    showToast(`Imported ILA instance '${ilas[0].name}'!`);
  } else {
    throw new Error(t("import_not_found", "No ILA instance found in the provided HDL snippet."));
  }
}

function initImportModal() {
  const btnConfirm = document.getElementById("btn-confirm-import");
  const fileInput = document.getElementById("import-file-input");
  const textArea = document.getElementById("import-code-input");

  if (fileInput) {
    fileInput.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      textArea.value = await file.text();
      setInlineError("import-error", "");
      fileInput.value = "";
    });
  }

  if (btnConfirm) {
    btnConfirm.addEventListener("click", async () => {
      setInlineError("import-error", "");
      try {
        await importSnippetText(textArea.value);
        closeModals();
      } catch (err) {
        setInlineError("import-error", formatApiError(err));
      }
    });
  }
}

function openProjectModal(mode) {
  projectModalMode = mode;
  const titleEl = document.getElementById("project-modal-title");
  const confirmBtn = document.getElementById("btn-confirm-project");
  const dlBtn = document.getElementById("btn-project-download");
  const uploadLbl = document.getElementById("lbl-project-upload");
  const fsContainer = document.getElementById("fs-browser-container");

  setInlineError("project-error", "");
  fsContainer.classList.add("hidden");

  if (mode === "save") {
    titleEl.textContent = t("save_project", "Save Project");
    confirmBtn.textContent = t("save_project", "Save Project");
    dlBtn.classList.remove("hidden");
    uploadLbl.classList.add("hidden");
  } else {
    titleEl.textContent = t("load_project", "Open Project");
    confirmBtn.textContent = t("load_project", "Open Project");
    dlBtn.classList.add("hidden");
    uploadLbl.classList.remove("hidden");
  }

  document.getElementById("modal-project").classList.remove("hidden");
}

function applyLoadedProjectObject(projObj) {
  state.project = projObj;
  state.currentIlaIndex = 0;
  if (state.project.ilas && state.project.ilas[0] && state.project.ilas[0].target_unit) {
    state.currentUnit = state.project.ilas[0].target_unit;
  }
  updateUnitSelector();
  state.notify();
}

function downloadProjectJson() {
  const ila = state.getCurrentIla();
  const baseName = ila && ila.name ? ila.name : "my_ila_project";
  const filename = baseName.endsWith(".ilaproj") ? baseName : `${baseName}.ilaproj`;
  const blob = new Blob([JSON.stringify(state.project, null, 2)], {
    type: "application/json;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  showToast(`Downloaded ${filename}`);
}

async function loadFsDirectory(path = ".") {
  const pathEl = document.getElementById("fs-current-path");
  const listEl = document.getElementById("fs-browser-list");
  const parentBtn = document.getElementById("btn-fs-parent");
  const inputEl = document.getElementById("project-path-input");

  try {
    const data = await listDirectory(path);
    setInlineError("project-error", "");
    pathEl.textContent = data.current_path;
    fsParentPath = data.parent_path;
    parentBtn.disabled = !fsParentPath;
    listEl.textContent = "";

    for (const item of data.items || []) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "fs-browser-item";
      btn.textContent = `${item.is_dir ? "📁 " : "📄 "}${item.name}`;
      btn.addEventListener("click", () => {
        if (item.is_dir) {
          loadFsDirectory(item.path);
        } else if (item.name.toLowerCase().endsWith(".ilaproj")) {
          inputEl.value = item.path;
        }
      });
      listEl.appendChild(btn);
    }

    if (!data.items || data.items.length === 0) {
      const empty = document.createElement("div");
      empty.className = "fs-browser-item";
      empty.style.color = "var(--text-muted)";
      empty.textContent = "(empty directory)";
      listEl.appendChild(empty);
    }
  } catch (err) {
    setInlineError("project-error", formatApiError(err));
  }
}

function initProjectModal() {
  const pathInput = document.getElementById("project-path-input");
  const btnConfirm = document.getElementById("btn-confirm-project");
  const btnBrowseToggle = document.getElementById("btn-fs-browse-toggle");
  const btnFsParent = document.getElementById("btn-fs-parent");
  const fsContainer = document.getElementById("fs-browser-container");
  const btnDownload = document.getElementById("btn-project-download");
  const fileInput = document.getElementById("project-file-input");

  btnBrowseToggle.addEventListener("click", async () => {
    const willShow = fsContainer.classList.contains("hidden");
    fsContainer.classList.toggle("hidden", !willShow);
    if (willShow) {
      await loadFsDirectory(".");
    }
  });

  btnFsParent.addEventListener("click", async () => {
    if (fsParentPath) {
      await loadFsDirectory(fsParentPath);
    }
  });

  btnDownload.addEventListener("click", () => {
    downloadProjectJson();
  });

  fileInput.addEventListener("change", async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    setInlineError("project-error", "");
    try {
      const projObj = JSON.parse(await file.text());
      applyLoadedProjectObject(projObj);
      closeModals();
      showToast(`Loaded ${file.name}`);
      await runDiffCheck();
    } catch (err) {
      setInlineError("project-error", formatApiError(err));
    } finally {
      fileInput.value = "";
    }
  });

  btnConfirm.addEventListener("click", async () => {
    const filePath = (pathInput.value || "").trim();
    if (!filePath) return;
    setInlineError("project-error", "");
    try {
      if (projectModalMode === "save") {
        await saveProject(filePath, state.project, state.signalsByUnit);
        closeModals();
        showToast(`Saved project: ${filePath}`);
      } else {
        const res = await loadProject(filePath);
        applyLoadedProjectObject(res.project);
        const missingSet = new Set(res.missing_files || []);
        const existingSources = (state.project.source_files || []).filter(
          (sf) => !missingSet.has(sf)
        );
        if (existingSources.length > 0) {
          const parsedRes = await parseHdlFiles({ paths: existingSources });
          state.signalsByUnit = parsedRes.units || {};
          updateUnitSelector();
        }
        state.notify();
        closeModals();
        showToast("Project loaded successfully!");
        await runDiffCheck();
      }
    } catch (err) {
      setInlineError("project-error", formatApiError(err));
    }
  });
}

function setupFileDrop() {
  const dropZone = document.getElementById("hdl-drop-zone");
  const fileInput = document.getElementById("hdl-file-input");
  const btnBrowse = document.getElementById("btn-browse-files");

  if (btnBrowse) {
    btnBrowse.addEventListener("click", () => {
      fileInput.click();
    });
  }

  dropZone.addEventListener("click", () => {
    fileInput.click();
  });

  fileInput.addEventListener("change", (e) => {
    const files = Array.from(e.target.files);
    handleLoadedFiles(files);
    fileInput.value = "";
  });

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });

  dropZone.addEventListener("dragleave", () => {
    dropZone.classList.remove("dragover");
  });

  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleLoadedFiles(e.dataTransfer.files);
    }
  });
}

async function handleLoadedFiles(fileList) {
  const fileInput = document.getElementById("hdl-file-input");
  try {
    if (!state.uploadedFiles) {
      state.uploadedFiles = [];
    }

    let hdlAdded = 0;
    for (const file of fileList) {
      const lower = file.name.toLowerCase();
      const content = await file.text();

      if (lower.endsWith(".ilaproj")) {
        const projObj = JSON.parse(content);
        applyLoadedProjectObject(projObj);
        showToast(`Loaded project '${file.name}'!`);
        continue;
      }

      if (lower.endsWith(".tcl")) {
        const ila = await importTcl(content);
        state.project.ilas[state.currentIlaIndex] = ila;
        state.notify();
        showToast(`Imported ILA '${ila.name}' from ${file.name}!`);
        continue;
      }

      hdlAdded += 1;
      const existingIdx = state.uploadedFiles.findIndex((f) => f.filename === file.name);
      if (existingIdx >= 0) {
        state.uploadedFiles[existingIdx] = { filename: file.name, content: content };
      } else {
        state.uploadedFiles.push({ filename: file.name, content: content });
      }
    }

    if (hdlAdded > 0) {
      const res = await parseHdlFiles({ files: state.uploadedFiles });
      state.signalsByUnit = Object.assign({}, state.signalsByUnit, res.units || {});
      updateUnitSelector();
      state.notify();
      showToast(`Parsed ${state.uploadedFiles.length} HDL file(s)!`);
    }

    await runDiffCheck();
  } catch (e) {
    showToast(`Error: ${formatApiError(e)}`, 4000);
  } finally {
    if (fileInput) {
      fileInput.value = "";
    }
  }
}
