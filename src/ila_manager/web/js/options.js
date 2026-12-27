/**
 * ILA IP Options controller
 */

import { state } from "./state.js";

export function initOptionsPanel() {
  const ilaName = document.getElementById("opt-ila-name");
  const clkSig = document.getElementById("opt-clock-signal");
  const pipeStages = document.getElementById("opt-pipe-stages");
  const dataDepth = document.getElementById("opt-data-depth");
  const sameMuCnt = document.getElementById("opt-same-mu-cnt");
  const muSame = document.getElementById("opt-mu-same");
  const muIndiv = document.getElementById("opt-mu-indiv");
  const strgQual = document.getElementById("opt-strg-qual");
  const runOoc = document.getElementById("opt-run-ooc");

  ilaName.addEventListener("input", (e) => {
    const ila = state.getCurrentIla();
    if (ila) ila.name = e.target.value;
    state.notify();
  });

  clkSig.addEventListener("input", (e) => {
    const ila = state.getCurrentIla();
    if (ila) ila.clock = e.target.value;
    state.notify();
  });

  pipeStages.addEventListener("change", (e) => {
    const ila = state.getCurrentIla();
    if (ila) ila.pipe_stages = parseInt(e.target.value, 10);
    state.notify();
  });

  dataDepth.addEventListener("change", (e) => {
    const ila = state.getCurrentIla();
    if (ila) ila.data_depth = parseInt(e.target.value, 10);
    state.notify();
  });

  if (sameMuCnt) {
    sameMuCnt.addEventListener("change", (e) => {
      const val = parseInt(e.target.value, 10);
      const ila = state.getCurrentIla();
      if (ila && !isNaN(val) && val >= 1 && val <= 16) {
        ila.same_mu_cnt = val;
        state.notify();
      }
    });
  }

  muSame.addEventListener("change", () => {
    const ila = state.getCurrentIla();
    if (ila) ila.same_mu = true;
    state.notify();
  });

  muIndiv.addEventListener("change", () => {
    const ila = state.getCurrentIla();
    if (ila) ila.same_mu = false;
    state.notify();
  });

  if (strgQual) {
    strgQual.addEventListener("change", (e) => {
      const ila = state.getCurrentIla();
      if (ila) ila.strg_qual = !!e.target.checked;
      state.notify();
    });
  }

  if (runOoc) {
    runOoc.addEventListener("change", (e) => {
      const ila = state.getCurrentIla();
      if (ila) ila.run_ooc_synth = !!e.target.checked;
      state.notify();
    });
  }
}

export function syncOptionsFromState() {
  const ila = state.getCurrentIla();
  if (!ila) return;

  document.getElementById("opt-ila-name").value = ila.name || "ila_0";
  document.getElementById("opt-clock-signal").value = ila.clock || "clk";
  document.getElementById("opt-pipe-stages").value = (ila.pipe_stages !== undefined ? ila.pipe_stages : 4).toString();
  document.getElementById("opt-data-depth").value = (ila.data_depth || 1024).toString();

  const sameMuCnt = document.getElementById("opt-same-mu-cnt");
  if (sameMuCnt) {
    sameMuCnt.value = (ila.same_mu_cnt || 1).toString();
    sameMuCnt.disabled = !ila.same_mu;
  }

  if (ila.same_mu) {
    document.getElementById("opt-mu-same").checked = true;
  } else {
    document.getElementById("opt-mu-indiv").checked = true;
  }

  const strgQual = document.getElementById("opt-strg-qual");
  if (strgQual) {
    strgQual.checked = !!ila.strg_qual;
  }

  const runOoc = document.getElementById("opt-run-ooc");
  if (runOoc) {
    runOoc.checked = ila.run_ooc_synth !== undefined ? !!ila.run_ooc_synth : true;
  }
}
