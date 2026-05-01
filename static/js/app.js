"use strict";

const $ = (id) => document.getElementById(id);

const els = {
  status: $("status-meta"),
  fileInput: $("file-input"),
  clearInput: $("clear-input"),
  inputText: $("input-text"),
  inputStats: $("input-stats"),
  chunkPreview: $("chunk-preview"),
  targetStyle: $("target-style"),
  reduceLength: $("reduce-length"),
  reducePct: $("reduce-pct"),
  reducePctLabel: $("reduce-pct-label"),
  reduceDetail: $("reduce-detail"),
  preserveQuotes: $("preserve-quotes"),
  modelSelect: $("model-select"),
  modelDetail: $("model-detail"),
  rewriteBtn: $("rewrite-btn"),
  pauseBtn: $("pause-btn"),
  resumeBtn: $("resume-btn"),
  progress: $("progress"),
  progressFill: $("progress-fill"),
  progressLabel: $("progress-label"),
  error: $("error"),
  outputText: $("output-text"),
  outputStats: $("output-stats"),
  copyOutput: $("copy-output"),
  downloadOutput: $("download-output"),
};

let allModels = [];
let currentRequest = null;
let previewTimer = null;
let isPaused = false;

// ---------- helpers ----------

function showError(msg) {
  if (!msg) {
    els.error.hidden = true;
    els.error.textContent = "";
    return;
  }
  els.error.hidden = false;
  els.error.textContent = msg;
}

function approxTokens(text) {
  return Math.max(1, Math.ceil(text.length / 4));
}

function fmtNumber(n) {
  return n.toLocaleString();
}

function updateInputStats() {
  const len = els.inputText.value.length;
  const tok = len ? approxTokens(els.inputText.value) : 0;
  els.inputStats.textContent = `${fmtNumber(len)} chars · ~${fmtNumber(tok)} tokens`;
  els.rewriteBtn.disabled = !len || !selectedModel();
  schedulePreview();
}

function updateOutputStats() {
  els.outputStats.textContent = `${fmtNumber(els.outputText.value.length)} chars`;
  const has = !!els.outputText.value.length;
  els.copyOutput.disabled = !has;
  els.downloadOutput.disabled = !has;
}

function selectedModel() {
  const id = els.modelSelect.value;
  return allModels.find((m) => m.id === id) || null;
}

function describeModel(m) {
  if (!m) return "";
  const ctx = `${fmtNumber(m.context)} token context`;
  const provider = m.is_local ? "Local · Ollama" : `Cloud · ${capitalize(m.provider)}`;
  const note = m.note ? ` — ${m.note}` : "";
  return `${provider} · ${ctx}${note}`;
}

function capitalize(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

// ---------- model loading ----------

async function loadModels() {
  els.status.textContent = "Loading models…";
  try {
    const resp = await fetch("/api/models");
    const data = await resp.json();
    allModels = data.models || [];
  } catch (e) {
    els.status.textContent = "Failed to load models.";
    showError("Could not reach the server: " + e.message);
    return;
  }

  els.modelSelect.innerHTML = "";

  const local = allModels.filter((m) => m.is_local);
  const cloud = allModels.filter((m) => !m.is_local);

  if (local.length) {
    const og = document.createElement("optgroup");
    og.label = "Local · Ollama";
    for (const m of local) {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = m.label;
      og.appendChild(opt);
    }
    els.modelSelect.appendChild(og);
  }

  if (cloud.length) {
    const byProv = {};
    for (const m of cloud) {
      (byProv[m.provider] ||= []).push(m);
    }
    for (const [prov, items] of Object.entries(byProv)) {
      const og = document.createElement("optgroup");
      og.label = `Cloud · ${capitalize(prov)}`;
      for (const m of items) {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.label + (m.available ? "" : "  (no API key)");
        opt.disabled = !m.available;
        og.appendChild(opt);
      }
      els.modelSelect.appendChild(og);
    }
  }

  if (!allModels.length) {
    const opt = document.createElement("option");
    opt.textContent = "No models available";
    opt.disabled = true;
    els.modelSelect.appendChild(opt);
  }

  // Pick a sensible default: first available cloud, else first local.
  const defaultModel =
    allModels.find((m) => m.available && !m.is_local) ||
    allModels.find((m) => m.is_local) ||
    allModels.find((m) => m.available);
  if (defaultModel) els.modelSelect.value = defaultModel.id;

  onModelChange();

  const localCount = local.length;
  const cloudReady = cloud.filter((m) => m.available).length;
  els.status.textContent = `${localCount} local model${localCount === 1 ? "" : "s"}, ${cloudReady}/${cloud.length} cloud providers configured`;
}

function onModelChange() {
  const m = selectedModel();
  els.modelDetail.textContent = describeModel(m);
  els.rewriteBtn.disabled = !els.inputText.value.length || !m;
  schedulePreview();
}

// ---------- chunk preview ----------

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(refreshPreview, 250);
}

async function refreshPreview() {
  const text = els.inputText.value;
  const m = selectedModel();
  if (!text || !m) {
    els.chunkPreview.textContent = "";
    return;
  }
  try {
    const resp = await fetch("/api/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        model_id: m.id,
        preserve_quotes: els.preserveQuotes.checked,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      els.chunkPreview.textContent = "";
      return;
    }
    let label = `${data.chunk_count} chunk${data.chunk_count === 1 ? "" : "s"}`;
    if (data.preserved_quotes) {
      label += ` · ${data.preserved_quotes} quote${data.preserved_quotes === 1 ? "" : "s"} preserved`;
    }
    els.chunkPreview.textContent = label;
  } catch {
    els.chunkPreview.textContent = "";
  }
}

// ---------- run rewrite ----------

function buildPayload() {
  return {
    text: els.inputText.value,
    target_style: els.targetStyle.value,
    reduce_length: els.reduceLength.checked,
    target_reduction_pct: parseInt(els.reducePct.value, 10),
    preserve_quotes: els.preserveQuotes.checked,
    model_id: els.modelSelect.value,
  };
}

async function runRewrite() {
  showError(null);
  const payload = buildPayload();
  if (!payload.text.trim()) {
    showError("Add some input text first.");
    return;
  }
  if (!payload.model_id) {
    showError("Pick a model first.");
    return;
  }

  setRunning(true);
  els.outputText.value = "";
  updateOutputStats();
  els.progressFill.style.width = "0%";
  els.progressLabel.textContent = "Connecting…";

  const controller = new AbortController();
  currentRequest = controller;

  try {
    const resp = await fetch("/api/rewrite/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });

    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      throw new Error(data.error || `Server error ${resp.status}`);
    }

    await consumeSSE(resp);
  } catch (e) {
    if (e.name !== "AbortError") {
      showError(e.message || String(e));
    } else {
      els.progressLabel.textContent = "Cancelled.";
    }
  } finally {
    setRunning(false);
    currentRequest = null;
  }
}

async function consumeSSE(resp) {
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let total = 0;
  const pieces = [];

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let idx;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      const evt = parseSSE(raw);
      if (!evt) continue;

      if (evt.event === "start") {
        total = evt.data.total;
        const ctx = evt.data.preserved_quotes
          ? ` · ${evt.data.preserved_quotes} quote${evt.data.preserved_quotes === 1 ? "" : "s"} preserved`
          : "";
        els.progressLabel.textContent = `Processing 0 / ${total}${ctx}`;
      } else if (evt.event === "chunk") {
        pieces[evt.data.index] = evt.data.rewritten;
        els.outputText.value = pieces.filter(Boolean).join("\n\n");
        updateOutputStats();
        const done = evt.data.index + 1;
        const pct = total ? Math.round((done / total) * 100) : 0;
        els.progressFill.style.width = pct + "%";
        els.progressLabel.textContent = `Processing ${done} / ${total}`;
      } else if (evt.event === "done") {
        els.outputText.value = evt.data.rewritten_text;
        updateOutputStats();
        els.progressFill.style.width = "100%";
        els.progressLabel.textContent = "Done.";
      } else if (evt.event === "error") {
        throw new Error(evt.data.message || "Server error");
      }
    }
  }
}

function parseSSE(raw) {
  const lines = raw.split("\n");
  let event = "message";
  const dataLines = [];
  for (const line of lines) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (!dataLines.length) return null;
  const dataStr = dataLines.join("\n");
  try {
    return { event, data: JSON.parse(dataStr) };
  } catch {
    return { event, data: dataStr };
  }
}

function setRunning(running) {
  els.rewriteBtn.disabled = running;
  els.pauseBtn.hidden = !running;
  els.resumeBtn.hidden = true;
  els.progress.hidden = !running && !els.progressLabel.textContent.startsWith("Done");
  els.modelSelect.disabled = running;
  isPaused = false;
  if (running) els.progress.hidden = false;
}

function setPaused() {
  isPaused = true;
  els.pauseBtn.hidden = true;
  els.resumeBtn.hidden = false;
}

function cancelRun() {
  if (currentRequest) currentRequest.abort();
}

// ---------- IO helpers ----------

async function readFileToInput(file) {
  const text = await file.text();
  els.inputText.value = text;
  updateInputStats();
}

function downloadOutput() {
  const blob = new Blob([els.outputText.value], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "rewritten.txt";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// ---------- wiring ----------

els.fileInput.addEventListener("change", (e) => {
  const file = e.target.files && e.target.files[0];
  if (file) readFileToInput(file);
  e.target.value = "";
});

els.clearInput.addEventListener("click", () => {
  els.inputText.value = "";
  updateInputStats();
});

els.inputText.addEventListener("input", updateInputStats);
els.modelSelect.addEventListener("change", onModelChange);

els.reduceLength.addEventListener("change", () => {
  els.reduceDetail.hidden = !els.reduceLength.checked;
});

els.reducePct.addEventListener("input", () => {
  els.reducePctLabel.textContent = els.reducePct.value + "%";
});

els.preserveQuotes.addEventListener("change", schedulePreview);

els.rewriteBtn.addEventListener("click", runRewrite);
els.pauseBtn.addEventListener("click", () => {
  if (currentRequest) {
    currentRequest.abort();
    setPaused();
    els.progressLabel.textContent = "Paused.";
  }
});
els.resumeBtn.addEventListener("click", runRewrite);

els.copyOutput.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(els.outputText.value);
    els.copyOutput.textContent = "Copied";
    setTimeout(() => (els.copyOutput.textContent = "Copy"), 1200);
  } catch {
    showError("Clipboard copy failed.");
  }
});

els.downloadOutput.addEventListener("click", downloadOutput);

els.outputText.addEventListener("input", updateOutputStats);

updateInputStats();
loadModels();
