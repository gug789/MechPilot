"""CalculiX/Gmsh independent FEM cross-check adapter (local optional leg).

Gmsh meshes the kernel cantilever specimen with C3D10 tetrahedra, CalculiX
solves the static case, and tip deflection is gated against Euler-Bernoulli
beam theory. Integration-point stress is reported as a reference row only.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


def find_binary():
    configured = os.environ.get("MECHPILOT_CCX_EXE")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("ccx")


def available():
    return find_binary() is not None


def _parse_inp(path: Path):
    nodes, elems = {}, []
    mode = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("*"):
            upper = stripped.upper()
            if upper.startswith("*NODE") and "PRINT" not in upper and "FILE" not in upper:
                mode = "node"
            elif upper.startswith("*ELEMENT"):
                mode = "elem" if re.search(r"TYPE\s*=\s*C3D", upper) else None
            else:
                mode = None
            continue
        if not stripped or mode is None:
            continue
        parts = [x.strip() for x in stripped.split(",")]
        if mode == "node" and len(parts) >= 4:
            nodes[int(parts[0])] = tuple(float(x) for x in parts[1:4])
        elif mode == "elem" and parts:
            elems.append((int(parts[0]), [int(x) for x in parts[1:]]))
    return nodes, elems


def _append_case(path: Path, nodes, elems, L, P, E, nu, material):
    fix = [i for i, (x, _, _) in nodes.items() if abs(x) < 1e-6]
    load_set = set()
    for _, conn in elems:
        load_set.update(n for n in conn[:4] if abs(nodes[n][0] - L) < 1e-6)
    load = sorted(load_set)
    if not fix or not load:
        raise ValueError(f"empty boundary sets: fix={len(fix)} load={len(load)}")
    with path.open("a", encoding="utf-8") as f:
        f.write("*NSET, NSET=FIX\n" + ",\n".join(map(str, fix)) + "\n")
        f.write("*NSET, NSET=LOAD\n" + ",\n".join(map(str, load)) + "\n")
        f.write("*NSET, NSET=NALL\n" + ",\n".join(map(str, nodes)) + "\n")
        f.write("*ELSET, ELSET=EALL\n" + ",\n".join(str(i) for i, _ in elems) + "\n")
        f.write(f"*MATERIAL, NAME={material}\n*ELASTIC\n{E}, {nu}\n")
        f.write(f"*SOLID SECTION, ELSET=EALL, MATERIAL={material}\n")
        f.write("*STEP\n*STATIC\n*BOUNDARY\nFIX, 1, 3\n*CLOAD\n")
        per = -P / len(load)
        for i in load:
            f.write(f"{i}, 3, {per:.10f}\n")
        f.write("*NODE PRINT, NSET=NALL\nU\n*EL PRINT, ELSET=EALL\nS\n")
        f.write("*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n")
    return len(fix), len(load)


def _wait_dat(path: Path):
    last = -1
    stable = 0
    for _ in range(200):
        if path.exists():
            size = path.stat().st_size
            stable = stable + 1 if size == last and size > 0 else 0
            if stable >= 3:
                return True
            last = size
        time.sleep(0.05)
    return path.exists() and path.stat().st_size > 0


def _parse_dat(path: Path):
    disp, vm = [], []
    mode = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        lower = line.lower()
        if "displacements" in lower:
            mode = "disp"
            continue
        if "stresses" in lower:
            mode = "stress"
            continue
        if not line.strip():
            continue
        try:
            vals = [float(x) for x in line.split()]
        except ValueError:
            mode = None
            continue
        if mode == "disp" and len(vals) == 4:
            disp.append((vals[1] ** 2 + vals[2] ** 2 + vals[3] ** 2) ** 0.5)
        elif mode == "stress" and len(vals) == 8:
            sx, sy, sz, sxy, sxz, syz = vals[2:]
            vm.append((0.5 * ((sx - sy) ** 2 + (sy - sz) ** 2 + (sz - sx) ** 2)
                       + 3 * (sxy ** 2 + sxz ** 2 + syz ** 2)) ** 0.5)
    if not disp or not vm:
        raise ValueError(f"unparsed dat rows: displacement={len(disp)} stress={len(vm)}")
    return max(disp), max(vm), len(disp), len(vm)


def _solve_once(ccx, specimen_step, out, job, size, L, P, E, nu, material):
    inp = out / f"{job}.inp"
    try:
        mesh = subprocess.run(
            [sys.executable, "-m", "mcp_server.calculix_mesh",
             str(specimen_step), str(inp), str(size)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return None, {"status": "mesh_failed", "reason": "Gmsh timeout 180s"}
    if mesh.returncode != 0 or not inp.exists():
        return None, {"status": "mesh_failed", "returncode": mesh.returncode,
                      "reason": "Gmsh volume meshing failed",
                      "stderr_tail": (mesh.stdout + mesh.stderr)[-1500:]}
    nodes, elems = _parse_inp(inp)
    if not nodes or not elems:
        return None, {"status": "mesh_failed", "reason": "empty volume mesh"}
    fix_n, load_n = _append_case(inp, nodes, elems, L, P, E, nu, material)
    dat = out / f"{job}.dat"
    if dat.exists():
        dat.unlink()
    env = dict(os.environ, OMP_NUM_THREADS="4")
    try:
        proc = subprocess.run([ccx, "-i", job], cwd=str(out), env=env,
                              capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None, {"status": "solve_failed", "reason": "CalculiX timeout 600s"}
    stdout = proc.stdout + proc.stderr
    (out / f"{job}_stdout.txt").write_text(stdout, encoding="utf-8")
    if proc.returncode != 0 or "*ERROR" in stdout or not _wait_dat(dat):
        return None, {"status": "solve_failed", "returncode": proc.returncode,
                      "reason": "CalculiX did not produce a complete dat file",
                      "stderr_tail": stdout[-1500:]}
    try:
        dmax, smax, nd, ns = _parse_dat(dat)
    except ValueError as exc:
        return None, {"status": "parse_failed", "reason": str(exc)}
    return {"fem": {"max_deformation_mm": dmax, "max_von_mises_MPa": smax},
            "mesh": {"nodes": len(nodes), "elems": len(elems), "fix_nodes": fix_n,
                     "load_nodes": load_n, "element": "C3D10", "size_mm": size},
            "dat_rows": {"displacement": nd, "stress": ns}}, None


def verify(step: Path, load_N: float):
    step = Path(step)
    ccx = find_binary()
    if ccx is None:
        return {"ok": False, "status": "component_missing",
                "reason": "ccx not found; set MECHPILOT_CCX_EXE or add ccx to PATH"}
    sidecar = step.with_suffix(".json")
    if not sidecar.exists():
        return {"ok": False, "status": "no_sidecar",
                "reason": f"missing kernel sidecar {sidecar}"}
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    family, params, material = meta["family"], meta["params"], meta["material"]
    if family not in ("bracket", "cantilever"):
        return {"ok": False, "status": "skipped_declared",
                "reason": f"{family}: CalculiX cross gated to bracket/cantilever in v1"}
    from app.criteria import MATERIALS
    from app.families.beam import make_cantilever
    from app.fem.analytic import cantilever_tip_deflection, rect_inertia
    from app.geom.export import export_step

    E, nu = MATERIALS[material]["E"], MATERIALS[material]["nu"]
    L, b, h = ((params["H"], 20.0, params["t"]) if family == "bracket"
               else (params["L"], params["b"], params["h"]))
    out = step.parent / "calculix"
    out.mkdir(parents=True, exist_ok=True)
    specimen, _ = make_cantilever(L=L, b=b, h=h, material=material)
    specimen_step = out / "specimen.step"
    export_step(specimen, specimen_step)
    I = rect_inertia(b, h)
    ana_d = cantilever_tip_deflection(load_N, L, E, I)
    ana_s = load_N * L / (I / (h / 2))
    attempts = []
    final = None
    refined = False
    for attempt, size in enumerate((3.0, 2.0), 1):
        job = "specimen" if attempt == 1 else "specimen_refined"
        fem, err = _solve_once(ccx, specimen_step, out, job, size, L, load_N,
                               E, nu, material)
        if err:
            return {"ok": False, **err, "found": {"ccx": ccx}}
        dev = abs(fem["fem"]["max_deformation_mm"] - ana_d) / ana_d
        attempts.append({"attempt": attempt, "size_mm": size,
                         "deflection_deviation": dev, "mesh": fem["mesh"]})
        final = fem
        if dev <= 0.05:
            refined = attempt == 2
            break
    else:
        return {"ok": False, "status": "deviation_fail", "fem": final["fem"],
                "analytic": {"delta_mm": ana_d, "sigma_max_MPa": ana_s, "I_mm4": I},
                "deviation": {"deflection": attempts[-1]["deflection_deviation"]},
                "mesh": final["mesh"], "mesh_refined": True,
                "attempts": attempts, "found": {"ccx": ccx}}
    stress_dev = abs(final["fem"]["max_von_mises_MPa"] - ana_s) / ana_s
    files = {}
    for name in ("specimen.step", "specimen.inp", "specimen.dat", "specimen.frd",
                 "specimen_stdout.txt"):
        path = out / name
        if path.exists():
            files[name] = path.stat().st_size
    if refined:
        for name in ("specimen_refined.inp", "specimen_refined.dat", "specimen_refined.frd",
                     "specimen_refined_stdout.txt"):
            path = out / name
            if path.exists():
                files[name] = path.stat().st_size
    return {"ok": True, "status": "verified", "fem": final["fem"],
            "analytic": {"delta_mm": ana_d, "sigma_max_MPa": ana_s, "I_mm4": I,
                         "delta_formula": "P*L^3/(3*E*I)",
                         "sigma_formula": "P*L/(I/(h/2))"},
            "deviation": {"deflection": attempts[-1]["deflection_deviation"]},
            "stress_reference": {"fem_MPa": final["fem"]["max_von_mises_MPa"],
                                 "analytic_MPa": ana_s, "deviation": stress_dev,
                                 "gated": False,
                                 "reason": "integration-point max is not surface-extrapolated; reference row, not gated"},
            "mesh": final["mesh"], "mesh_refined": refined,
            "attempts": attempts, "files": files, "found": {"ccx": ccx}}
