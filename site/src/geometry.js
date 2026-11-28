// Parametric geometry for the three MechPilot families. Units: mm.
// Volumes are ANALYTIC (closed form), never measured from the mesh.
import * as THREE from 'three';

const PI = Math.PI;
const CORNER = 1 - PI / 4; // area factor r^2 removed (or added) by a 90deg fillet

// Unified with app/criteria.py MATERIALS (P7.3): E/sy in MPa, rho in kg/m^3.
export const MATERIALS = {
  Q235: { E: 206000, sy: 235, rho: 7850 },
  Q345: { E: 206000, sy: 345, rho: 7850 },
  '6061-T6': { E: 68900, sy: 276, rho: 2700 },
};

// Strict geometric upper bound for fillet_r, mirroring the Python ParamError checks.
export function filletCap(family, p) {
  if (family === 'plate') return Math.min(p.w, p.h) / 2;
  if (family === 'bracket') return Math.min(Math.min(p.t, p.L_base) - 0.5, p.H - p.t, p.L_base - p.t);
  return Infinity;
}

// Slider ranges mirror the Python families' ParamError RANGES.
export const PARAM_DEFS = {
  plate: [
    { key: 'w', label: 'w 宽', min: 10, max: 1000, step: 1, def: 80 },
    { key: 'h', label: 'h 高', min: 10, max: 1000, step: 1, def: 60 },
    { key: 't', label: 't 厚', min: 1, max: 100, step: 0.5, def: 10 },
    { key: 'hole_d', label: 'hole_d 孔径', min: 0, max: 100, step: 0.5, def: 8 },
    { key: 'inset', label: 'inset 边距', min: 1, max: 500, step: 1, def: 10 },
    { key: 'rows', label: 'rows 行', min: 1, max: 10, step: 1, def: 2 },
    { key: 'cols', label: 'cols 列', min: 1, max: 10, step: 1, def: 2 },
    { key: 'fillet_r', label: 'fillet_r 圆角', min: 0, max: 500, step: 0.5, def: 3 },
  ],
  beam: [
    { key: 'L', label: 'L 长', min: 1, max: 10000, step: 1, def: 200 },
    { key: 'b', label: 'b 宽', min: 1, max: 10000, step: 1, def: 20 },
    { key: 'h', label: 'h 高', min: 1, max: 10000, step: 1, def: 10 },
  ],
  bracket: [
    { key: 'H', label: 'H 竖高', min: 10, max: 1000, step: 1, def: 80 },
    { key: 'W', label: 'W 宽', min: 10, max: 1000, step: 1, def: 60 },
    { key: 't', label: 't 厚', min: 2, max: 100, step: 0.5, def: 8 },
    { key: 'L_base', label: 'L_base 底长', min: 10, max: 1000, step: 1, def: 100 },
    { key: 'fillet_r', label: 'fillet_r 圆角', min: 0, max: 500, step: 0.5, def: 5 },
  ],
};

export function defaults(family) {
  const p = {};
  for (const d of PARAM_DEFS[family]) p[d.key] = d.def;
  return p;
}

export function plateVolume(p) {
  const r = p.fillet_r;
  const area = p.w * p.h - 4 * r * r * CORNER - p.rows * p.cols * PI * (p.hole_d / 2) ** 2;
  return area * p.t;
}
export function beamVolume(p) {
  return p.L * p.b * p.h;
}
export function bracketVolume(p) {
  const r = p.fillet_r;
  return p.W * p.t * p.H + p.W * p.L_base * p.t - p.W * p.t * p.t + p.W * r * r * CORNER;
}

function roundedRect(w, h, r) {
  const s = new THREE.Shape();
  const x = -w / 2, y = -h / 2;
  if (r <= 0) {
    s.moveTo(x, y); s.lineTo(x + w, y); s.lineTo(x + w, y + h); s.lineTo(x, y + h); s.closePath();
    return s;
  }
  s.moveTo(x + r, y);
  s.lineTo(x + w - r, y);
  s.absarc(x + w - r, y + r, r, -PI / 2, 0, false);
  s.lineTo(x + w, y + h - r);
  s.absarc(x + w - r, y + h - r, r, 0, PI / 2, false);
  s.lineTo(x + r, y + h);
  s.absarc(x + r, y + h - r, r, PI / 2, PI, false);
  s.lineTo(x, y + r);
  s.absarc(x + r, y + r, r, PI, PI * 1.5, false);
  s.closePath();
  return s;
}

export function buildPlate(p) {
  const r = Math.max(0, Math.min(p.fillet_r, filletCap('plate', p) - 1e-3));
  const shape = roundedRect(p.w, p.h, r);
  if (p.hole_d > 0) {
    const dx = p.cols > 1 ? (p.w - 2 * p.inset) / (p.cols - 1) : 0;
    const dy = p.rows > 1 ? (p.h - 2 * p.inset) / (p.rows - 1) : 0;
    const rad = p.hole_d / 2;
    for (let i = 0; i < p.cols; i++) {
      for (let j = 0; j < p.rows; j++) {
        const cx = (i - (p.cols - 1) / 2) * dx;
        const cy = (j - (p.rows - 1) / 2) * dy;
        const hole = new THREE.Path();
        hole.absarc(cx, cy, rad, 0, PI * 2, true);
        shape.holes.push(hole);
      }
    }
  }
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: p.t, bevelEnabled: false, curveSegments: 32 });
  geometry.computeVertexNormals();
  return { geometry, volume_mm3: plateVolume(p), bbox: [p.w, p.h, p.t] };
}

export function buildBeam(p) {
  const geometry = new THREE.BoxGeometry(p.L, p.b, p.h);
  geometry.translate(p.L / 2, 0, 0); // x in [0, L], y/z centered (matches Python align)
  return { geometry, volume_mm3: beamVolume(p), bbox: [p.L, p.b, p.h] };
}

export function buildBracket(p) {
  const r = Math.max(0, Math.min(p.fillet_r, filletCap('bracket', p) - 1e-3));
  const t = p.t, H = p.H, Lb = p.L_base;
  // L profile in (y, z); extruded along shape-Z by W, then axes permuted to (X=W, Y=L_base, Z=H).
  const s = new THREE.Shape();
  s.moveTo(0, 0);
  s.lineTo(Lb, 0);
  s.lineTo(Lb, t);
  s.lineTo(t + r, t);
  if (r > 0) s.absarc(t + r, t + r, r, -PI / 2, PI, true); // concave inner fillet, adds material
  s.lineTo(t, H);
  s.lineTo(0, H);
  s.closePath();
  const geometry = new THREE.ExtrudeGeometry(s, { depth: p.W, bevelEnabled: false, curveSegments: 32 });
  geometry.applyMatrix4(new THREE.Matrix4().set(
    0, 0, 1, 0,
    1, 0, 0, 0,
    0, 1, 0, 0,
    0, 0, 0, 1));
  geometry.computeVertexNormals();
  return { geometry, volume_mm3: bracketVolume(p), bbox: [p.W, p.L_base, p.H] };
}

export const BUILDERS = { plate: buildPlate, beam: buildBeam, bracket: buildBracket };
export const VOLUMES = { plate: plateVolume, beam: beamVolume, bracket: bracketVolume };