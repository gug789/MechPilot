"""Pass/fail criteria. A failed check is FAIL with the delta printed; no softening markers."""

import math

# Material library unified with the web panel (P7.3): E/sy in MPa, rho in kg/m^3
MATERIALS = {
    "Q235":    dict(E=206000.0, nu=0.3,  rho=7850, sy=235.0),
    "Q345":    dict(E=206000.0, nu=0.3,  rho=7850, sy=345.0),
    "6061-T6": dict(E=68900.0,  nu=0.33, rho=2700, sy=276.0),
}


def l2_pass(l2: dict, expected_holes: int):
    failures = []
    if l2["watertight"] is not True:
        failures.append("watertight=False, expect True")
    if l2["genus_mesh"] != l2["holes_by_cylinder"]:
        failures.append(f"genus_mesh={l2['genus_mesh']} != holes_by_cylinder={l2['holes_by_cylinder']} "
                        f"(diff {l2['genus_mesh'] - l2['holes_by_cylinder']:+d})")
    if l2["genus_mesh"] != expected_holes:
        failures.append(f"genus_mesh={l2['genus_mesh']} != expected holes={expected_holes} "
                        f"(diff {l2['genus_mesh'] - expected_holes:+d})")
    return not failures, failures

def strength_check(sigma_vm_max, sy, n_req=1.5):
    """Static strength: n = sy / sigma_vm_max >= n_req.

    Input: sigma_vm_max [MPa], sy [MPa]. Returns (ok, n, n_req, label).
    Source: SPEC §5; von Mises yield criterion (ductile metals).
    Applies: linear-elastic static stress peak, ductile material.
    Limits: no fatigue, no stress-concentration fatigue notch factor, no
    plasticity; sigma_vm_max <= 0 is treated as n = +inf (unstressed).
    """
    n = math.inf if sigma_vm_max <= 0 else sy / sigma_vm_max
    return n >= n_req, float(n), float(n_req), f"strength n={n:.4g} vs {n_req}"


def stiffness_check(delta, L, ratio_req=250.0):
    """Serviceability: delta <= L / ratio_req (i.e. delta/L <= 1/250).

    Input: delta [mm], L [mm]. Returns (ok, delta, L/ratio_req, label).
    Source: SPEC §5 deflection limit L/250 (common steel serviceability rule).
    Applies: max absolute deflection under service load.
    Limits: span-based rule of thumb only; no vibration or crack-width check.
    """
    limit = L / ratio_req
    return delta <= limit, float(delta), float(limit), f"stiffness delta={delta:.4g} <= L/{ratio_req:g}={limit:.4g}"


def buckling_check(P_crit, P_applied, n_req=2.0):
    """Buckling safety: n = P_crit / P_applied >= n_req.

    Input: P_crit [N], P_applied [N]. Returns (ok, n, n_req, label).
    Source: SPEC §5 safety-factor format; Euler critical load, see
    euler_buckling_cantilever. Applies: elastic slender compression members.
    Limits: P_applied <= 0 treated as n = +inf; no inelastic buckling,
    no local plate buckling, no imperfection sensitivity.
    """
    n = math.inf if P_applied <= 0 else P_crit / P_applied
    return n >= n_req, float(n), float(n_req), f"buckling n={n:.4g} vs {n_req}"


def resonance_check(f1, f_excite, margin=0.15):
    """Frequency separation: f1 outside the +/-margin band around f_excite.

    Input: f1 [Hz], f_excite [Hz]. Returns (ok, f1/f_excite, 1+margin, label).
    Source: SPEC §5 avoidance rule; standard +/-15% separation practice
    (f1 >= 2*f_excite also passes, being outside the band).
    Applies: first natural frequency vs a single dominant excitation frequency.
    Limits: single-DOF screening only; no damping, no multi-harmonic or
    broadband excitation, no mode-shape participation check.
    """
    ratio = f1 / f_excite
    ok = ratio < 1 - margin or ratio > 1 + margin
    return ok, float(ratio), float(1 + margin), f"resonance f1/f_exc={ratio:.4g} outside 1+/-{margin}"


def mass_check(mass, mass_target):
    """Mass budget: mass <= mass_target.

    Input: mass [kg], mass_target [kg]. Returns (ok, mass, mass_target, label).
    Source: SPEC §5 (target given by the requirement).
    Applies: total part mass from volume * density.
    Limits: density is nominal; no coating, fasteners, or tolerance allowance.
    """
    return mass <= mass_target, float(mass), float(mass_target), f"mass {mass:.4g} <= {mass_target:.4g} kg"


def euler_buckling_cantilever(E, I, L, K=2.0):
    """Euler critical load of a fixed-free (cantilever) column: P_crit = pi^2*E*I/(K*L)^2.

    Input: E [MPa], I [mm^4], L [mm], K [-] effective-length factor (2.0 for
    fixed-free). Output: P_crit [N].
    Source: Euler (1744); K=2 per fixed-free end conditions (SPEC §5 format).
    Applies: ideal straight, centrically loaded, linear-elastic slender column.
    Limits: overestimates capacity for short/intermediate columns (inelastic
    buckling), ignores load eccentricity, initial curvature, and residual stress.
    """
    return math.pi**2 * E * I / (K * L) ** 2


def known_limitation(cond, reason, evidence, mitigation):
    """Register a known limitation; returns "FAIL" if cond else "WARN".

    cond: True when the limitation invalidates the verdict (FAIL), False when
    it is documented but non-blocking (WARN). reason/evidence/mitigation must
    ALL be non-empty strings; any empty one raises ValueError. This gate keeps
    the mechanism from becoming a fig leaf: no limitation without a stated
    reason, numerical evidence, and a mitigation path.
    """
    for name, s in (("reason", reason), ("evidence", evidence), ("mitigation", mitigation)):
        if not isinstance(s, str) or not s.strip():
            raise ValueError(f"known_limitation: {name} must be a non-empty string")
    return "FAIL" if cond else "WARN"
