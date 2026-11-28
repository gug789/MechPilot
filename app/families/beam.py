"""BEAM family: pure rectangular cross-section beams along +X, left end at X=0. Units: mm, N."""

from build123d import Align, Box

from ..criteria import MATERIALS
from ..fem.analytic import rect_inertia, rect_section_modulus
from .base import ParamError


def _validate(L, b, h, material):
    for name, v in (("L", L), ("b", b), ("h", h)):
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not 1 <= v <= 10000:
            raise ParamError(name, v, "[1, 10000]")
    if material not in MATERIALS:
        raise ParamError("material", material, sorted(MATERIALS))


def _make_beam(L, b, h, material):
    _validate(L, b, h, material)
    solid = Box(L, b, h, align=(Align.MIN, Align.CENTER, Align.CENTER))
    meta = {
        "L": L, "b": b, "h": h,
        "material": material,
        "E_MPa": MATERIALS[material]["E"],
        "sy_MPa": MATERIALS[material]["sy"],
        "I": rect_inertia(b, h),
        "W": rect_section_modulus(b, h),
    }
    return solid, meta


def make_cantilever(L=200, b=20, h=10, material="Q235"):
    """Cantilever beam: length L along +X, section b(Y) x h(Z), fixed end at X=0.

    Returns (solid, meta); meta carries I [mm^4] and W [mm^3].
    """
    return _make_beam(L, b, h, material)


def make_simply_supported(L=300, b=20, h=10, material="Q235"):
    """Simply supported beam: same geometry as the cantilever, supports at X=0 and X=L.

    Returns (solid, meta); meta carries I [mm^4] and W [mm^3].
    """
    return _make_beam(L, b, h, material)