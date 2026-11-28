"""MechPilot stdio MCP server (SPEC §9 local add-on). Units: mm, N, MPa, kg.

Exposes the frozen Python kernel as MCP tools; commercial-CAD adapters live in
this package only (main product line forbids win32com/ansys imports).
Loads are kernel constants: bracket P=500 N, beam P=100 N; plate has no load
model in the kernel, so plate calls return geometry + export only.
"""

import hashlib
import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from app.criteria import MATERIALS
from app.families.beam import make_cantilever, make_simply_supported
from app.families.bracket import make_l_bracket
from app.families.plate import make_plate
from app.geom.export import export_step
from app.optimize import _full_params, auto_tune, eval_once

from . import ansys_adapter, calculix_adapter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "runs" / "mcp"

FAMILIES = {
    "plate": make_plate,
    "cantilever": make_cantilever,
    "simply_supported": make_simply_supported,
    "bracket": make_l_bracket,
}

mcp = FastMCP("mechpilot")


def _export(solid, family: str, params: dict, material: str) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    canon = json.dumps({"family": family, "params": params, "material": material},
                       sort_keys=True, separators=(",", ":"))
    tag = hashlib.sha256(canon.encode()).hexdigest()[:8]
    path = OUT / f"{family}_{tag}.step"
    export_step(solid, path)
    path.with_suffix(".json").write_text(
        json.dumps({"family": family, "params": params, "material": material}),
        encoding="utf-8")
    return str(path)


@mcp.tool()
def mechpilot_design(family: str, params: dict, material: str = "Q235",
                     criteria: dict | None = None, tune: bool = False,
                     bounds: dict | None = None, max_iter: int = 6) -> dict:
    """Model a part, judge it against criteria, optionally auto-tune, export STEP.

    family: plate | cantilever | simply_supported | bracket.
    params: geometry in mm (missing keys take kernel defaults).
    criteria: {n_req, ratio_req, mass_target}; loads are kernel constants
    (bracket 500 N, beam 100 N) and cannot be overridden here.
    tune: run greedy auto_tune over bounds (design vars only: t/fillet_r/b/h).
    plate: geometry + STEP export only, verdicts=None (no load model in kernel).
    """
    if family not in FAMILIES:
        raise ValueError(f"unknown family {family!r}; allowed {sorted(FAMILIES)}")
    fn = FAMILIES[family]
    full = _full_params(fn, params)
    if tune and family == "plate":
        raise ValueError("plate has no load model; tune unsupported")
    if tune:
        hist = auto_tune(fn, params, bounds or {}, material, criteria, max_iter=max_iter)
        full = hist[-1]["params"]
    else:
        hist = None
    if family == "plate":
        solid = fn(**full)
        mass = float(solid.volume) * MATERIALS[material]["rho"] * 1e-9
        step = _export(solid, family, full, material)
        return {
            "family": family, "params": full, "material": material,
            "volume_mm3": float(solid.volume), "mass_kg": mass,
            "sigma_max_MPa": None, "delta_mm": None,
            "verdicts": None, "all_pass": None, "history": None,
            "step_path": step,
            "note": "plate has no load model in kernel; geometry + export only",
        }
    solid, meta = fn(**full, material=material)
    step = _export(solid, family, full, material)
    result = eval_once(fn, full, material, criteria)
    return {
        "family": family,
        "params": full,
        "material": material,
        "volume_mm3": result["volume_mm3"],
        "mass_kg": result["mass_kg"],
        "sigma_max_MPa": result["sigma_max"],
        "delta_mm": result["delta"],
        "verdicts": [list(v) for v in result["verdicts"]] or None,
        "all_pass": result["all_pass"] if family != "plate" else None,
        "history": hist,
        "step_path": step,
    }


@mcp.tool()
def ansys_verify(step_path: str, load_N: float = 500.0) -> dict:
    """Cross-check a STEP with local Ansys Mechanical and return the deviation
    vs the kernel analytic model. Requires Mechanical/MAPDL installed; returns
    an honest component_missing status otherwise (never a fabricated PASS)."""
    return ansys_adapter.verify(Path(step_path), load_N)


@mcp.tool()
def calculix_verify(step_path: str, load_N: float = 500.0) -> dict:
    """Cross-check a STEP with local Gmsh + CalculiX and return the tip
    deflection deviation against kernel beam theory. Stress is a declared
    reference row; missing components return an honest status."""
    return calculix_adapter.verify(Path(step_path), load_N)


if __name__ == "__main__":
    mcp.run(transport="stdio")