"""PLATE family: rectangular plate, Z-edge fillets, rows x cols through-hole grid. Units: mm."""

from build123d import (
    Axis,
    BuildPart,
    BuildSketch,
    Circle,
    GridLocations,
    Mode,
    Plane,
    Rectangle,
    extrude,
    fillet,
)

from .base import Family, ParamError

DEFAULTS = dict(w=80, h=60, t=10, hole_d=8, inset=10, rows=2, cols=2, fillet_r=3)

RANGES = {
    "w": (10, 1000),
    "h": (10, 1000),
    "t": (1, 100),
    "hole_d": (0, 100),
    "inset": (1, 500),
    "rows": (1, 10),
    "cols": (1, 10),
    "fillet_r": (0, 500),
}


def _validate(params: dict) -> dict:
    p = {**DEFAULTS, **params}
    for key, (lo, hi) in RANGES.items():
        v = p[key]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
            raise ParamError(key, v, f"[{lo}, {hi}]")
    for key in ("rows", "cols"):
        if int(p[key]) != p[key]:
            raise ParamError(key, p[key], "integer in [1, 10]")
        p[key] = int(p[key])
    r_max = min(p["w"], p["h"]) / 2
    if p["fillet_r"] >= r_max:
        raise ParamError("fillet_r", p["fillet_r"], f"[0, {r_max})")
    if 2 * p["inset"] >= min(p["w"], p["h"]):
        raise ParamError("inset", p["inset"], f"[1, {min(p['w'], p['h']) / 2})")
    if p["hole_d"] > 0:
        if p["inset"] <= p["hole_d"] / 2:
            raise ParamError("inset", p["inset"], f"({p['hole_d'] / 2}, {min(p['w'], p['h']) / 2})")
        for n, span, key in ((p["cols"], p["w"] - 2 * p["inset"], "cols"),
                             (p["rows"], p["h"] - 2 * p["inset"], "rows")):
            if n > 1 and span / (n - 1) <= p["hole_d"]:
                raise ParamError("hole_d", p["hole_d"],
                                 f"[0, {span / (n - 1)}) for {key}={n} (holes must not overlap)")
    return p


def make_plate(w=80, h=60, t=10, hole_d=8, inset=10, rows=2, cols=2, fillet_r=3):
    """Build the plate in ONE BuildPart context: extrude -> fillet Z edges -> subtract holes."""
    p = _validate(dict(w=w, h=h, t=t, hole_d=hole_d, inset=inset,
                       rows=rows, cols=cols, fillet_r=fillet_r))
    with BuildPart() as bp:
        with BuildSketch(Plane.XY):
            Rectangle(p["w"], p["h"])
        extrude(amount=p["t"])
        if p["fillet_r"] > 0:
            fillet(bp.edges().filter_by(Axis.Z), radius=p["fillet_r"])
        if p["hole_d"] > 0:
            dx = (p["w"] - 2 * p["inset"]) / (p["cols"] - 1) if p["cols"] > 1 else 0
            dy = (p["h"] - 2 * p["inset"]) / (p["rows"] - 1) if p["rows"] > 1 else 0
            with BuildSketch(Plane.XY):
                with GridLocations(dx, dy, p["cols"], p["rows"]):
                    Circle(p["hole_d"] / 2)
            extrude(amount=p["t"], mode=Mode.SUBTRACT)
    return bp.part


class PlateFamily(Family):
    name = "PLATE"

    def defaults(self) -> dict:
        return dict(DEFAULTS)

    def validate(self, params: dict) -> dict:
        return _validate(params)

    def build(self, params: dict):
        return make_plate(**self.validate(params))