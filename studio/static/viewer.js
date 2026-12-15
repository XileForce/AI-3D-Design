/* Local orbit viewer. Geometry is Z-up, matching the CAD models. */
const status = document.getElementById("status");
const explode = document.getElementById("explode");
const clip = document.getElementById("clip");

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.localClippingEnabled = true;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color("#f4f1ea");
const camera = new THREE.PerspectiveCamera(35, window.innerWidth / window.innerHeight, 0.1, 5000);
camera.up.set(0, 0, 1);

scene.add(new THREE.HemisphereLight("#fff6e8", "#8aa0a8", 1.15));
const key = new THREE.DirectionalLight("#ffffff", 1.35);
key.position.set(40, -80, 120);
scene.add(key);
const fill = new THREE.DirectionalLight("#d7e6ea", 0.45);
fill.position.set(-80, 40, 40);
scene.add(fill);

const grid = new THREE.GridHelper(400, 20, "#c8bfb2", "#e3dcd0");
grid.rotation.x = Math.PI / 2;
scene.add(grid);

const parts = [];
const clipPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), 0);
let stamp = "";
let target = new THREE.Vector3();
let radius = 80;
let theta = 0.7;
let phi = 1.05;

function spherical() {
  const x = radius * Math.sin(phi) * Math.cos(theta);
  const y = radius * Math.sin(phi) * Math.sin(theta);
  const z = radius * Math.cos(phi);
  camera.position.set(target.x + x, target.y + y, target.z + z);
  camera.lookAt(target);
}

function applyOffsets() {
  const amount = Number(explode.value) / 100;
  const clipAt = Number(clip.value);
  clipPlane.constant = clipAt;
  parts.forEach((part) => {
    part.mesh.position.set(
      part.base[0] + part.shift[0] * amount,
      part.base[1] + part.shift[1] * amount,
      part.base[2] + part.shift[2] * amount
    );
  });
}

function fit() {
  const box = new THREE.Box3();
  parts.forEach((part) => box.expandByObject(part.mesh));
  if (box.isEmpty()) {
    return;
  }
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  target = center;
  radius = Math.max(size.x, size.y, size.z) * 1.8;
  // The clip plane faces -X, so its constant must sit past the highest X or it
  // cuts parts that are not centered on the origin.
  clip.max = (box.max.x + 2).toFixed(1);
  clip.min = (box.min.x - 2).toFixed(1);
  clip.value = clip.max;
  clipPlane.constant = Number(clip.value);
  spherical();
}

function parseSTL(buffer) {
  const view = new DataView(buffer);
  const count = view.getUint32(80, true);
  if (84 + count * 50 !== buffer.byteLength || count === 0) {
    throw new Error("Expected a binary STL.");
  }
  const positions = new Float32Array(count * 9);
  const normals = new Float32Array(count * 9);
  let offset = 84;
  for (let face = 0; face < count; face += 1) {
    const nx = view.getFloat32(offset, true);
    const ny = view.getFloat32(offset + 4, true);
    const nz = view.getFloat32(offset + 8, true);
    offset += 12;
    for (let vertex = 0; vertex < 3; vertex += 1) {
      const index = face * 9 + vertex * 3;
      positions[index] = view.getFloat32(offset, true);
      positions[index + 1] = view.getFloat32(offset + 4, true);
      positions[index + 2] = view.getFloat32(offset + 8, true);
      normals[index] = nx;
      normals[index + 1] = ny;
      normals[index + 2] = nz;
      offset += 12;
    }
    offset += 2;
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  return geometry;
}

function clearParts() {
  parts.forEach((part) => scene.remove(part.mesh));
  parts.length = 0;
}

async function loadManifest() {
  const response = await fetch("manifest.json", { cache: "no-store" });
  const manifest = await response.json();
  clearParts();
  for (const part of manifest.parts) {
    const meshResponse = await fetch(part.stl, { cache: "no-store" });
    const geometry = parseSTL(await meshResponse.arrayBuffer());
    const material = new THREE.MeshPhongMaterial({
      color: part.color,
      specular: 0x666666,
      shininess: 28,
      clippingPlanes: [clipPlane],
      side: THREE.DoubleSide,
    });
    const mesh = new THREE.Mesh(geometry, material);
    scene.add(mesh);
    parts.push({
      mesh,
      base: [0, 0, 0],
      shift: part.explode || [0, 0, 0],
    });
  }
  applyOffsets();
  fit();
  status.textContent = manifest.name + "  ·  " + (manifest.readiness || "preview") + "  ·  drag to rotate, wheel to zoom, right-drag to pan";
}

async function refreshIfNeeded() {
  try {
    const response = await fetch("stamp.txt", { cache: "no-store" });
    const next = await response.text();
    if (next && next !== stamp) {
      stamp = next;
      await loadManifest();
    }
  } catch (error) {
    if (parts.length === 0) {
      status.textContent = "Waiting for a build. " + error.message;
    }
  }
}

let dragging = false;
let button = 0;
let lastX = 0;
let lastY = 0;
renderer.domElement.addEventListener("pointerdown", (event) => {
  dragging = true;
  button = event.button;
  lastX = event.clientX;
  lastY = event.clientY;
  renderer.domElement.setPointerCapture(event.pointerId);
});
renderer.domElement.addEventListener("pointerup", () => {
  dragging = false;
});
renderer.domElement.addEventListener("pointermove", (event) => {
  if (!dragging) {
    return;
  }
  const dx = event.clientX - lastX;
  const dy = event.clientY - lastY;
  lastX = event.clientX;
  lastY = event.clientY;
  if (button === 2 || event.shiftKey) {
    const pan = radius * 0.0015;
    const forward = new THREE.Vector3();
    camera.getWorldDirection(forward);
    const right = new THREE.Vector3().crossVectors(forward, camera.up).normalize();
    const lift = new THREE.Vector3().crossVectors(right, forward).normalize();
    target.addScaledVector(right, -dx * pan);
    target.addScaledVector(lift, dy * pan);
  } else {
    theta -= dx * 0.008;
    phi = Math.min(Math.PI - 0.05, Math.max(0.05, phi + dy * 0.008));
  }
  spherical();
});
renderer.domElement.addEventListener("wheel", (event) => {
  radius *= event.deltaY > 0 ? 1.08 : 0.92;
  radius = Math.max(5, radius);
  spherical();
  event.preventDefault();
}, { passive: false });
renderer.domElement.addEventListener("contextmenu", (event) => event.preventDefault());
explode.addEventListener("input", applyOffsets);
clip.addEventListener("input", applyOffsets);
window.addEventListener("resize", () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

function frame() {
  renderer.render(scene, camera);
  requestAnimationFrame(frame);
}
frame();
refreshIfNeeded();
setInterval(refreshIfNeeded, 1500);
