// Scene / camera / lights / OrbitControls / resize + state orchestration.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { BUILDERS, VOLUMES, MATERIALS } from './geometry.js';
import { createPanel } from './panel.js';
import { BASE, ROUNDS, createPlayer } from './tune.js';

const viewport = document.getElementById('viewport');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setClearColor(0x0f1115);
viewport.appendChild(renderer.domElement);

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 200000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;

scene.add(new THREE.HemisphereLight(0xbfd4ff, 0x20242c, 0.9));
const dir = new THREE.DirectionalLight(0xffffff, 1.1);
dir.position.set(1, 1.5, 1);
scene.add(dir);

const grid = new THREE.GridHelper(1000, 40, 0x2a2f3a, 0x1c2029);
scene.add(grid);

const partGroup = new THREE.Group();
scene.add(partGroup);
const solidMat = new THREE.MeshStandardMaterial({ color: 0x9aa4b2, metalness: 0.15, roughness: 0.55 });
const edgeMat = new THREE.LineBasicMaterial({ color: 0x38bdf8 });
let mesh = null, edges = null, lastFamily = null;

function resize() {
  const w = viewport.clientWidth, h = viewport.clientHeight;
  renderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(viewport);
resize();

async function sha8(state) {
  const params = Object.fromEntries(Object.keys(state.params).sort().map((k) => [k, state.params[k]]));
  const text = JSON.stringify({ family: state.family, material: state.material, params });
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('').slice(0, 8);
}

function rebuild(state) {
  const { geometry, volume_mm3, bbox } = BUILDERS[state.family](state.params);
  geometry.rotateX(-Math.PI / 2); // build123d Z-up -> three.js Y-up engineering view
  if (mesh) { partGroup.remove(mesh); mesh.geometry.dispose(); }
  if (edges) { partGroup.remove(edges); edges.geometry.dispose(); }

  const box = new THREE.Box3().setFromBufferAttribute(geometry.attributes.position);
  const c = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  geometry.translate(-c.x, -c.y, -c.z);
  const edgeGeo = new THREE.EdgesGeometry(geometry, 30);
  mesh = new THREE.Mesh(geometry, solidMat);
  edges = new THREE.LineSegments(edgeGeo, edgeMat);
  partGroup.add(mesh);
  partGroup.add(edges);

  const maxd = Math.max(size.x, size.y, size.z);
  grid.position.y = -size.y / 2 - 0.5;
  grid.scale.setScalar(Math.max(0.2, maxd / 500));
  if (state.family !== lastFamily) {
    const radius = 0.5 * Math.sqrt(size.x ** 2 + size.y ** 2 + size.z ** 2);
    const dist = (radius / Math.sin((camera.fov * Math.PI / 180) / 2)) * 1.2;
    camera.position.copy(new THREE.Vector3(1, 0.7, 1.1).normalize().multiplyScalar(dist));
    controls.target.set(0, 0, 0);
    lastFamily = state.family;
  }
  controls.update();

  const mass = volume_mm3 * MATERIALS[state.material].rho * 1e-9;
  panel.setReadouts({ volume: volume_mm3, mass, bbox });
  sha8(state).then((h) => panel.setHash(h));
}

const CASES = [
  { name: 'plate', params: { w: 80, h: 60, t: 10, hole_d: 8, inset: 10, rows: 2, cols: 2, fillet_r: 3 }, want: 45912.12 },
  { name: 'beam', params: { L: 200, b: 20, h: 10 }, want: 40000.0 },
  { name: 'bracket', params: { H: 80, W: 60, t: 8, L_base: 100, fillet_r: 5 }, want: 82881.90 },
];
function selfcheck() {
  const rows = CASES.map((c) => {
    const got = VOLUMES[c.name](c.params);
    const rel = Math.abs(got - c.want) / c.want;
    return { ...c, got, rel, ok: rel <= 0.0001 };
  });
  console.log('%cMechPilot selfcheck (analytic volume vs Python)', 'color:#38bdf8;font-weight:bold');
  console.table(rows.map((r) => ({
    family: r.name, volume_mm3: +r.got.toFixed(4), python: r.want,
    rel_pct: +(r.rel * 100).toFixed(5), ok: r.ok,
  })));
  panel.setSelfcheck(rows);
}
document.getElementById('selfcheck').addEventListener('click', selfcheck);

const panel = createPanel(rebuild);
rebuild(panel.getState());
selfcheck();

// AUTO TUNE playback: hand-drawn SVG convergence curve + rAF thickness tween.
const tuneBtn = document.getElementById('autotune');
const tuneStatus = document.getElementById('tune-status');
const tuneSvg = document.getElementById('tune-svg');
const tuneRound = document.getElementById('tune-round');
const tuneEnd = document.getElementById('tune-end');
const CX = (i) => 26 + i * 46.5;
const M_MAX = Math.max(...ROUNDS.map((r) => r.m_all)) * 1.15;
const CY = (m) => 80 - (m / M_MAX) * 62;
// tick step must divide 1.0 so the criterion line always lands on a labelled tick
const TICK_STEP = [0.1, 0.2, 0.25, 0.5, 1, 2, 5].find((s) => M_MAX / s <= 4 && 1 % s === 0);
let pts = [];

function drawCurve() {
  const ticks = [];
  for (let v = 0; v <= M_MAX + 1e-9; v += TICK_STEP) ticks.push(+v.toFixed(2));
  const axis =
    '<line x1="26" y1="80" x2="212" y2="80" stroke="#23262d"/>' +
    '<line x1="26" y1="12" x2="26" y2="80" stroke="#23262d"/>' +
    ROUNDS.map((r) => `<text x="${CX(r.iter)}" y="92" fill="#7c8493" font-size="8" text-anchor="middle">${r.iter}</text>`).join('') +
    ticks.map((v) => `<text x="22" y="${CY(v) + 3}" fill="#7c8493" font-size="8" text-anchor="end">${v.toFixed(1)}</text>`).join('') +
    `<line x1="26" y1="${CY(1)}" x2="212" y2="${CY(1)}" stroke="#7c8493" stroke-dasharray="4 3"/>` +
    `<text x="28" y="${CY(1) - 3}" fill="#7c8493" font-size="8" text-anchor="start">判据线</text>`;
  const poly = pts.length > 1
    ? `<polyline points="${pts.map((p) => `${CX(p.iter)},${CY(p.m_all)}`).join(' ')}" fill="none" stroke="#38bdf8" stroke-width="1.5"/>`
    : '';
  const dots = pts.map((p) => (p.m_all > 1
    ? `<circle cx="${CX(p.iter)}" cy="${CY(p.m_all)}" r="3" fill="#38bdf8"/>`
    : `<circle cx="${CX(p.iter)}" cy="${CY(p.m_all)}" r="3" fill="none" stroke="#7c8493" stroke-width="1.5"/>`)).join('');
  tuneSvg.innerHTML = axis + poly + dots;
}
drawCurve();

const player = createPlayer({
  onStart() {
    pts = [];
    drawCurve();
    tuneRound.textContent = '';
    tuneEnd.textContent = '';
    tuneStatus.textContent = 'playing…';
    tuneBtn.disabled = true;
    panel.setLocked(true);
  },
  onFrame(state, r, idx) {
    panel.syncState(state);
    rebuild(state);
    tuneStatus.textContent = `iter ${idx} · t ${state.params.t.toFixed(2)} mm`;
  },
  onRound(r) {
    pts.push(r);
    drawCurve();
    tuneRound.innerHTML =
      `iter ${r.iter} · t ${r.t} → mass ${r.mass.toFixed(4)} kg · m_all ${r.m_all} · ` +
      `<span class="${r.pass ? 'chip-pass' : 'chip-fail'}">${r.pass ? 'PASS' : 'FAIL'}</span>`;
  },
  onEnd() {
    const firstPass = ROUNDS.find((r) => r.pass);
    const last = ROUNDS[ROUNDS.length - 1];
    const red = ((firstPass.mass - last.mass) / firstPass.mass) * 100;
    tuneEnd.textContent = `converged · t=${last.t} → mass ${last.mass.toFixed(4)} kg (较首个 PASS 减重 ${red.toFixed(2)}%)`;
    tuneStatus.textContent = 'ended · iter 4';
    tuneBtn.disabled = false;
    panel.setLocked(false);
  },
});
tuneBtn.addEventListener('click', () => {
  const s = panel.getState();
  player.start(s.params.t ?? BASE.t);
});

const aboutOverlay = document.getElementById('about-overlay');
document.getElementById('about').addEventListener('click', () => aboutOverlay.classList.add('open'));
document.getElementById('about-close').addEventListener('click', () => aboutOverlay.classList.remove('open'));
aboutOverlay.addEventListener('click', (e) => { if (e.target === aboutOverlay) aboutOverlay.classList.remove('open'); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') aboutOverlay.classList.remove('open'); });

renderer.setAnimationLoop(() => {
  controls.update();
  renderer.render(scene, camera);
});