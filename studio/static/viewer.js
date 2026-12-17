/* Local design-review 3D viewer. Z-up matching Bambu Lab H2D build plate. */
const EXPECTED_API_VERSION = 2;
let lastState = null;

const viewport = document.getElementById("viewport");
const statusEl = document.getElementById("status");
const explode = document.getElementById("explode");
const clip = document.getElementById("clip");
const projectSelect = document.getElementById("projectSelect");
const statusBadge = document.getElementById("statusBadge");
const dimsText = document.getElementById("dimsText");
const mfgFlags = document.getElementById("mfgFlags");
const sliceSummary = document.getElementById("sliceSummary");
const diagJson = document.getElementById("diagJson");
const candidatesCard = document.getElementById("candidatesCard");
const candidatesList = document.getElementById("candidatesList");
const refCard = document.getElementById("refCard");
const refImg = document.getElementById("refImg");
const previewCard = document.getElementById("previewCard");
const contactImg = document.getElementById("contactImg");
const jobStatus = document.getElementById("jobStatus");
const errorBanner = document.getElementById("errorBanner");
const errorText = document.getElementById("errorText");
const genBtn = document.getElementById("genBtn");
const sliceBtn = document.getElementById("sliceBtn");
const openBambuBtn = document.getElementById("openBambuBtn");
const openGeomBtn = document.getElementById("openGeomBtn");
const refUploadInput = document.getElementById("refUploadInput");
const clearRefBtn = document.getElementById("clearRefBtn");
const uploadPreview = document.getElementById("uploadPreview");
const revInput = document.getElementById("revInput");
const revBtn = document.getElementById("revBtn");
const revStatus = document.getElementById("revStatus");
const visualReviewCard = document.getElementById("visualReviewCard");
const visualReviewBadge = document.getElementById("visualReviewBadge");
const visualReviewFindings = document.getElementById("visualReviewFindings");
const visualReviewEvidence = document.getElementById("visualReviewEvidence");
const compareCard = document.getElementById("compareCard");
const compareSummary = document.getElementById("compareSummary");
const previewOrigBtn = document.getElementById("previewOrigBtn");
const previewRevBtn = document.getElementById("previewRevBtn");
const recordOutcomeBtn = document.getElementById("recordOutcomeBtn");
const outcomeStatus = document.getElementById("outcomeStatus");
let uploadedRefPath = "";
let uploadedRefPaths = [];

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(viewport.clientWidth, viewport.clientHeight);
renderer.localClippingEnabled = true;
viewport.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color("#f4f1ea");
let useOrtho = false;
const perspCam = new THREE.PerspectiveCamera(35, viewport.clientWidth / Math.max(viewport.clientHeight, 1), 0.1, 5000);
perspCam.up.set(0, 0, 1);
const orthoCam = new THREE.OrthographicCamera(-100, 100, 100, -100, 0.1, 5000);
orthoCam.up.set(0, 0, 1);
let camera = perspCam;

scene.add(new THREE.HemisphereLight("#fff6e8", "#8aa0a8", 1.15));
const key = new THREE.DirectionalLight("#ffffff", 1.35);
key.position.set(80, -140, 200);
scene.add(key);
const fill = new THREE.DirectionalLight("#d7e6ea", 0.45);
fill.position.set(-120, 80, 70);
scene.add(fill);

const plateGroup = new THREE.Group();
const grid = new THREE.GridHelper(320, 16, "#b8afa0", "#dfd8ca");
grid.rotation.x = Math.PI / 2;
plateGroup.add(grid);
scene.add(plateGroup);

let bboxHelper = null;
let warningHelper = null;
const parts = [];
const clipPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
let stamp = "";
let activePath = "";
let target = new THREE.Vector3();
let radius = 140;
let theta = 0.7;
let phi = 1.05;
let shadeMode = "color";

function showError(msg) {
  errorText.textContent = msg;
  errorBanner.style.display = "flex";
}

function clearError() {
  errorBanner.style.display = "none";
  errorText.textContent = "";
}

async function apiFetch(url, opts = {}) {
  const res = await fetch(url, { cache: "no-store", ...opts });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch (e) {
    throw new Error(`Invalid JSON from ${url} (HTTP ${res.status})`);
  }
  if (!res.ok) {
    throw new Error((data && data.error) || `${url} failed (HTTP ${res.status})`);
  }
  return data;
}

async function checkCompatibility() {
  const health = await apiFetch("/api/health");
  if (!health.ok || health.api_version !== EXPECTED_API_VERSION) {
    throw new Error(
      `Outdated studio server detected (API v${health.api_version || "?"}). Run 'studio viewer restart' or click Retry.`
    );
  }
  return health;
}

function updateCameraProjection() {
  const aspect = viewport.clientWidth / Math.max(viewport.clientHeight, 1);
  perspCam.aspect = aspect;
  perspCam.updateProjectionMatrix();
  const halfH = radius * Math.tan(THREE.MathUtils.degToRad(17.5));
  orthoCam.left = -halfH * aspect;
  orthoCam.right = halfH * aspect;
  orthoCam.top = halfH;
  orthoCam.bottom = -halfH;
  orthoCam.updateProjectionMatrix();
  camera = useOrtho ? orthoCam : perspCam;
}

function spherical() {
  updateCameraProjection();
  const x = radius * Math.sin(phi) * Math.cos(theta);
  const y = radius * Math.sin(phi) * Math.sin(theta);
  const z = radius * Math.cos(phi);
  camera.position.set(target.x + x, target.y + y, target.z + z);
  camera.lookAt(target);
}

function applyOffsets() {
  const amount = Number(explode.value) / 100;
  clipPlane.constant = Number(clip.value);
  parts.forEach((part) => {
    part.mesh.position.set(
      part.base[0] + part.shift[0] * amount,
      part.base[1] + part.shift[1] * amount,
      part.base[2] + part.shift[2] * amount
    );
  });
}

function applyShading() {
  parts.forEach((part) => {
    part.mesh.material.wireframe = shadeMode === "wire";
    part.mesh.material.color.set(shadeMode === "clay" ? "#c8c2b8" : part.origColor);
  });
}

function fit() {
  const box = new THREE.Box3();
  parts.forEach((part) => box.expandByObject(part.mesh));
  if (box.isEmpty()) return;
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  target = center;
  radius = Math.max(size.x, size.y, size.z) * 1.9;
  clip.max = (box.max.x + 2).toFixed(1);
  clip.min = (box.min.x - 2).toFixed(1);
  clip.value = clip.max;
  clipPlane.constant = Number(clip.value);
  if (bboxHelper) scene.remove(bboxHelper);
  if (warningHelper) { scene.remove(warningHelper); warningHelper = null; }
  bboxHelper = new THREE.Box3Helper(box, 0x2d7ff9);
  bboxHelper.visible = document.getElementById("bboxToggle").classList.contains("active");
  scene.add(bboxHelper);
  spherical();
}

function focusPrintabilityRegion(region) {
  if (!region || !region.bounds_mm || !region.center_mm) return;
  const lo = region.bounds_mm[0];
  const hi = region.bounds_mm[1];
  const box = new THREE.Box3(
    new THREE.Vector3(lo[0], lo[1], lo[2]),
    new THREE.Vector3(hi[0], hi[1], hi[2])
  );
  if (warningHelper) scene.remove(warningHelper);
  warningHelper = new THREE.Box3Helper(box, 0xe04f2a);
  scene.add(warningHelper);
  const c = region.center_mm;
  target = new THREE.Vector3(c[0], c[1], c[2]);
  const span = box.getSize(new THREE.Vector3());
  radius = Math.max(span.length() * 2.4, 24);
  spherical();
}

let _paramState = null;

async function loadPreviewModels(models) {
  clearParts();
  for (const part of models || []) {
    const meshResponse = await fetch(part.stl, { cache: "no-store" });
    if (!meshResponse.ok) throw new Error(`Failed to load preview STL ${part.stl}`);
    const geometry = parseSTL(await meshResponse.arrayBuffer());
    const material = new THREE.MeshPhongMaterial({
      color: "#7fb3d5", specular: 0x555555, shininess: 26, clippingPlanes: [clipPlane], side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(geometry, material);
    scene.add(mesh);
    parts.push({ mesh, origColor: "#7fb3d5", base: [0, 0, 0], shift: [0, 0, 0] });
  }
  applyShading();
}

function collectParamUpdates() {
  const updates = {};
  if (!_paramState || !_paramState.schema) return updates;
  const specs = _paramState.schema.parameters || [];
  specs.forEach((spec) => {
    if (!spec.editable || spec.computed) return;
    const el = document.getElementById(`paramInput_${spec.name}`);
    if (!el) return;
    if (spec.kind === "boolean") updates[spec.name] = Boolean(el.checked);
    else if (spec.kind === "number") updates[spec.name] = Number(el.value);
    else updates[spec.name] = el.value;
  });
  return updates;
}

function renderParameterEditor(paramPayload) {
  const card = document.getElementById("paramEditorCard");
  const groupsEl = document.getElementById("paramGroups");
  const errEl = document.getElementById("paramError");
  const statusElP = document.getElementById("paramStatus");
  if (!card || !groupsEl) return;
  if (!paramPayload || !paramPayload.has_parameters || !paramPayload.schema) {
    card.style.display = "none";
    groupsEl.replaceChildren();
    _paramState = null;
    return;
  }
  _paramState = paramPayload;
  card.style.display = "flex";
  errEl.style.display = "none";
  groupsEl.replaceChildren();
  const values = paramPayload.values || {};
  const specsByName = {};
  (paramPayload.schema.parameters || []).forEach((s) => { specsByName[s.name] = s; });
  const groups = paramPayload.schema.groups || [];
  groups.forEach((grp, idx) => {
    const isAdvanced = grp.name && grp.name.toLowerCase().includes("advanced");
    const container = isAdvanced ? document.createElement("details") : document.createElement("div");
    container.className = "form-stack";
    if (isAdvanced) {
      const sum = document.createElement("summary");
      sum.textContent = grp.name;
      container.appendChild(sum);
    } else if (grp.name) {
      const lbl = document.createElement("div");
      lbl.className = "meta";
      lbl.textContent = grp.name;
      container.appendChild(lbl);
    }
    (grp.parameters || []).forEach((pname) => {
      const spec = specsByName[pname];
      if (!spec) return;
      const row = document.createElement("div");
      row.className = "form-stack";
      const label = document.createElement("label");
      label.className = "meta";
      const unitTxt = spec.units ? ` (${spec.units})` : "";
      label.textContent = `${spec.display_name || spec.name}${unitTxt}`;
      row.appendChild(label);
      const val = values[spec.name] !== undefined ? values[spec.name] : spec.default;
      if (spec.kind === "boolean") {
        const chk = document.createElement("input");
        chk.type = "checkbox";
        chk.id = `paramInput_${spec.name}`;
        chk.checked = Boolean(val);
        chk.disabled = !spec.editable || spec.computed;
        row.appendChild(chk);
      } else if (spec.kind === "enum") {
        const sel = document.createElement("select");
        sel.id = `paramInput_${spec.name}`;
        sel.disabled = !spec.editable || spec.computed;
        (spec.choices || []).forEach((ch) => {
          const opt = document.createElement("option");
          opt.value = String(ch);
          opt.textContent = String(ch);
          if (String(ch) === String(val)) opt.selected = true;
          sel.appendChild(opt);
        });
        row.appendChild(sel);
      } else if (spec.kind === "number") {
        const num = document.createElement("input");
        num.type = "number";
        num.id = `paramInput_${spec.name}`;
        num.value = String(val);
        if (spec.minimum !== null && spec.minimum !== undefined) num.min = String(spec.minimum);
        if (spec.maximum !== null && spec.maximum !== undefined) num.max = String(spec.maximum);
        if (spec.increment !== null && spec.increment !== undefined) num.step = String(spec.increment);
        num.disabled = !spec.editable || spec.computed;
        row.appendChild(num);
        if (spec.editable && !spec.computed && spec.minimum !== null && spec.maximum !== null) {
          const slider = document.createElement("input");
          slider.type = "range";
          slider.id = `paramSlider_${spec.name}`;
          slider.min = String(spec.minimum);
          slider.max = String(spec.maximum);
          slider.step = String(spec.increment || 0.5);
          slider.value = String(val);
          // Slider moves update the numeric field locally without rebuilding on every tick.
          slider.addEventListener("input", () => { num.value = slider.value; });
          num.addEventListener("input", () => { slider.value = num.value; });
          row.appendChild(slider);
        }
      } else {
        const txt = document.createElement("input");
        txt.type = "text";
        txt.id = `paramInput_${spec.name}`;
        txt.value = String(val);
        txt.disabled = !spec.editable || spec.computed;
        row.appendChild(txt);
      }
      container.appendChild(row);
    });
    groupsEl.appendChild(container);
  });
  statusElP.textContent = Object.keys(paramPayload.overrides || {}).length
    ? `Active overrides: ${Object.keys(paramPayload.overrides).join(", ")}`
    : "Using design defaults.";
}

function renderRevisions(revisions) {
  const card = document.getElementById("revisionsCard");
  const list = document.getElementById("revisionsList");
  if (!card || !list) return;
  const items = Array.isArray(revisions) ? revisions : [];
  if (!items.length) {
    card.style.display = "none";
    list.replaceChildren();
    return;
  }
  card.style.display = "flex";
  list.replaceChildren();
  items.forEach((item) => {
    const row = document.createElement("div");
    row.className = "cand-row";
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `${item.revision}${item.summary ? " — " + item.summary : ""}`;
    row.appendChild(meta);
    const btn = document.createElement("button");
    btn.className = "btn";
    btn.type = "button";
    btn.textContent = "Restore";
    btn.addEventListener("click", async () => {
      try {
        clearError();
        await apiFetch("/api/restore-revision", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ revision: item.revision }),
        });
        await refreshState();
        await loadManifest(false);
      } catch (err) {
        showError(err.message);
      }
    });
    row.appendChild(btn);
    list.appendChild(row);
  });
}

(function wireParamButtons() {
  const previewBtn = document.getElementById("paramPreviewBtn");
  const applyBtn = document.getElementById("paramApplyBtn");
  const resetDefBtn = document.getElementById("paramResetDefBtn");
  const resetAccBtn = document.getElementById("paramResetAccBtn");
  const cancelBtn = document.getElementById("paramCancelBtn");
  const errEl = document.getElementById("paramError");
  const statusElP = document.getElementById("paramStatus");
  if (!previewBtn) return;

  const showParamErr = (msg) => {
    errEl.textContent = msg;
    errEl.style.display = "block";
  };
  const clearParamErr = () => {
    errEl.textContent = "";
    errEl.style.display = "none";
  };

  previewBtn.addEventListener("click", async () => {
    try {
      clearParamErr();
      statusElP.textContent = "Building preview...";
      const res = await apiFetch("/api/parameters/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates: collectParamUpdates(), quality: "draft" }),
      });
      await loadPreviewModels(res.preview_models || []);
      statusElP.textContent = "Previewing edited parameters (not published).";
    } catch (err) {
      showParamErr(err.message);
      statusElP.textContent = "";
    }
  });

  applyBtn.addEventListener("click", async () => {
    try {
      clearParamErr();
      statusElP.textContent = "Applying and rebuilding...";
      await apiFetch("/api/parameters/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates: collectParamUpdates(), quality: "draft" }),
      });
      await refreshState();
      await loadManifest(false);
      statusElP.textContent = "Parameters applied and published.";
    } catch (err) {
      showParamErr(err.message);
    }
  });

  resetDefBtn.addEventListener("click", async () => {
    try {
      clearParamErr();
      await apiFetch("/api/parameters/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates: {}, replace: true, quality: "draft" }),
      });
      await refreshState();
      await loadManifest(false);
      statusElP.textContent = "Reset to design defaults.";
    } catch (err) {
      showParamErr(err.message);
    }
  });

  const revertForm = async () => {
    clearParamErr();
    await refreshState();
    await loadManifest(false);
    statusElP.textContent = "Restored accepted revision parameters.";
  };
  resetAccBtn.addEventListener("click", revertForm);
  cancelBtn.addEventListener("click", revertForm);
})();

function renderPrintability(printability) {
  const card = document.getElementById("printabilityCard");
  const note = document.getElementById("printabilityNote");
  const list = document.getElementById("printabilityList");
  if (!card || !note || !list) return;
  const findings = (printability && Array.isArray(printability.findings)) ? printability.findings : [];
  if (!findings.length) {
    card.style.display = "none";
    list.replaceChildren();
    return;
  }
  card.style.display = "flex";
  note.textContent = "Measured geometry and inferred risks only (not verified toolpaths).";
  list.replaceChildren();
  findings.forEach((item) => {
    const row = document.createElement("div");
    row.className = "cand-row";
    const meta = document.createElement("div");
    meta.className = "meta";
    const tag = item.evidence_class === "measured_geometry" ? "measured" : "inferred risk";
    meta.textContent = `[${tag}] ${item.category}: ${item.summary}`;
    row.appendChild(meta);
    if (item.region && item.region.center_mm) {
      const btn = document.createElement("button");
      btn.className = "btn";
      btn.type = "button";
      btn.textContent = "Inspect Region";
      btn.addEventListener("click", () => focusPrintabilityRegion(item.region));
      row.appendChild(btn);
    }
    list.appendChild(row);
  });
}

function parseSTL(buffer) {
  const view = new DataView(buffer);
  const count = view.getUint32(80, true);
  if (84 + count * 50 !== buffer.byteLength || count === 0) throw new Error("Expected binary STL.");
  const positions = new Float32Array(count * 9);
  const normals = new Float32Array(count * 9);
  let offset = 84;
  for (let f = 0; f < count; f += 1) {
    const nx = view.getFloat32(offset, true);
    const ny = view.getFloat32(offset + 4, true);
    const nz = view.getFloat32(offset + 8, true);
    offset += 12;
    for (let v = 0; v < 3; v += 1) {
      const i = f * 9 + v * 3;
      positions[i] = view.getFloat32(offset, true);
      positions[i + 1] = view.getFloat32(offset + 4, true);
      positions[i + 2] = view.getFloat32(offset + 8, true);
      normals[i] = nx; normals[i + 1] = ny; normals[i + 2] = nz;
      offset += 12;
    }
    offset += 2;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  return g;
}

function clearParts() {
  parts.forEach((p) => {
    scene.remove(p.mesh);
    if (p.mesh.geometry) p.mesh.geometry.dispose();
    if (p.mesh.material) p.mesh.material.dispose();
  });
  parts.length = 0;
}

async function loadCandidatePreview(candidateId) {
  const url = `/api/candidate-preview?candidate_id=${encodeURIComponent(candidateId)}`;
  const meshResponse = await fetch(url, { cache: "no-store" });
  if (!meshResponse.ok) throw new Error(`Failed to load candidate preview (HTTP ${meshResponse.status})`);
  const geometry = parseSTL(await meshResponse.arrayBuffer());
  clearParts();
  const material = new THREE.MeshPhongMaterial({
    color: "#9fc5e8", specular: 0x555555, shininess: 26, clippingPlanes: [clipPlane], side: THREE.DoubleSide,
  });
  const mesh = new THREE.Mesh(geometry, material);
  scene.add(mesh);
  parts.push({ mesh, origColor: "#9fc5e8", base: [0, 0, 0], shift: [0, 0, 0] });
  applyShading();
  fit();
  statusEl.textContent = `Previewing candidate ${candidateId} (not yet published)`;
}

async function loadManifest(shouldFit) {
  const manifest = await apiFetch("manifest.json");
  clearParts();
  for (const part of manifest.parts || []) {
    const meshResponse = await fetch(part.stl, { cache: "no-store" });
    if (!meshResponse.ok) throw new Error(`Failed to load STL ${part.stl} (HTTP ${meshResponse.status})`);
    const geometry = parseSTL(await meshResponse.arrayBuffer());
    const origColor = part.color || "#c8c2b8";
    const material = new THREE.MeshPhongMaterial({
      color: origColor, specular: 0x555555, shininess: 26, clippingPlanes: [clipPlane], side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(geometry, material);
    scene.add(mesh);
    parts.push({ mesh, origColor, base: [0, 0, 0], shift: part.explode || [0, 0, 0] });
  }
  applyShading();
  applyOffsets();
  if (shouldFit) fit();
  statusEl.textContent = `${manifest.name} · drag to rotate, wheel to zoom, right-drag to pan`;
}

async function refreshState() {
  const [plist, state] = await Promise.all([apiFetch("/api/projects"), apiFetch("/api/state")]);
  lastState = state;
  projectSelect.innerHTML = "";
  if (!plist.projects || plist.projects.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "No projects yet";
    projectSelect.appendChild(opt);
  } else {
    for (const item of plist.projects) {
      const opt = document.createElement("option");
      opt.value = item.name;
      opt.textContent = `${item.name} (${item.project_type})`;
      if (item.name === state.path) opt.selected = true;
      projectSelect.appendChild(opt);
    }
  }

  statusBadge.className = `badge ${state.tone || "muted"}`;
  statusBadge.textContent = state.plain_status || "Ready";
  if (!state.has_preview) {
    statusEl.textContent = state.plain_status || "Draft project — no published geometry yet.";
  }
  sliceBtn.disabled = !state.active;
  openBambuBtn.disabled = !state.active;
  openGeomBtn.disabled = !state.active;

  if (!state.active) {
    clearParts();
    dimsText.textContent = "";
    mfgFlags.textContent = "";
    sliceSummary.textContent = "Select a project or create a new design.";
    previewCard.style.display = "none";
    refCard.style.display = "none";
    candidatesCard.style.display = "none";
    diagJson.textContent = "{}";
    statusEl.textContent = "No active project selected.";
    return;
  }

  const dims = state.manifest.published_dimensions_mm || state.manifest.physical_dimensions_mm;
  dimsText.textContent = dims ? `Size: ${dims.x || "?"} × ${dims.y || "?"} × ${dims.z || dims.height || "?"} mm` : "";
  const live = state.live_status || {};
  const geomLabel = live.published_readiness || state.manifest.published_readiness || "DRAFT";
  const fidLabel = live.design_fidelity_status || state.manifest.design_fidelity_status || "N/A";
  const mfgLabel = (state.manufacturing_status && state.manufacturing_status.label) || (live.slice_verified_live ? "SLICE_VERIFIED" : "Not sliced");
  const vrState = state.visual_review ? (state.visual_review.advisory_only ? "Advisory only" : (state.visual_review.review_status || "Reviewed")) : "Not reviewed";
  const userApproved = Boolean(state.manifest.manual_visual_approval || (state.candidates || []).some((c) => c.manual_visual_approval));
  const physTested = Boolean((state.print_outcomes || []).length);
  mfgFlags.textContent = `Geometry: ${geomLabel} · Visual: ${vrState} · Approved: ${userApproved ? "Yes" : "No"} · Slicer: ${mfgLabel} · Physical test: ${physTested ? "Recorded" : "Required"} · Fidelity: ${fidLabel}`;
  const stagesEl = document.getElementById("artifactStages");
  if (stagesEl && state.artifact_stages) {
    const st = state.artifact_stages;
    const dg = st.design_geometry && st.design_geometry.present ? "ready" : "none";
    const mg = st.manufacturing_geometry && st.manufacturing_geometry.present ? (st.manufacturing_geometry.readiness || "ready") : "none";
    const ps = st.prepared_slice && st.prepared_slice.verified ? "SLICE_VERIFIED" : "not prepared";
    stagesEl.textContent = `Stages — Design: ${dg} · Manufacturing: ${mg} · Prepared Slice: ${ps}`;
  }
  const optProgress = document.getElementById("optProgress");
  const optAlternatives = document.getElementById("optAlternatives");
  if (optProgress) {
    const opt = state.optimization;
    optProgress.textContent = opt
      ? `Search: ${opt.algorithm || "optimizer"} · trials ${opt.trials ?? "?"} · frontier ${opt.frontier_count ?? 0} · ${opt.stopping_reason || "in progress"}`
      : "No adaptive search has been run. Track 6C remains the safe default.";
  }
  if (optAlternatives && state.slice && state.slice.optimization) {
    const info = state.slice.optimization;
    const budget = info.budget || {};
    const summary = info.optimization_summary || {};
    optAlternatives.textContent = [
      info.algorithm ? `Engine ${info.engine || "apms"} ${info.algorithm}` : "",
      budget.new_trials != null ? `Slicing trials ${budget.new_trials} of ${budget.max_trials}. Screened ${budget.screened}.` : "",
      summary.estimated_time_saved_pct ? `Estimated print time saved: ${summary.estimated_time_saved_pct}%.` : "",
      summary.human_explanation || (info.reason ? `Selection: ${info.reason}` : ""),
      "Physical finish remains unverified.",
    ].filter(Boolean).join(" ");
  }
  renderParameterEditor(state.parameters);
  renderRevisions(state.revisions);

  const vr = state.visual_review;
  if (vr) {
    visualReviewCard.style.display = "flex";
    const statusMap = {
      consistent: ["Important features look consistent", "ok"],
      improvement_recommended: ["Design improvement recommended", "warn"],
      unverifiable_features: ["Some features could not be verified", "warn"],
      review_required: ["Review requires your input", "warn"],
      unavailable: ["Local visual review unavailable", "muted"],
    };
    const [vrLabel, vrTone] = statusMap[vr.review_status] || ["Visual review recorded", "muted"];
    const advSuffix = vr.advisory_only ? " (Advisory — Unqualified)" : "";
    visualReviewBadge.className = `badge ${vr.advisory_only ? "warn" : vrTone}`;
    visualReviewBadge.textContent = `${vrLabel}${advSuffix}`;
    const confirmed = (vr.confirmed_findings || []).map((f) => f.description || f.feature || JSON.stringify(f));
    const unobs = vr.unobservable_requirements || [];
    if (confirmed.length) {
      visualReviewFindings.textContent = `Findings: ${confirmed.join("; ")}`;
    } else if (vr.review_status === "unavailable") {
      visualReviewFindings.textContent = vr.supporting_evidence || "Local vision model is not running.";
    } else {
      visualReviewFindings.textContent = "No confirmed visual defects found.";
    }
    visualReviewEvidence.textContent = unobs.length ? `Unobservable from current views: ${unobs.slice(0, 3).join(", ")}` : "";
  } else {
    visualReviewCard.style.display = "none";
  }
  renderPrintability(state.printability);

  const ch = state.correction_history;
  if (ch && ch.history && ch.history.length) {
    compareCard.style.display = "flex";
    const last = ch.history[ch.history.length - 1];
    compareSummary.textContent = `Action: ${last.action} · ${last.accepted ? "Improved design available" : "Kept original"} (${last.reason || ""})`;
    previewOrigBtn.onclick = () => ch.initial_candidate_id && loadCandidatePreview(ch.initial_candidate_id);
    previewRevBtn.onclick = () => ch.selected_candidate_id && loadCandidatePreview(ch.selected_candidate_id);
  } else {
    compareCard.style.display = "none";
  }
  if (state.slice && state.slice.stats) {
    const st = state.slice.stats;
    const tp = state.slice.toolpath_inspection || {};
    const applied = tp.applied_settings || {};
    const warnings = (state.slice.slicer_warnings || []).map(w => w.message).join(" · ");
    const alternatives = (state.slice.alternatives || []).map(a => a.error || `${a.layout} · ${a.ironing} · ${a.seconds}s · ${a.grams} g${a.feasible ? "" : " · " + a.reason}`).join(" / ");
    sliceSummary.textContent = `Print: ${st.prediction_human} · ${st.filament_grams} g · ${st.layer_count} layers · ${state.slice.support_policy || "unknown"} · supports ${tp.support_extrusion_segments ?? "?"} moves · ironing ${applied.ironing_type || "?"} (${tp.ironing_extrusion_segments ?? "?"} moves) · clumping ${applied.enable_wrapping_detection ?? "?"} · ${alternatives} ${warnings}`;
  } else {
    sliceSummary.textContent = "Not sliced yet.";
  }

  if (state.has_reference) {
    refCard.style.display = "flex";
    refImg.src = `/references/latest_reference.png?t=${Date.now()}`;
  } else {
    refCard.style.display = "none";
  }

  if (state.has_contact_sheet) {
    previewCard.style.display = "flex";
    contactImg.src = `/previews/contact_sheet.png?t=${Date.now()}`;
  } else {
    previewCard.style.display = "none";
  }

  if (state.candidates && state.candidates.length) {
    candidatesCard.style.display = "flex";
    candidatesList.innerHTML = "";
    for (const c of state.candidates) {
      const row = document.createElement("div");
      row.className = "cand-item";
      const label = document.createElement("span");
      label.textContent = `${c.model} s${c.seed} (${c.readiness})`;
      row.appendChild(label);
      const btns = document.createElement("div");
      btns.className = "grp";
      const pv = document.createElement("button");
      pv.className = "btn";
      pv.textContent = "Preview";
      pv.onclick = async () => {
        try {
          await loadCandidatePreview(c.candidate_id);
        } catch (err) {
          showError(err.message);
        }
      };
      const b = document.createElement("button");
      b.className = "btn";
      const stateName = c.visual_requirement_state || "unverified";
      const payload = { candidate_id: c.candidate_id, approved_sha256: c.stl_sha256 };
      if (stateName === "failed") {
        b.textContent = "Blocked";
        b.disabled = true;
      } else if (stateName === "satisfied") {
        b.textContent = "Use";
      } else {
        b.textContent = "Approve";
        payload.manual_visual_sha = c.stl_sha256;
        const reqSha = c.requirements_sha256 || (c.visual_review && c.visual_review.requirements_sha256);
        if (reqSha) payload.manual_requirements_sha = reqSha;
      }
      b.onclick = async () => {
        try {
          await apiFetch("/api/select-candidate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          stamp = "";
          await refreshAll(true);
        } catch (err) {
          showError(err.message);
        }
      };
      btns.appendChild(pv);
      btns.appendChild(b);
      row.appendChild(btns);
      candidatesList.appendChild(row);
    }
  } else {
    candidatesCard.style.display = "none";
  }
  diagJson.textContent = JSON.stringify(state.manifest, null, 2);
  const projectChanged = state.path !== activePath;
  activePath = state.path;
  return projectChanged;
}

async function refreshAll(forceFit = false) {
  try {
    await checkCompatibility();
    const projectChanged = await refreshState();
    clearError();
    if (!activePath) return;
    if (lastState && lastState.stamp) {
      const next = String(lastState.stamp).trim();
      if (next && (next !== stamp || forceFit || projectChanged)) {
        const shouldFit = projectChanged || forceFit || stamp === "";
        stamp = next;
        await loadManifest(shouldFit);
      }
    } else if (lastState && lastState.has_preview) {
      const stampRes = await fetch("stamp.txt", { cache: "no-store" });
      if (stampRes.ok) {
        const next = (await stampRes.text()).trim();
        if (next && (next !== stamp || forceFit || projectChanged)) {
          const shouldFit = projectChanged || forceFit || stamp === "";
          stamp = next;
          await loadManifest(shouldFit);
        }
      }
    }
  } catch (err) {
    showError(err.message);
    statusBadge.className = "badge fail";
    statusBadge.textContent = "Server connection or API mismatch";
    statusEl.textContent = err.message;
  }
}

async function pollJobStatus() {
  try {
    const j = await apiFetch("/api/job-status");
    const busy = j.state === "running" || j.state === "cancelling";
    genBtn.disabled = busy;
    if (j.state === "running") {
      const el = typeof j.elapsed_s === "number" ? ` (${j.elapsed_s.toFixed(1)}s)` : "";
      jobStatus.textContent = `${j.stage}: ${j.detail}${el}`;
    } else if (j.state === "cancelling") {
      jobStatus.textContent = `Cancelling: ${j.detail}`;
    } else if (j.state === "needs_cad_agent") {
      jobStatus.textContent = `CAD Agent Needed: ${j.detail}`;
    } else if (j.state === "manual_review_required") {
      jobStatus.textContent = `Manual review required: ${j.detail}`;
      if (j.job_id && jobStatus.dataset.review !== j.job_id) {
        jobStatus.dataset.review = j.job_id;
        await refreshAll(true);
      }
    } else if (j.state === "completed") {
      jobStatus.textContent = `${j.stage}: ${j.detail}`;
      if (j.project && j.project !== activePath) {
        stamp = "";
        await refreshAll(true);
      }
    } else if (j.state === "cancelled") {
      jobStatus.textContent = `${j.stage}: ${j.detail}`;
    } else if (j.state === "failed") {
      jobStatus.textContent = `Error: ${j.error || j.detail}`;
      showError(`Generation failed: ${j.error || j.detail}`);
    }
  } catch (err) {
    /* Handled by refreshAll */
  }
}

document.getElementById("retryBtn").addEventListener("click", () => refreshAll(true));

projectSelect.addEventListener("change", async () => {
  if (!projectSelect.value) return;
  try {
    await apiFetch("/api/select-project", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: projectSelect.value }),
    });
    stamp = "";
    await refreshAll(true);
  } catch (err) {
    showError(err.message);
  }
});

const policySelector = document.getElementById("newProjSupportPolicy");
let explicitPolicy, explicitObjective, explicitLoadedOnly;
document.getElementById("newProjObjective")?.addEventListener("change", event => {
  explicitObjective = event.target.value;
});
document.getElementById("printerLoadedOnly")?.addEventListener("change", event => {
  explicitLoadedOnly = event.target.checked;
});
policySelector?.addEventListener("change", () => { explicitPolicy = policySelector.value || undefined; });

document.getElementById("optCancelBtn")?.addEventListener("click", async () => {
  try {
    await apiFetch("/api/optimization/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const optProgress = document.getElementById("optProgress");
    if (optProgress) optProgress.textContent = "Cancellation requested. The current trial will finish.";
  } catch (err) {
    showError(err.message);
  }
});

async function showManufacturingDefault() {
  const automatic = document.getElementById("sliceEngine")?.options[0];
  if (!automatic) return;
  try {
    const capabilities = await apiFetch("/api/manufacturing/capabilities");
    const engine = capabilities.effective_default_engine;
    const options = document.getElementById("sliceEngine").options;
    const label = Array.from(options).find(option => option.value === engine)?.textContent || engine;
    if (label) automatic.textContent = `Automatic — Current production default (${label})`;
  } catch {
    // An omitted override is compatible with older servers.
  }
}

showManufacturingDefault();

sliceBtn.addEventListener("click", async () => {
  sliceSummary.textContent = "Slicing in Bambu Studio...";
  sliceBtn.disabled = true;
  try {
    const effort = document.getElementById("sliceEffort");
    const engine = document.getElementById("sliceEngine");
    const objective = document.getElementById("sliceObjective");
    const urgency = document.getElementById("sliceUrgency");
    const quantity = document.getElementById("sliceQuantity");
    await apiFetch("/api/slice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        support_policy: explicitPolicy,
        manufacturing_objective: (objective && objective.value) || explicitObjective,
        use_loaded_only: explicitLoadedOnly,
        manufacturing_effort: effort ? effort.value : "standard",
        manufacturing_engine: engine?.value || undefined,
        preparation_urgency: urgency ? urgency.value : "balanced",
        print_quantity: quantity ? Math.max(1, parseInt(quantity.value || "1", 10)) : 1,
      }),
    });
    await refreshAll(false);
  } catch (err) {
    sliceSummary.textContent = err.message;
    showError(err.message);
  } finally {
    sliceBtn.disabled = false;
  }
});

openBambuBtn.addEventListener("click", async () => {
  try {
    const data = await apiFetch("/api/open-bambu", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "auto" }),
    });
    sliceSummary.textContent = data.note;
  } catch (err) {
    showError(err.message);
  }
});

openGeomBtn.addEventListener("click", async () => {
  try {
    const data = await apiFetch("/api/open-bambu", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "geometry" }),
    });
    sliceSummary.textContent = data.note;
  } catch (err) {
    showError(err.message);
  }
});

refUploadInput.addEventListener("change", () => {
  const files = refUploadInput.files ? Array.from(refUploadInput.files) : [];
  if (!files.length) return;
  uploadedRefPaths = [];
  const uploadOne = (file) => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const proj = document.getElementById("newProjName").value || "custom-design";
        const res = await apiFetch("/api/upload-reference", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ project: proj, filename: file.name, data_base64: reader.result, view_label: file.name }),
        });
        resolve({ res, preview: reader.result });
      } catch (err) {
        reject(err);
      }
    };
    reader.readAsDataURL(file);
  });
  (async () => {
    try {
      clearError();
      for (const file of files) {
        const uploaded = await uploadOne(file);
        uploadedRefPaths.push(uploaded.res.path);
        uploadedRefPath = uploaded.res.path;
        uploadPreview.src = uploaded.preview;
      }
      uploadPreview.style.display = "block";
      clearRefBtn.style.display = "inline-block";
      jobStatus.textContent = `${uploadedRefPaths.length} reference image(s) uploaded. Extra views are kept.`;
    } catch (err) {
      uploadedRefPath = "";
      uploadedRefPaths = [];
      showError(err.message);
    }
  })();
});

clearRefBtn.addEventListener("click", () => {
  uploadedRefPath = "";
  uploadedRefPaths = [];
  refUploadInput.value = "";
  uploadPreview.src = "";
  uploadPreview.style.display = "none";
  clearRefBtn.style.display = "none";
});

revBtn.addEventListener("click", async () => {
  const instruction = (revInput.value || "").trim();
  if (!instruction) {
    revStatus.textContent = "Please enter a revision instruction.";
    return;
  }
  try {
    revBtn.disabled = true;
    revStatus.textContent = "Applying / routing revision...";
    const data = await apiFetch("/api/revise", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ instruction }),
    });
    if (data.status === "completed") {
      const interp = data.interpretation ? ` — ${data.interpretation}` : "";
      revStatus.textContent = `Revision applied (${data.classification.kind})${interp}`;
      stamp = "";
      await refreshAll(true);
    } else {
      const interp = data.interpretation ? `${data.interpretation} — ` : "";
      revStatus.textContent = `${interp}${data.message || `Routed to ${data.classification.kind}.`}`;
    }
  } catch (err) {
    revStatus.textContent = err.message;
    showError(err.message);
  } finally {
    revBtn.disabled = false;
  }
});

genBtn.addEventListener("click", async () => {
  clearError();
  const payload = {
    project: document.getElementById("newProjName").value,
    description: document.getElementById("newProjDesc").value,
    size_mm: Number(document.getElementById("newProjSize").value),
    dimension_axis: document.getElementById("newProjAxis").value,
    quality_mode: document.getElementById("newProjMode").value,
    manufacturing_objective: document.getElementById("newProjObjective").value,
    support_policy: explicitPolicy,
    manufacturing_objectives: document.getElementById("newProjObjectives").value,
    time_constraint_hours: document.getElementById("newProjHours").value || null,
    material_limit_grams: document.getElementById("newProjGrams").value || null,
    use_loaded_only: document.getElementById("newProjLoadedOnly").checked,
    hardware_changes_acceptable: document.getElementById("newProjHardwareChange").checked,
    slice_after: document.getElementById("newProjSlice").checked,
    references: uploadedRefPaths.length ? uploadedRefPaths : (uploadedRefPath ? [uploadedRefPath] : []),
  };
  try {
    genBtn.disabled = true;
    const data = await apiFetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    jobStatus.textContent = `Started job for ${data.project}...`;
  } catch (err) {
    genBtn.disabled = false;
    jobStatus.textContent = err.message;
    showError(err.message);
  }
});

document.getElementById("cancelBtn").addEventListener("click", async () => {
  try {
    await apiFetch("/api/cancel", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    await pollJobStatus();
  } catch (err) {
    showError(err.message);
  }
});

if (recordOutcomeBtn) {
  recordOutcomeBtn.addEventListener("click", async () => {
    try {
      const res = await apiFetch("/api/print-outcome", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          surface_quality: document.getElementById("outSurface").value || null,
          fit_accuracy: document.getElementById("outFit").value || null,
          notes: document.getElementById("outNotes").value,
        }),
      });
      outcomeStatus.textContent = `Saved outcome ${res.outcome.outcome_id} for revision ${res.outcome.geometry_revision || "draft"}.`;
      await refreshAll(false);
    } catch (err) {
      outcomeStatus.textContent = err.message;
      showError(err.message);
    }
  });
}

document.querySelectorAll("[data-view]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const v = btn.getAttribute("data-view");
    if (v === "front") { theta = -Math.PI / 2; phi = Math.PI / 2; }
    else if (v === "rear") { theta = Math.PI / 2; phi = Math.PI / 2; }
    else if (v === "right") { theta = 0; phi = Math.PI / 2; }
    else if (v === "left") { theta = Math.PI; phi = Math.PI / 2; }
    else if (v === "top") { theta = -Math.PI / 2; phi = 0.05; }
    else { theta = 0.7; phi = 1.05; }
    spherical();
  });
});

document.getElementById("projToggle").addEventListener("click", (e) => {
  useOrtho = !useOrtho;
  e.target.textContent = useOrtho ? "Ortho" : "Persp";
  e.target.classList.toggle("active", useOrtho);
  spherical();
});

document.getElementById("shadeToggle").addEventListener("click", (e) => {
  const order = ["color", "clay", "wire"];
  shadeMode = order[(order.indexOf(shadeMode) + 1) % order.length];
  e.target.textContent = shadeMode === "color" ? "Color" : shadeMode === "clay" ? "Clay" : "Wire";
  applyShading();
});

document.getElementById("plateToggle").addEventListener("click", (e) => {
  plateGroup.visible = !plateGroup.visible;
  e.target.classList.toggle("active", plateGroup.visible);
});

document.getElementById("bboxToggle").addEventListener("click", (e) => {
  const on = e.target.classList.toggle("active");
  if (bboxHelper) bboxHelper.visible = on;
});

let dragging = false, button = 0, lastX = 0, lastY = 0;
renderer.domElement.addEventListener("pointerdown", (e) => {
  dragging = true; button = e.button; lastX = e.clientX; lastY = e.clientY;
  renderer.domElement.setPointerCapture(e.pointerId);
});
renderer.domElement.addEventListener("pointerup", () => { dragging = false; });
renderer.domElement.addEventListener("pointermove", (e) => {
  if (!dragging) return;
  const dx = e.clientX - lastX, dy = e.clientY - lastY;
  lastX = e.clientX; lastY = e.clientY;
  if (button === 2 || e.shiftKey) {
    const pan = radius * 0.0015;
    const fwd = new THREE.Vector3(); camera.getWorldDirection(fwd);
    const right = new THREE.Vector3().crossVectors(fwd, camera.up).normalize();
    const lift = new THREE.Vector3().crossVectors(right, fwd).normalize();
    target.addScaledVector(right, -dx * pan); target.addScaledVector(lift, dy * pan);
  } else {
    theta -= dx * 0.008;
    phi = Math.min(Math.PI - 0.05, Math.max(0.05, phi + dy * 0.008));
  }
  spherical();
});
renderer.domElement.addEventListener("wheel", (e) => {
  radius = Math.max(5, radius * (e.deltaY > 0 ? 1.08 : 0.92));
  spherical(); e.preventDefault();
}, { passive: false });
renderer.domElement.addEventListener("contextmenu", (e) => e.preventDefault());
explode.addEventListener("input", applyOffsets);
clip.addEventListener("input", applyOffsets);
window.addEventListener("resize", () => {
  renderer.setSize(viewport.clientWidth, viewport.clientHeight);
  spherical();
});

const printerSummary = document.getElementById("printerSummary");
const printerPlate = document.getElementById("printerPlate");
const printerLoadedOnly = document.getElementById("printerLoadedOnly");
const printerSaveBtn = document.getElementById("printerSaveBtn");
const printerPlanBtn = document.getElementById("printerPlanBtn");
const printerPlanOut = document.getElementById("printerPlanOut");

async function refreshPrinter() {
  if (!printerSummary) return;
  try {
    const data = await apiFetch("/api/printer");
    const p = data.printer || {};
    const status = p.connection_status || "unavailable";
    const staleTag = p.stale ? " (stale)" : "";
    const plate = (p.build_plate && p.build_plate.selected) || "unselected";
    const leftN = p.nozzles && p.nozzles.left && p.nozzles.left.diameter_mm ? `${p.nozzles.left.diameter_mm}mm` : "unknown";
    const rightN = p.nozzles && p.nozzles.right && p.nozzles.right.diameter_mm ? `${p.nozzles.right.diameter_mm}mm` : "unknown";
    const spoolCount = (p.ams_units || []).reduce((acc, u) => acc + (u.trays || []).filter((t) => t.occupied).length, 0) + (p.external_spool && p.external_spool.occupied ? 1 : 0);
    printerSummary.textContent = `Status: ${status}${staleTag} | Nozzles L/R: ${leftN} / ${rightN} | Spools: ${spoolCount} | Plate: ${plate}`;
    if (printerPlate && p.build_plate && p.build_plate.selected) {
      printerPlate.value = p.build_plate.selected;
    }
    if (printerLoadedOnly && p.preferences) {
      printerLoadedOnly.checked = !!p.preferences.use_loaded_only;
    }
  } catch (err) {
    printerSummary.textContent = "Printer state unavailable.";
  }
}

if (printerSaveBtn) {
  printerSaveBtn.addEventListener("click", async () => {
    try {
      clearError();
      await apiFetch("/api/printer/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          build_plate: printerPlate ? printerPlate.value : "",
          preferences: { use_loaded_only: printerLoadedOnly ? printerLoadedOnly.checked : false },
        }),
      });
      await refreshPrinter();
    } catch (err) {
      showError(err.message);
    }
  });
}

if (printerPlanBtn) {
  printerPlanBtn.addEventListener("click", async () => {
    try {
      clearError();
      const data = await apiFetch("/api/printer/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          objective: explicitObjective,
          support_policy: explicitPolicy,
          use_loaded_only: explicitLoadedOnly,
        }),
      });
      const plan = data.plan || {};
      const sel = (data.slicing && data.slicing.selected) || {};
      const cfg = sel.config || {};
      const m = sel.metrics || {};
      const mat = (plan.material_recommendation && plan.material_recommendation.recommended_material) || "?";
      const minutes = m.estimated_time_minutes == null ? "unavailable" : m.estimated_time_minutes;
      const grams = m.estimated_filament_grams == null ? "unavailable" : m.estimated_filament_grams;
      const reason = (plan.manufacturing_configuration && plan.manufacturing_configuration.reasons && plan.manufacturing_configuration.reasons[0]) || "";
      const hardware = plan.manufacturing_configuration && plan.manufacturing_configuration.hardware_change_required ? " Hardware change required." : "";
      const adv = (plan.advanced_settings && plan.advanced_settings.overrides) || {};
      const advText = adv.ironing_type ? ` | Ironing: ${adv.ironing_type} | Clumping: ${adv.enable_wrapping_detection === "1" ? "on" : "off"} | Walls: ${adv.wall_generator || "classic"}` : "";
      printerPlanOut.textContent = `Purpose: ${plan.purpose_kind} | Objective: ${plan.resolved_objective} | Supports: ${plan.support_policy || "automatic"} | Material: ${mat}${advText} | Recommended: ${cfg.name || "unverified"} ${cfg.layer_height_mm || "?"}mm walls ${cfg.wall_loops || "?"} | Time: ${minutes} | Filament: ${grams} | slicer_verified=${!!sel.slicer_verified}. ${reason}${hardware}`;
    } catch (err) {
      showError(err.message);
    }
  });
}

function frame() { renderer.render(scene, camera); requestAnimationFrame(frame); }
frame();
refreshAll(true);
refreshPrinter();
setInterval(() => refreshAll(false), 3000);
setInterval(pollJobStatus, 1500);
