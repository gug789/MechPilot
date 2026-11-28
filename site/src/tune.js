// Precomputed 5-round greedy-tune playback from the Python kernel (P6 base:
// H80 W60 L_base100 fillet_r2 Q235, t-only design var). mass = analytic bracket
// mass at each round t; m_all = min(limit/actual over criteria), recomputed from
// kernel verdicts (matches the P8 card table to +/-0.0001 rounding).
export const BASE = { H: 80, W: 60, t: 3, L_base: 100, fillet_r: 2 };
export const ROUNDS = [
  { iter: 0, t: 3.0, mass: 0.250505310, pass: false, m_all: 0.1043 },
  { iter: 1, t: 3.9, mass: 0.323882400, pass: false, m_all: 0.2291 },
  { iter: 2, t: 5.7, mass: 0.468347520, pass: false, m_all: 0.7152 },
  { iter: 3, t: 7.5, mass: 0.609760560, pass: true, m_all: 1.6296 },
  { iter: 4, t: 6.6, mass: 0.539435550, pass: true, m_all: 1.1104 },
];
export const ROUND_MS = 600;

const ease = (k) => (k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2);

// Re-entrant: start() always replays from iter 0; concurrent starts are ignored
// (the caller also disables the button while playing).
export function createPlayer(cb) {
  let raf = 0;
  let playing = false;

  function start(fromT) {
    if (playing) return;
    playing = true;
    cancelAnimationFrame(raf);
    cb.onStart();
    const state = { family: 'bracket', material: 'Q235', params: { ...BASE } };
    const t0 = performance.now();
    let idx = 0;
    let prevT = fromT;

    function frame(now) {
      const k = Math.min(1, (now - t0 - idx * ROUND_MS) / ROUND_MS);
      const r = ROUNDS[idx];
      state.params.t = prevT + (r.t - prevT) * ease(k);
      cb.onFrame(state, r, idx);
      if (k >= 1) {
        cb.onRound(r, idx);
        idx += 1;
        if (idx >= ROUNDS.length) {
          playing = false;
          cb.onEnd();
          return;
        }
        prevT = r.t;
      }
      raf = requestAnimationFrame(frame);
    }
    raf = requestAnimationFrame(frame);
  }

  return { start, isPlaying: () => playing };
}