// Native-DOM parameter panel. No framework. Emits state changes to the caller.
import { PARAM_DEFS, MATERIALS, defaults, filletCap } from './geometry.js';

export function createPanel(onChange) {
  const familySel = document.getElementById('family');
  const matSel = document.getElementById('material');
  const left = document.getElementById('left');
  const mVol = document.getElementById('m-volume');
  const mMass = document.getElementById('m-mass');
  const mBbox = document.getElementById('m-bbox');
  const hashEl = document.getElementById('hash');
  const scOut = document.getElementById('selfcheck-out');

  let family = 'plate';
  let material = 'Q235';
  let params = defaults(family);
  let locked = false;

  for (const f of ['plate', 'beam', 'bracket']) familySel.add(new Option(f, f));
  for (const m of Object.keys(MATERIALS)) matSel.add(new Option(m, m));
  familySel.value = family;
  matSel.value = material;

  const ctrlRefs = {};

  function buildSliders() {
    left.innerHTML = '';
    for (const k of Object.keys(ctrlRefs)) delete ctrlRefs[k];
    for (const d of PARAM_DEFS[family]) {
      const row = document.createElement('div');
      row.className = 'ctrl';
      const lab = document.createElement('label');
      lab.textContent = d.label;
      const val = document.createElement('span');
      val.className = 'val';
      val.textContent = params[d.key];
      const inp = document.createElement('input');
      inp.type = 'range';
      inp.min = d.min; inp.max = d.max; inp.step = d.step; inp.value = params[d.key];
      inp.disabled = locked;
      inp.addEventListener('input', () => {
        params[d.key] = parseFloat(inp.value);
        val.textContent = params[d.key];
        syncFillet();
        emit();
      });
      lab.appendChild(val);
      row.appendChild(lab);
      row.appendChild(inp);
      let warn = null;
      if (d.key === 'fillet_r') {
        warn = document.createElement('div');
        warn.className = 'warn';
        row.appendChild(warn);
      }
      ctrlRefs[d.key] = { row, inp, val, warn, def: d };
      left.appendChild(row);
    }
    syncFillet();
  }

  // Compress the fillet_r slider max to the legal geometric bound (Python ParamError),
  // clamp + flag red if the current value no longer fits after w/h/t/... changes.
  function syncFillet() {
    const ref = ctrlRefs.fillet_r;
    if (!ref) return;
    const cap = filletCap(family, params);
    const step = ref.def.step;
    const maxLegal = Math.max(0, Math.floor((cap - 1e-9) / step) * step);
    ref.inp.max = maxLegal;
    const over = params.fillet_r > maxLegal;
    if (over) {
      params.fillet_r = maxLegal;
      ref.inp.value = maxLegal;
      ref.val.textContent = maxLegal;
    }
    ref.row.classList.toggle('over', over);
    ref.warn.textContent = over ? 'fillet_r 超出几何上限' : '';
  }

  function emit() { onChange({ family, material, params: { ...params } }); }

  familySel.addEventListener('change', () => {
    family = familySel.value;
    params = defaults(family);
    buildSliders();
    emit();
  });
  matSel.addEventListener('change', () => { material = matSel.value; emit(); });

  buildSliders();

  return {
    getState: () => ({ family, material, params: { ...params } }),
    syncState(s) {
      const famChanged = s.family !== family;
      family = s.family;
      material = s.material;
      params = { ...s.params };
      familySel.value = family;
      matSel.value = material;
      if (famChanged) buildSliders();
      else {
        for (const k of Object.keys(ctrlRefs)) {
          const v = params[k];
          ctrlRefs[k].inp.value = v;
          ctrlRefs[k].val.textContent = Number.isInteger(v) ? v : +v.toFixed(2);
        }
        syncFillet();
      }
    },
    setLocked(b) {
      locked = b;
      familySel.disabled = b;
      matSel.disabled = b;
      for (const inp of left.querySelectorAll('input')) inp.disabled = b;
    },
    setReadouts({ volume, mass, bbox }) {
      mVol.textContent = volume.toFixed(2);
      mMass.textContent = mass.toFixed(4);
      mBbox.textContent = bbox.map((v) => v.toFixed(1)).join(' × ');
    },
    setHash(h) { hashEl.textContent = h; },
    setSelfcheck(rows) {
      scOut.innerHTML = '';
      for (const r of rows) {
        const line = document.createElement('div');
        line.className = 'sc-line' + (r.ok ? '' : ' sc-bad');
        line.textContent = `${r.name}  ${r.got.toFixed(2)}  (Python ${r.want.toFixed(2)}, Δ${(r.rel * 100).toFixed(4)}%)  ${r.ok ? 'OK' : 'FAIL'}`;
        scOut.appendChild(line);
      }
    },
  };
}