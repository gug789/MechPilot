"""Greedy parameter-tuning loop. ALL verdicts inside the loop use analytic.py
(no FEM); FEM cross-validation is run once on the final design by the caller.
Units: mm, N, MPa, kg.

Parameter classes (P6.1):
- DESIGN_VARS: dimensions the optimizer MAY change — t (thickness), fillet_r,
  and b/h (beam cross-section dims, the beam analogue of thickness).
- FIXED_VARS: customer inputs the optimizer MUST NOT touch — H, W, L_base, L
  (span), plate outline w, hole_d/inset/rows/cols (hole size & layout), and the
  load P (a module constant, never a tuning parameter). design_bounds may only
  contain DESIGN_VARS keys; anything else raises ValueError at entry. After
  every round, all FIXED_VARS values are asserted exactly equal (no tolerance)
  to base_params; any drift raises AssertionError.

Load cases (documented, fixed):
- make_l_bracket: vertical plate as a cantilever of length H, section W x t,
  tip load P=500 N (SPEC §10 demo load). Base plate loading is NOT modeled;
  see the KNOWN_LIMITATION entry in selftest P6.
- make_cantilever / make_simply_supported: P=100 N (P3/P4 baseline).
- params may carry an optional "P" [N] to override the case load (orchestrator
  use); it is popped before the family call and never tuned (FIXED_VARS).
"""

import inspect

from .criteria import MATERIALS, mass_check, stiffness_check, strength_check
from .families.base import ParamError
from .fem.analytic import (
    cantilever_max_stress,
    cantilever_tip_deflection,
    rect_inertia,
    simply_supported_max_stress,
    simply_supported_mid_deflection,
)

P_BRACKET = 500.0
P_BEAM = 100.0

DESIGN_VARS = {"t", "fillet_r", "b", "h"}
FIXED_VARS = {"H", "W", "L_base", "L", "w", "hole_d", "inset", "rows", "cols", "P"}

# which dimension to grow when a check fails, per family (first in-bounds wins)
SENSITIVE = {
    "make_l_bracket": {"strength": ["t"], "stiffness": ["t"], "mass": ["t"]},
    "make_cantilever": {"strength": ["h", "b"], "stiffness": ["h", "b"], "mass": ["h", "b"]},
    "make_simply_supported": {"strength": ["h", "b"], "stiffness": ["h", "b"], "mass": ["h", "b"]},
}


def _full_params(family_fn, params):
    defaults = {k: v.default for k, v in inspect.signature(family_fn).parameters.items()
                if v.default is not inspect.Parameter.empty and k != "material"}
    return {**defaults, **params}


def _load_model(family_fn, p, E_MPa, P=None):
    name = family_fn.__name__
    if name == "make_l_bracket":
        Pb = P_BRACKET if P is None else P
        I = rect_inertia(p["W"], p["t"])
        return (cantilever_max_stress(Pb, p["H"], p["W"], p["t"]),
                cantilever_tip_deflection(Pb, p["H"], E_MPa, I), p["H"])
    if name == "make_cantilever":
        Pb = P_BEAM if P is None else P
        I = rect_inertia(p["b"], p["h"])
        return (cantilever_max_stress(Pb, p["L"], p["b"], p["h"]),
                cantilever_tip_deflection(Pb, p["L"], E_MPa, I), p["L"])
    if name == "make_simply_supported":
        Pb = P_BEAM if P is None else P
        I = rect_inertia(p["b"], p["h"])
        return (simply_supported_max_stress(Pb, p["L"], p["b"], p["h"]),
                simply_supported_mid_deflection(Pb, p["L"], E_MPa, I), p["L"])
    raise ValueError(f"no analytic load model for family {name}")


def eval_once(family_fn, params, material, criteria_spec=None):
    """Build the part and judge it analytically. Returns dict with solid_ok,
    volume_mm3, mass_kg, sigma_max [MPa], delta [mm], verdicts [(name, ok, value, limit)],
    all_pass. ParamError -> solid_ok=False, all_pass=False."""
    spec = criteria_spec or {}
    p = _full_params(family_fn, params)
    load_P = p.pop("P", None)
    try:
        solid, meta = family_fn(**p, material=material)
    except ParamError:
        return {"solid_ok": False, "volume_mm3": 0.0, "mass_kg": float("inf"),
                "sigma_max": float("inf"), "delta": float("inf"),
                "verdicts": [], "all_pass": False}
    solid_ok = len(solid.solids()) == 1
    sigma, delta, Lc = _load_model(family_fn, p, meta["E_MPa"], load_P)
    ok_s, n, n_lim, _ = strength_check(sigma, meta["sy_MPa"], spec.get("n_req", 1.5))
    ok_d, d_val, d_lim, _ = stiffness_check(delta, Lc, spec.get("ratio_req", 250.0))
    verdicts = [("strength", ok_s, n, n_lim), ("stiffness", ok_d, d_val, d_lim)]
    if "mass_target" in spec:
        ok_m, m_val, m_lim, _ = mass_check(meta["mass_kg"], spec["mass_target"])
        verdicts.append(("mass", ok_m, m_val, m_lim))
    return {"solid_ok": solid_ok, "volume_mm3": float(solid.volume),
            "mass_kg": meta.get("mass_kg", float(solid.volume) * MATERIALS[material]["rho"] * 1e-9),
            "sigma_max": sigma, "delta": delta,
            "verdicts": verdicts, "all_pass": solid_ok and all(v[1] for v in verdicts)}


def _severity(name, value, limit):
    """FAIL-side severity, comparable across checks: >1 means failing, larger = worse."""
    if name == "strength":
        return limit / value if value > 0 else float("inf")
    return value / limit if limit > 0 else float("inf")


def _assert_fixed_unchanged(family_fn, base_params, params):
    base_full = _full_params(family_fn, base_params)
    cur_full = _full_params(family_fn, params)
    bad = [(k, base_full[k], cur_full.get(k)) for k in sorted(FIXED_VARS)
           if k in base_full and cur_full.get(k) != base_full[k]]
    if bad:
        raise AssertionError(f"FIXED_VARS changed (base -> current): {bad}")


def auto_tune(family_fn, base_params, design_bounds, material, criteria_spec, max_iter=6, strategy="greedy"):
    """Greedy tuning, one dimension per round, step = 10% of the dim's bound range,
    doubled after two consecutive rounds in the same direction on the same dim.

    design_bounds may only contain DESIGN_VARS keys (t, fillet_r, b, h); any
    other key (e.g. the customer-fixed L_base/H/W) raises ValueError listing
    the illegal keys. FIXED_VARS are asserted exactly equal to base_params
    after every round (see _assert_fixed_unchanged).

    Phase 1 (any FAIL): grow the sensitive dimension of the most severe failing
    check (severity = FAIL-side distance, see _severity); a mass FAIL shrinks
    instead (direction -1, SPEC §6 rollback rule).
    Phase 2 (all PASS): shrink the LEAST SENSITIVE dimension — sensitivity is
    |change in max FAIL-side severity| after a trial shrink; the feasible trial
    with the smallest response wins (ties: lowest mass). Stop when no shrink
    keeps all_pass (a criterion hit its limit) or iterations run out.
    Convergence: all PASS with no further mass reduction, bound hit while
    failing, or max_iter rounds. Returns history list of
    {iter, params, mass_kg, all_pass, verdicts, action}.
    """
    if strategy != "greedy":
        raise ValueError(f"unknown strategy {strategy!r}, only 'greedy' is implemented")
    illegal = sorted(set(design_bounds) - DESIGN_VARS)
    if illegal:
        raise ValueError(f"design_bounds contains non-design keys {illegal}; "
                         f"allowed DESIGN_VARS={sorted(DESIGN_VARS)}, "
                         f"FIXED_VARS={sorted(FIXED_VARS)} must not be tuned")
    params = dict(base_params)
    _assert_fixed_unchanged(family_fn, base_params, params)
    res = eval_once(family_fn, params, material, criteria_spec)
    history = [{"iter": 0, "params": dict(params), "mass_kg": res["mass_kg"],
                "all_pass": res["all_pass"], "verdicts": res["verdicts"], "action": "initial eval"}]
    prev_dim, prev_dir, streak = None, 0, 0
    for it in range(1, max_iter + 1):
        if res["all_pass"]:
            sev_before = max(_severity(v[0], v[2], v[3]) for v in res["verdicts"])
            best = None
            for dim, (lo, hi) in design_bounds.items():
                trial = max(lo, min(hi, params[dim] - 0.1 * (hi - lo)))
                if trial == params[dim]:
                    continue
                tp = {**params, dim: trial}
                tr = eval_once(family_fn, tp, material, criteria_spec)
                if not tr["all_pass"]:
                    continue
                sens = abs(max(_severity(v[0], v[2], v[3]) for v in tr["verdicts"]) - sev_before)
                if best is None or (sens, tr["mass_kg"]) < (best[3], best[2]["mass_kg"]):
                    best = (dim, tp, tr, sens)
            if best is None:
                history[-1]["action"] += "; converged (no further mass reduction)"
                break
            dim, params, res, _ = best
            action = f"shrink {dim} to {params[dim]:.3g} (least sensitive, mass down)"
            prev_dim, prev_dir, streak = None, 0, 0
        else:
            failing = [v for v in res["verdicts"] if not v[1]]
            if not failing:
                history[-1]["action"] += "; solid_ok=False with no verdicts, infeasible"
                break
            worst = max(failing, key=lambda v: _severity(v[0], v[2], v[3]))
            dims = SENSITIVE[family_fn.__name__][worst[0]]
            dim = next((d for d in dims if d in design_bounds), None)
            if dim is None:
                history[-1]["action"] += f"; no tunable dim for {worst[0]}, infeasible"
                break
            lo, hi = design_bounds[dim]
            direction = -1 if worst[0] == "mass" else 1
            step = 0.1 * (hi - lo)
            if dim == prev_dim and direction == prev_dir:
                streak += 1
                if streak >= 2:
                    step *= 2
            else:
                streak = 1
            new = max(lo, min(hi, params[dim] + direction * step))
            if new == params[dim]:
                history[-1]["action"] += f"; {dim} at bound {hi}, infeasible"
                break
            params = {**params, dim: new}
            res = eval_once(family_fn, params, material, criteria_spec)
            action = (f"grow {dim} to {new:.3g} for {worst[0]} "
                      f"(severity {_severity(worst[0], worst[2], worst[3]):.3g}, step {step:.3g})")
            prev_dim, prev_dir = dim, direction
        _assert_fixed_unchanged(family_fn, base_params, params)
        history.append({"iter": it, "params": dict(params), "mass_kg": res["mass_kg"],
                        "all_pass": res["all_pass"], "verdicts": res["verdicts"], "action": action})
    return history