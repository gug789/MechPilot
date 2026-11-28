"""Closed-loop orchestrator v1.

Stages: parse -> model+L1/L2/L3 gates -> judge (analytic criteria, auto_tune
repair) -> regate (rebuild + re-validate the FINAL tuned solid) -> simulate
(self Hex8 FEM cross gate) -> export package -> optional desktop legs
(legs=True): SW COM verify+SLDPRT(+drawing), AutoCAD DXF<->DWG roundtrip,
Ansys gated re-verify, CalculiX/Gmsh open-source re-verify. Missing components
are SKIPPED_DECLARED with WARN limitations; a real leg failure sets status LEG_FAIL.
Bounded self-heal: geometry ParamError -> halve fillet (at most 2 repairs);
criteria FAIL -> auto_tune (max_iter rounds); FEM deviation >5% -> refine mesh
once; SW COM error -> retry at most 3 sessions; anything still failing is
reported FAIL with the measured gap, never softened.
Plate has no kernel load model: judge/simulate are SKIPPED_DECLARED and the
package status is GEOMETRY_ONLY_DECLARED, not PASS.
Evidence: runs/loop_<tag>/loop_log.jsonl (one line per stage attempt) and
manifest.json (sha256 of every artifact + params + verdicts + limitations).
Units: mm, N, MPa, kg.
"""

import hashlib
import inspect
import json
import time
from pathlib import Path

import trimesh

from app.criteria import MATERIALS, known_limitation
from app.families.base import ParamError
from app.families.beam import make_cantilever, make_simply_supported
from app.families.bracket import make_l_bracket
from app.families.plate import DEFAULTS as PLATE_DEFAULTS, make_plate
from app.fem.analytic import cantilever_tip_deflection, rect_inertia
from app.fem.hex8 import solve_cantilever, tip_deflection
from app.fem.mesh import mesh_box
from app.geom.export import export_dxf, export_step, export_stl
from app.geom.validate import L1_scalar, L2_topology, L3_sample
from app.optimize import auto_tune, eval_once

from . import nl

FAMILIES = {"plate": make_plate, "bracket": make_l_bracket,
            "cantilever": make_cantilever, "simply_supported": make_simply_supported}
DEFAULT_BOUNDS = {"bracket": {"t": (3.0, 12.0)},
                  "cantilever": {"h": (5.0, 40.0), "b": (10.0, 60.0)},
                  "simply_supported": {"h": (5.0, 40.0), "b": (10.0, 60.0)}}
JUDGEABLE = {"bracket", "cantilever", "simply_supported"}
FEM_CROSS = {"bracket", "cantilever"}


def _defaults(fn):
    if fn is make_plate:
        return dict(PLATE_DEFAULTS)
    return {k: v.default for k, v in inspect.signature(fn).parameters.items()
            if v.default is not inspect.Parameter.empty and k != "material"}


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _declare(reason, evidence, mitigation):
    return {"level": known_limitation(False, reason, evidence, mitigation),
            "reason": reason, "evidence": evidence, "mitigation": mitigation}


def run(text=None, parsed=None, tag=None, bounds=None, max_iter=6, legs=True):
    tag = tag or time.strftime("%Y%m%d_%H%M%S")
    out = Path("runs") / f"loop_{tag}"
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "loop_log.jsonl"
    log_path.write_text("", encoding="utf-8")
    stages, limitations = [], []

    def rec(stage, attempt, status, detail, action=""):
        e = {"ts": round(time.time(), 3), "stage": stage, "attempt": attempt,
             "status": status, "detail": detail, "action": action}
        stages.append(e)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")

    res = {"tag": tag, "dir": str(out), "status": "FAIL",
           "stages": stages, "limitations": limitations}

    def finish(status):
        res["status"] = status
        return res

    p = parsed if parsed is not None else nl.parse(text or "")
    family = p["family"]
    if family is None:
        rec("parse", 1, "FAIL", "; ".join(p["notes"]) or "no family keyword")
        return finish("FAIL")
    fn = FAMILIES[family]
    p = nl.with_inferred(p, _defaults(fn))
    rec("parse", 1, "PASS",
        f"family={family} params={p['params']} material={p['material']} "
        f"load_N={p['load_N']} inferred={p['inferred']}")
    params, material = dict(p["params"]), p["material"]

    solid = None
    for attempt in (1, 2, 3):
        try:
            if family == "plate":
                solid = make_plate(**params)
            else:
                solid, _ = fn(**params, material=material)
            break
        except ParamError as e:
            cur_fillet = params.get("fillet_r", _defaults(fn).get("fillet_r", 0))
            if attempt < 3 and "fillet_r" in str(e) and cur_fillet > 0:
                params["fillet_r"] = cur_fillet / 2
                rec("model", attempt, "REPAIR", str(e),
                    f"halve fillet_r {cur_fillet} -> {params['fillet_r']}")
                continue
            rec("model", attempt, "FAIL", str(e))
            return finish("FAIL")
    full = {**_defaults(fn), **params}
    stl = out / "part.stl"
    export_stl(solid, stl)
    mesh = trimesh.load(stl, force="mesh")
    l1, l2, l3 = L1_scalar(solid), L2_topology(solid, mesh), L3_sample(solid, mesh)
    holes = full["rows"] * full["cols"] if family == "plate" and full["hole_d"] > 0 else 0
    bad = []
    if l1["solids"] != 1 or l1["volume_mm3"] <= 0:
        bad.append(f"L1 solids={l1['solids']} vol={l1['volume_mm3']}")
    if l2["genus_mesh"] != holes or l2["holes_by_cylinder"] != holes or not l2["watertight"]:
        bad.append(f"L2 genus={l2['genus_mesh']} holes={l2['holes_by_cylinder']} watertight={l2['watertight']}")
    if l3["mismatch_rate"] >= 0.001:
        bad.append(f"L3 mismatch={l3['mismatch_rate'] * 100:.3f}%")
    if bad:
        rec("model", 1, "FAIL", "; ".join(bad))
        return finish("FAIL")
    rec("model", attempt, "PASS",
        f"vol={l1['volume_mm3']:.2f} solids=1 genus={l2['genus_mesh']} "
        f"mismatch={l3['mismatch_rate'] * 100:.3f}%")

    spec = {"n_req": p["criteria_raw"].get("n_req", 1.5)}
    Lc = full["H"] if family == "bracket" else full.get("L")
    if "delta_max_mm" in p["criteria_raw"] and Lc:
        spec["ratio_req"] = Lc / p["criteria_raw"]["delta_max_mm"]
    else:
        spec["ratio_req"] = 250.0
    if "mass_target" in p["criteria_raw"]:
        spec["mass_target"] = p["criteria_raw"]["mass_target"]
    load = p["load_N"]
    judge_params = {**params, "P": load} if load is not None else dict(params)

    verdicts, history = None, []
    if family not in JUDGEABLE:
        limitations.append(_declare(
            "plate has no analytic load model in kernel",
            "app.optimize._load_model raises for make_plate",
            "geometry + export only; load/deflection requests recorded but unjudged"))
        rec("judge", 1, "SKIPPED_DECLARED",
            f"plate load model absent; requested load_N={load} criteria={p['criteria_raw']} unjudged")
    else:
        r = eval_once(fn, judge_params, material, spec)
        if not r["all_pass"]:
            history = auto_tune(fn, judge_params, bounds or DEFAULT_BOUNDS[family],
                                material, spec, max_iter=max_iter)
            judge_params = dict(history[-1]["params"])
            params = {k: v for k, v in judge_params.items() if k != "P"}
            r = eval_once(fn, judge_params, material, spec)
            rec("judge", len(history), "PASS" if r["all_pass"] else "FAIL",
                f"iters={len(history) - 1} mass {history[0]['mass_kg']:.4f} -> {r['mass_kg']:.4f} kg "
                f"verdicts={[(v[0], round(v[2], 4), v[1]) for v in r['verdicts']]}",
                "auto_tune" if r["all_pass"] else "auto_tune exhausted, still FAIL")
        else:
            rec("judge", 1, "PASS",
                f"mass={r['mass_kg']:.4f} kg verdicts={[(v[0], round(v[2], 4), v[1]) for v in r['verdicts']]}")
        verdicts = r["verdicts"]
        if not r["all_pass"]:
            res["verdicts"] = verdicts
            return finish("FAIL")

    fem = None
    full = {**_defaults(fn), **params}
    if history:
        if family == "plate":
            solid = make_plate(**params)
        else:
            solid, _ = fn(**params, material=material)
        export_stl(solid, stl)
        mesh = trimesh.load(stl, force="mesh")
        l1, l2, l3 = L1_scalar(solid), L2_topology(solid, mesh), L3_sample(solid, mesh)
        bad = []
        if l1["solids"] != 1 or l1["volume_mm3"] <= 0:
            bad.append(f"L1 solids={l1['solids']} vol={l1['volume_mm3']}")
        if l2["genus_mesh"] != holes or l2["holes_by_cylinder"] != holes or not l2["watertight"]:
            bad.append(f"L2 genus={l2['genus_mesh']} holes={l2['holes_by_cylinder']}")
        if l3["mismatch_rate"] >= 0.001:
            bad.append(f"L3 mismatch={l3['mismatch_rate'] * 100:.3f}%")
        if bad:
            rec("regate", 1, "FAIL", "; ".join(bad))
            return finish("FAIL")
        rec("regate", 1, "PASS",
            f"final design re-gated: vol={l1['volume_mm3']:.2f} genus={l2['genus_mesh']} "
            f"mismatch={l3['mismatch_rate'] * 100:.3f}%")
    if family in FEM_CROSS:
        E = MATERIALS[material]["E"]
        nu = MATERIALS[material]["nu"]
        P = load if load is not None else (500.0 if family == "bracket" else 100.0)
        L = full["H"] if family == "bracket" else full["L"]
        b_spec = 20.0 if family == "bracket" else full["b"]
        h_spec = full["t"] if family == "bracket" else full["h"]
        specimen, _ = make_cantilever(L=L, b=b_spec, h=h_spec)
        I = rect_inertia(b_spec, h_spec)
        ana = cantilever_tip_deflection(P, L, E, I)
        nx, ny, nz = max(8, round(L / 1.25)), max(4, round(b_spec / 1.25)), 6
        for attempt in (1, 2):
            nodes, elems, _ = mesh_box(specimen, nx, ny, nz)
            d = tip_deflection(solve_cantilever(nodes, elems, E, nu, P), nodes)
            dev = abs(d - ana) / ana
            if dev <= 0.05:
                break
            if attempt == 1:
                rec("simulate", attempt, "REPAIR",
                    f"dev={dev * 100:.3f}% > 5% (delta_fem={d:.6f} ana={ana:.6f})",
                    f"refine mesh {nx}x{ny}x{nz} -> {2 * nx}x{2 * ny}x{2 * nz}")
                nx, ny, nz = 2 * nx, 2 * ny, 2 * nz
                continue
            rec("simulate", attempt, "FAIL",
                f"dev={dev * 100:.3f}% > 5% after refine (delta_fem={d:.6f} ana={ana:.6f})")
            res["fem"] = {"delta_fem": d, "delta_ana": ana, "dev": dev}
            return finish("FAIL")
        fem = {"delta_fem": d, "delta_ana": ana, "dev": dev, "mesh": [nx, ny, nz], "P_N": P}
        rec("simulate", attempt, "PASS",
            f"delta_fem={d:.6f} ana={ana:.6f} dev={dev * 100:.3f}% mesh={nx}x{ny}x{nz}")
        if family == "bracket" and full["W"] / full["t"] > 5:
            limitations.append(_declare(
                "wide vertical plate b/t>5: beam model conservative 3-10%",
                f"W/t={full['W'] / full['t']:.2f}; narrow-specimen cross dev={dev * 100:.3f}%",
                "gate on narrow specimen; wide-plate deviation declared, not hidden"))
    else:
        rec("simulate", 1, "SKIPPED_DECLARED",
            f"{family}: no verified FEM cross in v1 (SS standard tier 5.705%>5% known; plate no load model)")
        limitations.append(_declare(
            f"{family} FEM cross not verified in v1",
            "app.selftest P5 FEM simply-supported FAIL 5.705% at 80x8x4",
            "criteria judged analytically; FEM leg attaches in S4"))

    files = {}
    for name, fn_exp in (("part.step", export_step), ("part.stl", export_stl), ("part.dxf", export_dxf)):
        path = out / name
        if name != "part.stl":
            fn_exp(solid, path)
        files[name] = {"sha256": _sha(path), "bytes": path.stat().st_size}
    (out / "part.json").write_text(
        json.dumps({"family": family, "params": params, "material": material},
                   ensure_ascii=False, sort_keys=True), encoding="utf-8")
    status = "PASS" if family in JUDGEABLE else "GEOMETRY_ONLY_DECLARED"
    leg_results = {}
    if legs:
        from mcp_server import acad_adapter, ansys_adapter, calculix_adapter, sw_adapter
        leg_fail = False
        if sw_adapter.available():
            rsw = None
            for attempt in (1, 2, 3):
                rsw = sw_adapter.verify(out / "part.step", out / "sw",
                                        expect_volume_mm3=l1["volume_mm3"])
                if rsw["ok"] or rsw["status"] == "verify_failed":
                    break
                if attempt < 3:
                    rec("sw", attempt, "REPAIR", rsw.get("detail", ""), "retry COM session")
            if rsw["ok"]:
                rec("sw", attempt, "PASS",
                    rsw["detail"] + f" drawing={rsw.get('drawing', {}).get('status')}")
                files.update({f"sw/{k}": {"sha256": _sha(out / "sw" / k), "bytes": v}
                              for k, v in rsw["files"].items()})
            else:
                rec("sw", attempt, "FAIL", f"{rsw['status']}: {rsw.get('detail', '')}")
                leg_fail = True
            leg_results["sw"] = rsw
        else:
            leg_results["sw"] = {"ok": False, "status": "component_missing"}
            rec("sw", 1, "SKIPPED_DECLARED", "SolidWorks not installed")
            limitations.append(_declare("SolidWorks leg unavailable", "SLDWORKS.exe absent",
                                        "kernel geometry + STEP/STL/DXF stand alone"))
        if acad_adapter.available():
            rac = acad_adapter.convert(out / "part.dxf", out / "acad")
            if rac["ok"]:
                rec("acad", 1, "PASS", rac["detail"])
                files.update({f"acad/{k}": {"sha256": _sha(out / "acad" / k), "bytes": v}
                              for k, v in rac["files"].items()})
            else:
                rec("acad", 1, "FAIL", f"{rac['status']}: {rac.get('detail', '')}")
                leg_fail = True
            leg_results["acad"] = rac
        else:
            leg_results["acad"] = {"ok": False, "status": "component_missing"}
            rec("acad", 1, "SKIPPED_DECLARED", "AutoCAD accoreconsole not installed")
            limitations.append(_declare("AutoCAD leg unavailable", "accoreconsole.exe absent",
                                        "kernel DXF stands alone"))
        ran = ansys_adapter.verify(out / "part.step", load if load is not None else 500.0)
        if ran["ok"]:
            rec("ansys", 1, "PASS", json.dumps(ran.get("deviation", {}), ensure_ascii=False))
        elif ran["status"] in ("component_missing", "no_license", "skipped_declared"):
            rec("ansys", 1, "SKIPPED_DECLARED", f"{ran['status']}: {ran.get('reason', '')}")
            limitations.append(_declare("Ansys re-verify unavailable",
                                        ran.get("reason", ran["status"]),
                                        "self Hex8 FEM cross stands as the v1 simulation leg"))
        else:
            rec("ansys", 1, "FAIL", f"{ran['status']}: {ran.get('reason', ran.get('stderr_tail', ''))}")
            leg_fail = True
        leg_results["ansys"] = ran
        rccx = calculix_adapter.verify(out / "part.step", load if load is not None else 500.0)
        if rccx["ok"]:
            rec("calculix", 1, "PASS", json.dumps(rccx.get("deviation", {}), ensure_ascii=False))
            files.update({f"calculix/{k}": {"sha256": _sha(out / "calculix" / k), "bytes": v}
                          for k, v in rccx["files"].items()})
        elif rccx["status"] in ("component_missing", "skipped_declared"):
            rec("calculix", 1, "SKIPPED_DECLARED", f"{rccx['status']}: {rccx.get('reason', '')}")
            limitations.append(_declare("CalculiX re-verify unavailable",
                                        rccx.get("reason", rccx["status"]),
                                        "self Hex8 FEM cross stands as the v1 simulation leg"))
        else:
            rec("calculix", 1, "FAIL", f"{rccx['status']}: {rccx.get('reason', rccx.get('stderr_tail', ''))}")
            leg_fail = True
        leg_results["calculix"] = rccx
        if leg_fail:
            status = "LEG_FAIL"
    manifest = {"tag": tag, "family": family, "params": params, "material": material,
                "load_N": load, "criteria_spec": spec, "inferred": p["inferred"],
                "verdicts": verdicts, "fem": fem, "tune_history": history,
                "limitations": limitations, "legs": leg_results, "files": files, "status": status}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    rec("export", 1, "PASS", f"{len(files)} artifacts + manifest.json status={status}")
    res.update({"params": params, "verdicts": verdicts, "fem": fem,
                "manifest": manifest, "files": files})
    return finish(status)