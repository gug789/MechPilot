const ROUNDS = [
  { iter: 0, t: 3.0, V: 31911.5, nodes: 615, elems: 320, delta: 3.068, sigma: 444.44, n: 0.5288, ratio: 0.1043, mass: 0.2505, pass: false, fail: '强度' },
  { iter: 1, t: 3.9, V: 41258.9, nodes: 615, elems: 320, delta: 1.3967, sigma: 263.0, n: 0.8935, ratio: 0.2291, mass: 0.3239, pass: false, fail: '强度' },
  { iter: 2, t: 5.7, V: 59662.1, nodes: 615, elems: 320, delta: 0.4474, sigma: 123.09, n: 1.9088, ratio: 0.7152, mass: 0.4683, pass: false, fail: '刚度' },
  { iter: 3, t: 7.5, V: 77676.5, nodes: 615, elems: 320, delta: 0.1964, sigma: 71.11, n: 3.3047, ratio: 1.6296, mass: 0.6098, pass: true, fail: null },
  { iter: 4, t: 6.6, V: 68717.9, nodes: 615, elems: 320, delta: 0.2882, sigma: 91.83, n: 2.5591, ratio: 1.1104, mass: 0.5394, pass: true, fail: null },
];

const ROUND_MS = 2400;
const TOTAL_MS = ROUND_MS * ROUNDS.length;
const NODES = {
  N1: { left: 580, top: 56, width: 280, height: 60, title: '需求输入', tip: '载荷、材料与安全系数' },
  N2: { left: 580, top: 156, width: 280, height: 88, title: '参数化建模', tip: '参数更新并重建实体几何' },
  N3: { left: 580, top: 284, width: 280, height: 60, title: '网格生成', tip: '演示统一使用 615 节点 / 320 单元' },
  N4: { left: 580, top: 384, width: 280, height: 88, title: 'Hex8 求解', tip: '自研 Hex8 有限元刚度求解' },
  N4b: { left: 920, top: 384, width: 280, height: 88, title: '解析解对照', tip: '有限元结果与解析解交叉校验' },
  N5: { left: 580, top: 512, width: 280, height: 104, title: '判据闸门', tip: '强度、刚度、屈曲与质量硬门控' },
  N6: { left: 300, top: 380, width: 180, height: 100, title: '调参器', tip: '依据失败判据进行有界贪心调参' },
  N7: { left: 580, top: 680, width: 280, height: 60, title: '交付', tip: '导出 STEP、验证报告与减重结果' },
};

const EDGES = {
  L1: { d: 'M720,116 L720,156', duration: 300 },
  L2: { d: 'M720,244 L720,284', duration: 300 },
  L3: { d: 'M720,344 L720,384', duration: 300 },
  L4: { d: 'M720,472 L720,512', duration: 300 },
  L5: { d: 'M720,616 L720,680', duration: 700 },
  L6: { d: 'M860,428 L920,428', duration: 300, both: true },
  LOOP_A: { d: 'M720,616 L720,642 Q720,650 712,650 L398,650 Q390,650 390,642 L390,480', duration: 400, red: true },
  LOOP_B: { d: 'M390,380 L390,208 Q390,200 398,200 L580,200', duration: 400, red: true },
};

function nodeMarkup(id, body) {
  const n = NODES[id];
  return `<article class="loop-node" id="loop-${id}" style="left:${n.left}px;top:${n.top}px;width:${n.width}px;height:${n.height}px">
    <div class="loop-node-title">${n.title}</div>${body}
    <div class="loop-tooltip">${n.tip}</div>
  </article>`;
}

function buildView() {
  const view = document.createElement('section');
  view.id = 'loop-view';
  view.className = 'loop-view is-hidden';
  view.setAttribute('aria-label', 'MechPilot 闭环拓扑');
  const paths = Object.entries(EDGES).map(([id, edge]) => `
    <path id="loop-edge-${id}" class="loop-edge${edge.red ? ' loop-edge-red' : ''}" d="${edge.d}" />
    ${edge.both ? '<path class="loop-edge-arrow" d="M860,428 L920,428" marker-start="url(#loop-arrow-start)" marker-end="url(#loop-arrow-end)" />' : ''}
  `).join('');
  const signals = Object.entries(EDGES).map(([id, edge]) => `
    <i class="loop-signal" data-signal="${id}" style="offset-path:path('${edge.d}');--signal-duration:${edge.duration}ms"></i>
    ${edge.both ? `<i class="loop-signal" data-signal="${id}" style="offset-path:path('M920,428 L860,428');--signal-duration:${edge.duration}ms"></i>` : ''}
  `).join('');
  view.innerHTML = `
    <div class="loop-stage">
      <div class="loop-ambient"></div>
      <svg class="loop-lines" viewBox="0 0 1440 900" aria-hidden="true">
        <defs>
          <marker id="loop-arrow-start" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M9,1 L1,5 L9,9" fill="none" stroke="#1e3a4c" stroke-width="1.5"/></marker>
          <marker id="loop-arrow-end" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M1,1 L9,5 L1,9" fill="none" stroke="#1e3a4c" stroke-width="1.5"/></marker>
          <filter id="loop-glow"><feGaussianBlur stdDeviation="3"/></filter>
        </defs>
        <g class="loop-edge-group">${paths}</g>
      </svg>
      <div class="loop-signals">${signals}</div>
      <div class="loop-rounds" aria-label="五轮调参进度">${ROUNDS.map((r) => `<i data-round-dot="${r.iter}"></i>`).join('')}</div>
      <div class="loop-banner" id="loop-banner"></div>
      ${nodeMarkup('N1', '<div class="loop-value loop-value-small">500 N · Q235 · n≥1.5</div>')}
      ${nodeMarkup('N2', '<div class="loop-value" id="loop-n2-value">t = — &nbsp; V = — mm³</div><div class="loop-sub">✓体积 &nbsp; ✓拓扑 &nbsp; ✓重心</div>')}
      ${nodeMarkup('N3', '<div class="loop-value loop-value-small" id="loop-n3-value">— 节点 / — 单元</div>')}
      ${nodeMarkup('N4', '<div class="loop-value" id="loop-n4-value">δ = — mm</div><div class="loop-sub">自研 · 24×24 单元刚度</div>')}
      ${nodeMarkup('N4b', '<div class="loop-value">δ = 0.776699 mm</div><div class="loop-sub" id="loop-n4b-value">偏差 —% ✓</div>')}
      ${nodeMarkup('N5', `<div class="loop-criteria">
        <div class="loop-criterion" data-criterion="强度"><span>强度</span><b id="loop-n-value">n = —</b><em>·</em></div>
        <div class="loop-criterion" data-criterion="刚度"><span>刚度</span><b id="loop-r-value">δ/L = —</b><em>·</em></div>
        <div class="loop-criterion" data-criterion="屈曲"><span>屈曲</span><b>λ = 211.8</b><em>·</em></div>
        <div class="loop-criterion" data-criterion="质量"><span>质量</span><b id="loop-m-value">— kg ≤ 1</b><em>·</em></div>
      </div>`)}
      ${nodeMarkup('N6', '<div class="loop-value loop-value-small" id="loop-n6-value">t — → —</div><div class="loop-sub">贪心步长 0.9</div>')}
      ${nodeMarkup('N7', '<div class="loop-value loop-value-small">STEP · 报告 · 减重 11.5%</div>')}
    </div>
    <button class="loop-replay" id="loop-replay" type="button" title="重播" aria-label="重播" disabled>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20,11a8,8 0 1,0-2.34,5.66M20,4v7h-7"/></svg>
    </button>`;
  document.body.appendChild(view);
  return view;
}

function buildTabs() {
  const tabs = document.createElement('nav');
  tabs.className = 'loop-tabs';
  tabs.setAttribute('aria-label', '视图切换');
  tabs.innerHTML = '<button type="button" data-loop-tab="workbench" class="is-selected" aria-pressed="true">工作台</button><button type="button" data-loop-tab="loop" aria-pressed="false">闭环</button>';
  document.querySelector('#topbar .brand').after(tabs);
  return tabs;
}

export function initLoopView() {
  if (document.getElementById('loop-view')) return;
  const view = buildView();
  const tabs = buildTabs();
  const app = document.getElementById('app');
  const replay = view.querySelector('#loop-replay');
  const banner = view.querySelector('#loop-banner');
  const dots = [...view.querySelectorAll('[data-round-dot]')];
  const nodes = Object.fromEntries(Object.keys(NODES).map((id) => [id, view.querySelector(`#loop-${id}`)]));
  const edges = Object.fromEntries(Object.keys(EDGES).map((id) => [id, view.querySelector(`#loop-edge-${id}`)]));
  const signals = [...view.querySelectorAll('.loop-signal')];
  const criteria = [...view.querySelectorAll('.loop-criterion')];
  let mode = 'workbench';
  let playing = false;
  let paused = false;
  let ended = false;
  let elapsed = 0;
  let lastTimestamp = null;
  let rafId = 0;
  let renderedRound = -2;
  let renderedPhase = '';
  let detachedBadge = null;

  function setMode(next) {
    mode = next;
    const loop = next === 'loop';
    const badge = document.querySelector('qoder-sites-badge');
    if (loop && badge) {
      detachedBadge = badge;
      badge.remove();
    } else if (!loop && detachedBadge) {
      document.body.appendChild(detachedBadge);
      detachedBadge = null;
    }
    document.body.classList.toggle('loop-active', loop);
    document.body.classList.toggle('loop-paused', !loop);
    view.classList.toggle('is-hidden', !loop);
    app.setAttribute('aria-hidden', String(loop));
    tabs.querySelectorAll('[data-loop-tab]').forEach((button) => {
      const selected = button.dataset.loopTab === next;
      button.classList.toggle('is-selected', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
  }

  function writeRound(r) {
    const dev = Math.abs(r.delta - 0.776699) / 0.776699 * 100;
    view.querySelector('#loop-n2-value').textContent = `t = ${r.t.toFixed(1)}  V = ${r.V.toFixed(1)} mm³`;
    view.querySelector('#loop-n3-value').textContent = `${r.nodes} 节点 / ${r.elems} 单元`;
    view.querySelector('#loop-n4-value').textContent = `δ = ${r.delta.toFixed(4)} mm`;
    view.querySelector('#loop-n4b-value').textContent = `偏差 ${dev.toFixed(3)}% ✓`;
    view.querySelector('#loop-n-value').textContent = `n = ${r.n.toFixed(4)}`;
    view.querySelector('#loop-r-value').textContent = `δ/L = ${r.ratio.toFixed(4)}`;
    view.querySelector('#loop-m-value').textContent = `${r.mass.toFixed(4)} kg ≤ 1`;
    const next = ROUNDS[r.iter + 1];
    view.querySelector('#loop-n6-value').textContent = next ? `t ${r.t.toFixed(1)} → ${next.t.toFixed(1)}` : '收敛完成';
    criteria.forEach((row) => {
      const key = row.dataset.criterion;
      const ok = key === '强度' ? r.n >= 1.5 : key === '刚度' ? r.ratio >= 1 : key === '屈曲' ? true : r.mass <= 1;
      row.dataset.ok = String(ok);
      row.dataset.fail = String(!r.pass && r.fail === key);
      row.querySelector('em').textContent = '·';
    });
  }

  function clearDynamic() {
    Object.values(nodes).forEach((node) => node.classList.remove('is-active', 'is-pass', 'is-fail'));
    Object.values(edges).forEach((edge) => edge.classList.remove('is-active', 'is-pass'));
    signals.forEach((signal) => signal.classList.remove('is-active'));
    criteria.forEach((row) => row.classList.remove('is-lit', 'is-fail'));
    view.classList.remove('is-first-pass', 'is-converged', 'is-ended');
    banner.classList.remove('is-visible');
    replay.disabled = true;
  }

  function activate(id) { nodes[id].classList.add('is-active'); }

  function activateEdge(id, pass = false) {
    edges[id].classList.add('is-active');
    if (pass) edges[id].classList.add('is-pass');
    signals.filter((signal) => signal.dataset.signal === id).forEach((signal) => signal.classList.add('is-active'));
  }

  function render() {
    if (mode !== 'loop') return;
    const roundIndex = ended ? ROUNDS.length - 1 : Math.min(ROUNDS.length - 1, Math.floor(elapsed / ROUND_MS));
    const local = ended ? ROUND_MS : elapsed % ROUND_MS;
    const r = ROUNDS[roundIndex];
    const step = ended ? 6 : local < 300 ? 0 : local < 600 ? 1 : local < 900 ? 2 : local < 1200 ? 3 : local < 1700 ? 4 : 5;
    const lit = step === 4 ? Math.min(4, Math.max(0, Math.floor((local - 1200) / 120))) : 0;
    const phase = `${ended ? 'ended' : roundIndex}:${step}:${lit}`;
    if (phase === renderedPhase) return;
    renderedPhase = phase;
    if (roundIndex !== renderedRound) {
      writeRound(r);
      nodes.N5.classList.remove('is-shaking');
      renderedRound = roundIndex;
    }
    clearDynamic();
    const completed = ended ? ROUNDS.length : Math.floor(elapsed / ROUND_MS);
    dots.forEach((dot, i) => {
      dot.classList.toggle('is-done', i < completed);
      dot.classList.toggle('is-current', !ended && i === roundIndex);
    });

    if (ended) {
      view.classList.add('is-ended');
      activate('N7');
      criteria.forEach((row) => row.classList.add('is-lit'));
      replay.disabled = false;
      return;
    }

    if (local < 300) activate('N1');
    else if (local < 600) { activate('N2'); activateEdge('L1'); }
    else if (local < 900) { activate('N3'); activateEdge('L2'); }
    else if (local < 1200) { activate('N4'); activate('N4b'); activateEdge('L3'); activateEdge('L6'); }
    else if (local < 1700) {
      activate('N5');
      activateEdge('L4');
      if (!r.pass) nodes.N5.classList.add('is-fail', 'is-shaking');
      else nodes.N5.classList.add('is-pass');
      criteria.forEach((row, i) => {
        if (local >= 1320 + i * 120) {
          row.classList.add('is-lit');
          if (row.dataset.fail === 'true') row.classList.add('is-fail');
          row.querySelector('em').textContent = row.dataset.fail === 'true' ? '✗' : '✓';
        }
      });
    } else if (!r.pass) {
      activate('N6');
      nodes.N5.classList.add('is-fail');
      criteria.forEach((row) => {
        row.classList.add('is-lit');
        if (row.dataset.fail === 'true') row.classList.add('is-fail');
        row.querySelector('em').textContent = row.dataset.fail === 'true' ? '✗' : '✓';
      });
      activateEdge('LOOP_A');
      activateEdge('LOOP_B');
    } else {
      activate('N7');
      nodes.N5.classList.add('is-pass');
      criteria.forEach((row) => {
        row.classList.add('is-lit');
        row.querySelector('em').textContent = '✓';
      });
      activateEdge('L5', true);
      if (roundIndex === 3 || roundIndex === 4) {
        view.classList.add(roundIndex === 3 ? 'is-first-pass' : 'is-converged');
        banner.textContent = roundIndex === 3 ? '首次通过 · t=7.5' : '收敛 · 减重 11.5%';
        banner.classList.add('is-visible');
      }
    }
  }

  function tick(timestamp) {
    if (!playing || mode !== 'loop') return;
    if (lastTimestamp !== null) elapsed += timestamp - lastTimestamp;
    lastTimestamp = timestamp;
    if (elapsed >= TOTAL_MS) {
      elapsed = TOTAL_MS;
      ended = true;
      playing = false;
      paused = false;
      render();
      return;
    }
    render();
    rafId = requestAnimationFrame(tick);
  }

  function play() {
    if (playing || ended) return;
    playing = true;
    paused = false;
    lastTimestamp = null;
    document.body.classList.remove('loop-paused');
    cancelAnimationFrame(rafId);
    rafId = requestAnimationFrame(tick);
  }

  function pause() {
    if (!playing) return;
    playing = false;
    paused = true;
    cancelAnimationFrame(rafId);
    document.body.classList.add('loop-paused');
  }

  function reset() {
    cancelAnimationFrame(rafId);
    playing = false;
    paused = false;
    ended = false;
    elapsed = 0;
    lastTimestamp = null;
    renderedRound = -2;
    renderedPhase = '';
    nodes.N5.classList.remove('is-shaking');
    clearDynamic();
    dots.forEach((dot) => dot.classList.remove('is-done', 'is-current'));
    criteria.forEach((row) => { row.querySelector('em').textContent = '·'; });
  }

  function showLoop() {
    setMode('loop');
    if (paused) play();
    else if (!playing && !ended) { reset(); play(); }
  }

  function showWorkbench() {
    pause();
    setMode('workbench');
  }

  tabs.addEventListener('click', (event) => {
    const button = event.target.closest('[data-loop-tab]');
    if (!button) return;
    if (button.dataset.loopTab === 'loop') showLoop();
    else showWorkbench();
  });
  replay.addEventListener('click', () => {
    if (playing) return;
    reset();
    play();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && mode === 'loop') showWorkbench();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && mode === 'loop') pause();
  });
  function fitViewport() {
    view.style.setProperty('--loop-scale', String(Math.min(1, window.innerWidth / 1440)));
  }
  window.addEventListener('resize', fitViewport);
  fitViewport();
  setMode('workbench');
}

initLoopView();
