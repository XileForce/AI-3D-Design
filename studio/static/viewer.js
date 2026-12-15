/* Local design-review 3D viewer. Z-up matching Bambu Lab H2D build plate. */
const viewport = document.getElementById("viewport");
const statusEl = document.getElementById("status");
const explode = document.getElementById("explode");
const clip = document.getElementById("clip");
const projectSelect = document.getElementById("projectSelect");
const statusBadge = document.getElementById("statusBadge");
const dimsText = document.getElementById("dimsText");
const sliceSummary = document.getElementById("sliceSummary");
const diagJson = document.getElementById("diagJson");
const candidatesCard = document.getElementById("candidatesCard");
const candidatesList = document.getElementById("candidatesList");
const previewCard = document.getElementById("previewCard");
const contactImg = document.getElementById("contactImg");
const jobStatus = document.getElementById("jobStatus");

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(viewport.clientWidth, viewport.clientHeight);
renderer.localClippingEnabled = true;
viewport.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color("#f4f1ea");
let useOrtho = false;
let perspCam = new THREE.PerspectiveCamera(35, viewport.clientWidth / viewport.clientHeight, 0.1, 5000);
perspCam.up.set(0, 0, 1);
let orthoCam = new THREE.OrthographicCamera(-100, 100, 100, -100, 0.1, 5000);
orthoCam.up.set(0, 0, 1);
let camera = perspCam;

scene.add(new THREE.HemisphereLight("#fff6e8", "#8aa0a8", 1.15));
const key = new THREE.DirectionalLight("#ffffff", 1.35);
key.position.set(80, -140, 200);
scene.add(key);
const fill = new THREE.DirectionalLight("#d7e6ea", 0.45);
fill.position.set(-120, 80, 70);
scene.add(fill);

// H2D 325x320 mm build plate reference
const plateGroup = new THREE.Group();
const grid = new THREE.GridHelper(320, 16, "#b8afa0", "#dfd8ca");
grid.rotation.x = Math.PI / 2;
plateGroup.add(grid);
scene.add(plateGroup);

let bboxHelper = null;
const parts = [];
const clipPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
let stamp = "";
let target = new THREE.Vector3();
let radius = 140;
let theta = 0.7;
let phi = 1.05;
let shadeMode = "color"; // color | clay | wire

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
  bboxHelper = new THREE.Box3Helper(box, 0x2d7ff9);
  bboxHelper.visible = document.getElementById("bboxToggle").classList.contains("active");
  scene.add(bboxHelper);
  spherical();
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
  parts.forEach((p) => scene.remove(p.mesh));
  parts.length = 0;
}

async function loadManifest() {
  const response = await fetch("manifest.json", { cache: "no-store" });
  const manifest = await response.json();
  clearParts();
  for (const part of manifest.parts) {
    const meshResponse = await fetch(part.stl, { cache: "no-store" });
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
  fit();
  statusEl.textContent = manifest.name + " · drag to rotate, wheel to zoom, right-drag to pan";
}

async function refreshState() {
  try {
    const [pRes, sRes] = await Promise.all([
      fetch("/api/projects", { cache: "no-store" }),
      fetch("/api/state", { cache: "no-store" }),
    ]);
    const plist = await pRes.json();
    const state = await sRes.json();
    projectSelect.innerHTML = "";
    for (const item of plist.projects) {
      const opt = document.createElement("option");
      opt.value = item.name;
      opt.textContent = `${item.name} (${item.project_type})`;
      if (item.name === state.path) opt.selected = true;
      projectSelect.appendChild(opt);
    }
    statusBadge.className = `badge ${state.tone}`;
    statusBadge.textContent = state.plain_status;
    const dims = state.manifest.published_dimensions_mm || state.manifest.physical_dimensions_mm;
    dimsText.textContent = dims ? `Size: ${dims.x || "?"} × ${dims.y || "?"} × ${dims.z || dims.height || "?"} mm` : "";
    if (state.slice && state.slice.stats) {
      const st = state.slice.stats;
      sliceSummary.textContent = `Print: ${st.prediction_human} · ${st.filament_grams} g · ${st.layer_count} layers`;
    } else {
      sliceSummary.textContent = "Not sliced yet.";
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
        row.innerHTML = `<span>${c.model} s${c.seed} (${c.readiness})</span>`;
        const b = document.createElement("button");
        b.className = "btn";
        b.textContent = "Use";
        b.onclick = async () => {
          await fetch("/api/select-candidate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ candidate_id: c.candidate_id }) });
          stamp = "";
          await refreshIfNeeded();
          await refreshState();
        };
        row.appendChild(b);
        candidatesList.appendChild(row);
      }
    } else {
      candidatesCard.style.display = "none";
    }
    diagJson.textContent = JSON.stringify(state.manifest, null, 2);
  } catch (e) { /* ignore transient */ }
}

async function refreshIfNeeded() {
  try {
    const response = await fetch("stamp.txt", { cache: "no-store" });
    const next = await response.text();
    if (next && next !== stamp) {
      stamp = next;
      await loadManifest();
      await refreshState();
    }
  } catch (error) {
    if (parts.length === 0) statusEl.textContent = "Waiting for a build...";
  }
}

projectSelect.addEventListener("change", async () => {
  await fetch("/api/select-project", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: projectSelect.value }) });
  stamp = "";
  await refreshIfNeeded();
});

document.getElementById("sliceBtn").addEventListener("click", async () => {
  sliceSummary.textContent = "Slicing in Bambu Studio...";
  const r = await fetch("/api/slice", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ supports: true }) });
  const data = await r.json();
  if (data.error) sliceSummary.textContent = data.error;
  else await refreshState();
});

document.getElementById("openBambuBtn").addEventListener("click", async () => {
  const r = await fetch("/api/open-bambu", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  const data = await r.json();
  sliceSummary.textContent = data.note || data.error;
});

document.getElementById("genBtn").addEventListener("click", async () => {
  const payload = {
    project: document.getElementById("newProjName").value,
    description: document.getElementById("newProjDesc").value,
    height_mm: Number(document.getElementById("newProjHeight").value),
    quality_mode: document.getElementById("newProjMode").value,
  };
  const r = await fetch("/api/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await r.json();
  jobStatus.textContent = data.error || "Started...";
});

document.getElementById("cancelBtn").addEventListener("click", async () => {
  await fetch("/api/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
});

setInterval(async () => {
  try {
    const r = await fetch("/api/job-status", { cache: "no-store" });
    const j = await r.json();
    if (j.state === "running") jobStatus.textContent = `${j.stage}: ${j.detail}`;
    else if (j.state === "completed") { jobStatus.textContent = j.stage; stamp = ""; refreshIfNeeded(); }
    else if (j.state === "failed") jobStatus.textContent = `Error: ${j.error}`;
  } catch (e) {}
}, 1500);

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

function frame() { renderer.render(scene, camera); requestAnimationFrame(frame); }
frame();
refreshIfNeeded();
setInterval(refreshIfNeeded, 2000);
