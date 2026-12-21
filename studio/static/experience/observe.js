(function () {
  const checkBtn = document.getElementById("observeBtn");
  const startBtn = document.getElementById("observeStartBtn");
  const stopBtn = document.getElementById("observeStopBtn");
  const snapBtn = document.getElementById("observeSnapBtn");
  const inspectBtn = document.getElementById("observeInspectBtn");
  const modeSelect = document.getElementById("observeModeSelect");
  const statusEl = document.getElementById("observeStatus");
  const healthEl = document.getElementById("observeHealth");
  const alertsEl = document.getElementById("observeAlerts");
  const reviewEl = document.getElementById("observeReview");
  const historyEl = document.getElementById("observeHistory");
  const timelineEl = document.getElementById("observeTimeline");
  const previewEl = document.getElementById("observePreview");
  if (!checkBtn || !statusEl || typeof apiFetch !== "function") return;

  function renderStatus(data) {
    const state = data.state || "UNKNOWN";
    const prog = typeof data.progress === "number" ? ` (${data.progress.toFixed(1)}%)` : "";
    const link = data.status || "unavailable";
    const task = data.task_name ? ` • Task: ${data.task_name}` : "";
    const rem = data.remaining ? ` • Rem: ${data.remaining}h` : "";
    const lay = data.layers ? ` • Layers: ${data.layers}` : "";
    statusEl.textContent = `${link}. State: ${state}${prog}${task}${rem}${lay}. Read-only; not confirmed physical success.`;

    const obs = data.observer || {};
    if (healthEl) {
      const worker = obs.worker_running ? (obs.worker_healthy ? "running (healthy)" : "running (stale heartbeat)") : "stopped";
      const mode = obs.telemetry_mode || "none";
      const res = obs.resource_mode || "AUTOMATIC";
      const mb = typeof obs.storage_usage_bytes === "number" ? ` • ${(obs.storage_usage_bytes / (1024 * 1024)).toFixed(1)} MB stored` : "";
      const pending = obs.pending_inspections ? ` • ${obs.pending_inspections} queued` : "";
      healthEl.textContent = `Observer: ${worker} • Telemetry: ${mode} • Resource: ${res}${pending}${mb}`;
    }
    if (modeSelect && obs.resource_mode) {
      modeSelect.value = obs.resource_mode;
    }
    if (reviewEl) {
      const current = data.current_layer == null ? "unknown" : data.current_layer;
      const total = data.total_layers == null ? "unknown" : data.total_layers;
      const mode = (data.observer && (data.observer.effective_resource_policy || {}).effective_mode) || (data.observer && data.observer.resource_mode) || "unknown";
      reviewEl.textContent = `Layers ${current} / ${total}. Resource ${mode}. Printer outcome and visual findings stay separate from a physical result, which stays unknown until you record one.`;
    }
    if (alertsEl) {
      const alerts = Array.isArray(data.alerts) ? data.alerts.filter((a) => !a.acknowledged) : [];
      if (!alerts.length) {
        alertsEl.textContent = "Alerts: none open.";
      } else {
        alertsEl.innerHTML = "";
        alerts.slice(0, 3).forEach((a) => {
          const row = document.createElement("div");
          row.textContent = `[Advisory ${a.severity || "INFO"}] ${a.summary || a.fusion_state} `;
          const btn = document.createElement("button");
          btn.className = "btn";
          btn.type = "button";
          btn.style.marginLeft = "6px";
          btn.textContent = "Ack";
          btn.addEventListener("click", async () => {
            await apiFetch("/api/observe/alert/ack", { method: "POST", body: JSON.stringify({ alert_id: a.alert_id }) });
            refresh();
          });
          row.appendChild(btn);
          alertsEl.appendChild(row);
        });
      }
    }
  }

  async function refresh() {
    statusEl.textContent = "Checking the printer...";
    try {
      const data = await apiFetch("/api/observe/status");
      renderStatus(data);
    } catch (err) {
      statusEl.textContent = err.message;
    }
  }

  checkBtn.addEventListener("click", refresh);
  if (startBtn) {
    startBtn.addEventListener("click", async () => {
      statusEl.textContent = "Starting local observer...";
      try {
        await apiFetch("/api/observe/start", { method: "POST", body: "{}" });
        await refresh();
      } catch (err) {
        statusEl.textContent = err.message;
      }
    });
  }
  if (stopBtn) {
    stopBtn.addEventListener("click", async () => {
      statusEl.textContent = "Stopping local observer...";
      try {
        await apiFetch("/api/observe/stop", { method: "POST", body: "{}" });
        await refresh();
      } catch (err) {
        statusEl.textContent = err.message;
      }
    });
  }
  if (snapBtn) {
    snapBtn.addEventListener("click", async () => {
      statusEl.textContent = "Capturing H2D chamber frame...";
      try {
        const res = await apiFetch("/api/observe/snapshot", { method: "POST", body: "{}" });
        if (previewEl && res.saved) {
          previewEl.src = `/api/observe/frame?path=latest.jpg&t=${Date.now()}`;
          previewEl.style.display = "block";
        }
        statusEl.textContent = res.saved ? `Captured frame (${res.width}x${res.height}).` : `Capture failed: ${res.reason || res.status}`;
      } catch (err) {
        statusEl.textContent = err.message;
      }
    });
  }
  if (inspectBtn) {
    inspectBtn.addEventListener("click", async () => {
      statusEl.textContent = "Running local Qwen visual inspection...";
      try {
        const res = await apiFetch("/api/observe/inspect", { method: "POST", body: "{}" });
        statusEl.textContent = `${res.observation || res.assessment} (advisory; not calibrated).`;
      } catch (err) {
        statusEl.textContent = err.message;
      }
    });
  }
  async function loadHistory() {
    if (!historyEl || !timelineEl) return;
    const data = await apiFetch("/api/observe/sessions");
    const sessions = Array.isArray(data.sessions) ? data.sessions : [];
    historyEl.innerHTML = "";
    if (!sessions.length) {
      timelineEl.textContent = "No prints recorded yet.";
      window.selectedOccurrenceId = null;
      return;
    }
    sessions.forEach((session) => {
      const option = document.createElement("option");
      option.value = session.occurrence_id;
      option.textContent = `${session.occurrence_id} · ${session.state || "UNKNOWN"}`;
      historyEl.appendChild(option);
    });
    if (!window.selectedOccurrenceId) window.selectedOccurrenceId = sessions[0].occurrence_id;
    historyEl.value = window.selectedOccurrenceId;
    await loadReview(window.selectedOccurrenceId);
  }

  let reviewGeneration = 0;
  function resetDraft() {
    const notes = document.getElementById("expNotes");
    const photos = document.getElementById("expPhotos");
    const revision = document.getElementById("expRevision");
    if (notes) notes.value = "";
    if (photos) photos.value = "";
    if (revision) revision.value = "";
  }

  async function loadReview(occurrenceId) {
    if (!occurrenceId || !timelineEl) return;
    const generation = ++reviewGeneration;
    window.selectedOccurrenceId = occurrenceId;
    resetDraft();
    const review = await apiFetch(`/api/observe/review?occurrence_id=${encodeURIComponent(occurrenceId)}`);
    if (generation !== reviewGeneration || window.selectedOccurrenceId !== occurrenceId) return;
    const frames = Array.isArray(review.frames) ? review.frames : [];
    const physical = review.physical_result === "unknown" ? "unknown" : (review.physical_result.rating || "recorded");
    timelineEl.innerHTML = "";
    const summary = document.createElement("div");
    summary.textContent = `Selected print ${occurrenceId}. Printer ${review.printer_reported_outcome || "unknown"}. Visual ${review.visual_assessment || "none"}. Physical ${physical}. Frames ${review.frame_count || frames.length}.`;
    timelineEl.appendChild(summary);
    frames.forEach((frame) => {
      const row = document.createElement("div");
      row.textContent = `${frame.reason || "capture"} · layer ${frame.layer == null ? "unknown" : frame.layer}`;
      if (frame.relative_path) {
        const img = document.createElement("img");
        img.alt = frame.reason || "print frame";
        img.src = `/api/observe/frame?path=${encodeURIComponent(frame.relative_path)}`;
        img.style.width = "72px";
        img.style.marginRight = "6px";
        row.prepend(img);
      }
      timelineEl.appendChild(row);
    });
  }

  if (historyEl) {
    historyEl.addEventListener("change", () => loadReview(historyEl.value));
    window.refreshSelectedReview = () => loadReview(window.selectedOccurrenceId);
    loadHistory().catch((err) => { if (timelineEl) timelineEl.textContent = err.message; });
  }
  if (modeSelect) {
    modeSelect.addEventListener("change", async () => {
      try {
        await apiFetch("/api/observe/config", { method: "POST", body: JSON.stringify({ resource_mode: modeSelect.value }) });
        await refresh();
      } catch (err) {
        statusEl.textContent = err.message;
      }
    });
  }
})();
