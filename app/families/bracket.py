"""BRACKET family: L-bracket, vertical plate (XZ) + base plate (XY), true fused union
with an inner fillet along the corner. Units: mm, N, MPa; mass in kg."""

from build123d import Align, Axis, Box, BuildPart, fillet

from ..criteria import MATERIALS
from ..fem.analytic import rect_inertia
from .base import ParamError

DEFAULTS = dict(H=80, W=60, t=8, L_base=100, fillet_r=5, material="Q235")

RANGES = {
    "H": (10, 1000),
    "W": (10, 1000),
    "t": (2, 100),
    "L_base": (10, 1000),
    "fillet_r": (0, 500),
}


def _validate(params):
    p = {**DEFAULTS, **params}
    for key, (lo, hi) in RANGES.items():
        v = p[key]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
            raise ParamError(key, v, f"[{lo}, {hi}]")
    r_cap = min(p["t"], p["L_base"]) - 0.5
    if p["fillet_r"] >= r_cap:
        raise ParamError("fillet_r", p["fillet_r"], f"[0, {r_cap})")
    for key, room in (("H", p["H"] - p["t"]), ("L_base", p["L_base"] - p["t"])):
        if p["fillet_r"] >= room:
            raise ParamError("fillet_r", p["fillet_r"], f"[0, {room}) to fit inside {key}")
    if p["material"] not in MATERIALS:
        raise ParamError("material", p["material"], sorted(MATERIALS))
    return p


def make_l_bracket(H=80, W=60, t=8, L_base=100, fillet_r=5, material="Q235"):
    """L-bracket: vertical plate X[0,W] Y[0,t] Z[0,H], base plate X[0,W] Y[0,L_base] Z[0,t].

    The two boxes are fused in one BuildPart (Mode.ADD), then the concave corner
    edge at (Y=t, Z=t) along X is filleted, adding material. Returns (solid, meta).
    I_min [mm^4]: weak-axis inertia of the thinner plate section, W*t^3/12.
    """
    p = _validate(dict(H=H, W=W, t=t, L_base=L_base, fillet_r=fillet_r, material=material))
    with BuildPart() as bp:
        Box(p["W"], p["t"], p["H"], align=(Align.MIN, Align.MIN, Align.MIN))
        Box(p["W"], p["L_base"], p["t"], align=(Align.MIN, Align.MIN, Align.MIN))
        if p["fillet_r"] > 0:
            inner = (bp.edges().filter_by(Axis.X)
                     .filter_by_position(Axis.Y, p["t"] - 1e-6, p["t"] + 1e-6)
                     .filter_by_position(Axis.Z, p["t"] - 1e-6, p["t"] + 1e-6))
            fillet(inner, radius=p["fillet_r"])
    part = bp.part
    mat = MATERIALS[p["material"]]
    bb = part.bounding_box()
    vol = float(part.volume)
    meta = {
        "volume_mm3": vol,
        "bbox": [float(bb.size.X), float(bb.size.Y), float(bb.size.Z)],
        "mass_kg": vol * mat["rho"] * 1e-9,
        "material": p["material"],
        "E_MPa": mat["E"],
        "sy_MPa": mat["sy"],
        "I_min": rect_inertia(p["W"], p["t"]),
    }
    return part, meta