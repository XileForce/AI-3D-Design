(function () {
  const ratings = document.getElementById("expRatings");
  const save = document.getElementById("expSave");
  if (!ratings || !save || typeof apiFetch !== "function") return;

  let rating = "";
  ratings.querySelectorAll("[data-rating]").forEach((button) => {
    button.addEventListener("click", () => {
      rating = button.getAttribute("data-rating") || "";
      ratings.querySelectorAll("[data-rating]").forEach((item) => item.classList.toggle("active", item === button));
    });
  });

  async function refresh() {
    const status = document.getElementById("expStatus");
    try {
      const revisions = await apiFetch("/api/experience/revisions");
      const select = document.getElementById("expRevision");
      const current = select.value;
      select.innerHTML = '<option value="">Which version did you print?</option>';
      (revisions.revisions || []).forEach((item) => {
        const option = document.createElement("option");
        option.value = item.design_revision_id || "";
        option.textContent = item.design_revision_id || "Saved slice";
        select.appendChild(option);
      });
      select.value = current;
      const history = await apiFetch("/api/experience/history");
      const lines = (history.history || []).slice(0, 5).map((item) => {
        const when = item.created_at ? new Date(item.created_at * 1000).toLocaleDateString() : "Undated";
        const result = item.quick_rating || "unreported";
        const version = item.design_revision_id || "version not identified";
        const material = item.material_variant || item.material_family || "material not recorded";
        return `${when} · ${version} · ${material} · ${result}`;
      });
      document.getElementById("expHistory").textContent = lines.length ? lines.join("\n") : "No physical prints recorded yet.";
    } catch (err) {
      status.textContent = err.message;
    }
  }

  function numberOrNull(id) {
    const value = document.getElementById(id).value;
    return value === "" ? null : Number(value);
  }

  save.addEventListener("click", async () => {
    const status = document.getElementById("expStatus");
    const diagnosis = document.getElementById("expDiagnosis");
    status.textContent = "Saving on this computer...";
    diagnosis.textContent = "";
    const measurements = [];
    const pegNominal = numberOrNull("expPegNominal");
    const pegMeasured = numberOrNull("expPegMeasured");
    const socketNominal = numberOrNull("expSocketNominal");
    const socketMeasured = numberOrNull("expSocketMeasured");
    if (pegNominal !== null || pegMeasured !== null) {
      measurements.push({
        feature_id: "peg",
        measurement_type: "shaft_diameter",
        nominal_mm: pegNominal,
        measured_mm: pegMeasured,
      });
    }
    if (socketNominal !== null || socketMeasured !== null) {
      measurements.push({
        feature_id: "socket",
        measurement_type: "hole_diameter",
        nominal_mm: socketNominal,
        measured_mm: socketMeasured,
      });
    }
    const materialName = document.getElementById("expMaterial").value.trim();
    const occurrenceId = window.selectedOccurrenceId || null;
    const notes = document.getElementById("expNotes").value;
    const revision = document.getElementById("expRevision").value;
    const payloadKey = JSON.stringify({ occurrenceId, rating: rating || null, notes, revision, measurements, materialName });
    const submissionKey = occurrenceId ? `feedback:${occurrenceId}` : "feedback:unassociated";
    let submissionId = sessionStorage.getItem(submissionKey);
    const previousPayload = sessionStorage.getItem(`${submissionKey}:payload`);
    if (!submissionId || (previousPayload && previousPayload !== payloadKey)) {
      submissionId = `sub-${Date.now()}-${Math.random().toString(16).slice(2)}`;
      sessionStorage.setItem(submissionKey, submissionId);
    }
    sessionStorage.setItem(`${submissionKey}:payload`, payloadKey);
    const payload = {
      rating: rating || null,
      text: document.getElementById("expNotes").value,
      revision: document.getElementById("expRevision").value,
      measurements,
      occurrence_id: occurrenceId,
      submission_id: submissionId,
    };
    if (materialName) payload.material = { material_family: materialName };
    try {
      const result = await apiFetch("/api/experience/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const files = document.getElementById("expPhotos").files || [];
      for (const file of files) {
        const data = await file.arrayBuffer();
        const bytes = new Uint8Array(data);
        let binary = "";
        bytes.forEach((value) => { binary += String.fromCharCode(value); });
        await apiFetch("/api/experience/photo", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            attempt_id: result.attempt_id,
            filename: file.name,
            data_base64: btoa(binary),
          }),
        });
      }
      const identity = result.identity || {};
      const note = identity.question ? ` ${identity.question}` : "";
      status.textContent = result.revised ? `Saved correction.${note}` : `Saved.${note}`;
      if (typeof window.refreshSelectedReview === "function") await window.refreshSelectedReview();
      diagnosis.textContent = (result.diagnosis && result.diagnosis.presentation && result.diagnosis.presentation.summary) || "";
      await refresh();
    } catch (err) {
      status.textContent = err.message;
    }
  });

  refresh();
})();
