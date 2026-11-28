"""Ansys MAPDL cross-check adapter (SPEC §9 ansys_verify).

Route (spike-proven on this machine): kernel structured hex mesh -> APDL deck
with SOLID185 KEYOPT(1,2,2) enhanced strain -> MAPDL.exe batch launcher,
stdout to file (pipes hang: solver child inherits them) -> SET,LAST ->
PRNSOL U/S extraction (fixed-width Fortran columns, regex tokenized).
gmsh tet10/SOLID187 was tried first and failed mesh convergence on this
install (tip delta +3.9%@1.5 -> +13.1%@0.75, no inverted elems), so tets
are not used anywhere in this adapter.
Gate: narrow cantilever specimen vs analytic PL^3/3EI and mid-span surface
sigma, dev <= 5%. The full-part solve is a reference row (deviation printed,
not gated): kernel bracket model is beam theory; the part reference mesh is
a conforming two-block hex L (fillet omitted, declared).
Missing solver / license failure / unsupported family are honest statuses.
Units: mm, N, MPa.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ANSYS_ROOTS = [Path("C:/Program Files/ANSYS Inc"), Path("D:/ANSYSInc")]


def find_binaries() -> dict:
    found = {}
    for root in ANSYS_ROOTS:
        for v in sorted(root.glob("v*")):
            for key, rel in (
                ("mapdl", "ansys/bin/winx64/MAPDL.exe"),
                ("mapdl", "ansys/bin/winx64/ANSYS.exe"),
                ("mechanical", "aisol/bin/winx64/AnsysWBU.exe"),
                ("runwb2", "Framework/bin/Win64/RunWB2.exe"),
                ("fluent", "fluent/ntbin/win64/fluent.exe"),
            ):
                p = v / rel
                if p.exists() and key not in found:
                    found[key] = str(p)
    return found


def _mesh_bracket_hex(W, t, H, L_base, size=2.5):
    """Conforming two-block hex mesh of the L-bracket (fillet omitted).

    Base block X[0,W] Y[0,L_base] Z[0,t]; vertical block X[0,W] Y[0,t]
    Z[t,H]. They share the Z=t, Y[0,t] interface grid. Element node order
    matches SOLID185 I..P (bottom CCW from +Z, top above).
    """
    import numpy as np
    nx = max(2, round(W / size))
    ny1 = max(2, round(t / size))
    ny2 = max(2, round((L_base - t) / size))
    nz1 = max(2, round(t / size))
    nz2 = max(2, round((H - t) / size))
    xs = np.linspace(0.0, W, nx + 1)
    ys = np.concatenate([np.linspace(0.0, t, ny1 + 1),
                         np.linspace(t, L_base, ny2 + 1)[1:]])
    zs = np.concatenate([np.linspace(0.0, t, nz1 + 1),
                         np.linspace(t, H, nz2 + 1)[1:]])
    nodes, elems = {}, []

    def nid(x, y, z):
        key = (round(float(x), 6), round(float(y), 6), round(float(z), 6))
        if key not in nodes:
            nodes[key] = len(nodes) + 1
        return nodes[key]

    def block(xr, yr, zr):
        for i in xr:
            for j in yr:
                for k in zr:
                    x0, x1 = xs[i], xs[i + 1]
                    y0, y1 = ys[j], ys[j + 1]
                    z0, z1 = zs[k], zs[k + 1]
                    elems.append([nid(x0, y0, z0), nid(x1, y0, z0),
                                  nid(x1, y1, z0), nid(x0, y1, z0),
                                  nid(x0, y0, z1), nid(x1, y0, z1),
                                  nid(x1, y1, z1), nid(x0, y1, z1)])

    block(range(nx), range(len(ys) - 1), range(nz1))
    block(range(nx), range(ny1), range(nz1, len(zs) - 1))
    coords = {i: k for k, i in nodes.items()}
    return coords, elems


def _deck(nodes, elems, E, nu, L, P, path: Path, axis="X", load_dir="FZ",
          et="SOLID187", keyopts=()):
    with path.open("w", encoding="utf-8") as f:
        f.write(f"/PREP7\nET,1,{et}\n")
        for k in keyopts:
            f.write(k + "\n")
        f.write(f"MP,EX,1,{E}\nMP,NUXY,1,{nu}\n")
        for i, (x, y, z) in nodes.items():
            f.write(f"N,{i},{x:.6f},{y:.6f},{z:.6f}\n")
        for eid, conn in elems:
            f.write("EN," + str(eid) + "," + ",".join(str(c) for c in conn) + "\n")
        f.write(f"NSEL,S,LOC,{axis},-1e-6,1e-6\nD,ALL,UX,0\nD,ALL,UY,0\nD,ALL,UZ,0\nNSEL,ALL\n")
        f.write(f"NSEL,S,LOC,{axis},{L - 1e-6},{L + 1e-6}\n")
        f.write("*GET,NC,NODE,,COUNT\n")
        f.write(f"F,ALL,{load_dir},-{P}/NC\nNSEL,ALL\n")
        f.write("/SOLU\nANTYPE,STATIC\nSOLVE\nFINISH\n")
        f.write("/POST1\nSET,LAST\nPRNSOL,U,COMP\nPRNSOL,S,PRIN\nFINISH\n/EXIT,NOSAVE\n")


def _parse_prnsol(text: str):
    # Fortran fixed-width columns concatenate negative exponents without
    # spaces ("-0.46973E-001-0.13577E-002"), so whitespace split loses rows.
    num = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[Ee][-+]?\d+)?")
    disp, vm = {}, {}
    mode = None
    for line in text.splitlines():
        if "USUM" in line:
            mode = "disp"
            continue
        if "SEQV" in line:
            mode = "stress"
            continue
        if not line.strip():
            mode = None
            continue
        toks = num.findall(line)
        if not toks or not toks[0].lstrip("+-").isdigit():
            continue
        if mode == "disp" and len(toks) == 5:
            disp[int(toks[0])] = (float(toks[3]), float(toks[4]))
        elif mode == "stress" and len(toks) == 6:
            vm[int(toks[0])] = float(toks[5])
    return disp, vm


def _solve(mapdl: str, deck: Path, out_dir: Path, tag: str, nodes=None, probe=None,
           tip_x=None):
    # Batch launcher with stdout to a FILE: capture_output pipes are inherited
    # by the launcher's solver child and never close -> communicate() hangs.
    mbin = Path(mapdl).parent
    out_dir = Path(out_dir).resolve()
    env = dict(os.environ, AWP_ROOT242=str(mbin.parents[2]),
               PATH=str(mbin) + os.pathsep + os.environ.get("PATH", ""))
    out = out_dir / f"{tag}.out"
    with (out_dir / f"{tag}_stdout.txt").open("wb") as so:
        proc = subprocess.run(
            [mapdl, "-b", "-np", "2", "-j", tag, "-i", str(Path(deck).resolve()),
             "-o", str(out), "-dir", str(out_dir)],
            cwd=str(out_dir), stdout=so, stderr=subprocess.STDOUT,
            timeout=900, env=env)
    text = out.read_text(encoding="utf-8", errors="replace") if out.exists() else ""
    if "LICENSE MANAGER ERROR" in text or re.search(
            r"\*\*\* ERROR \*\*\*.{0,200}license", text, re.S | re.I):
        return None, {"status": "no_license", "detail": text[-1500:]}
    disp, vm = _parse_prnsol(text)
    if not disp or not vm:
        return None, {"status": "solve_failed", "returncode": proc.returncode,
                      "detail": f"prnsol rows disp={len(disp)} stress={len(vm)}; "
                                + (text or "")[-800:]}
    fem = {"max_deformation_mm": max(u for _, u in disp.values()),
           "max_von_mises_MPa": max(vm.values()),
           "verification_banner": "VERIFICATION RUN ONLY" in text}
    if tip_x is not None and nodes:
        tip = [disp[i][0] for i in nodes
               if abs(nodes[i][0] - tip_x) < 1e-6 and i in disp]
        if tip:
            fem["tip_delta_mm"] = abs(sum(tip) / len(tip))
    if probe is not None and nodes:
        nid = min(nodes, key=lambda i: sum((a - b) ** 2 for a, b in zip(nodes[i], probe)))
        fem["probe_node"] = nid
        fem["sigma_probe_MPa"] = vm.get(nid)
    return fem, None


def verify(step: Path, load_N: float) -> dict:
    step = Path(step)
    bins = find_binaries()
    if "mapdl" not in bins:
        return {"ok": False, "status": "component_missing",
                "reason": "MAPDL ANSYS.exe not found under " +
                          ", ".join(str(r) for r in ANSYS_ROOTS),
                "found": bins}
    side = step.with_suffix(".json")
    if not side.exists():
        return {"ok": False, "status": "no_sidecar",
                "reason": f"missing kernel sidecar {side}; export via orchestrator first"}
    meta = json.loads(side.read_text(encoding="utf-8"))
    family, params, material = meta["family"], meta["params"], meta["material"]
    if family not in ("bracket", "cantilever"):
        return {"ok": False, "status": "skipped_declared",
                "reason": f"{family}: MAPDL cross gated to bracket/cantilever in v1"}
    from app.criteria import MATERIALS
    from app.families.beam import make_cantilever
    from app.fem.analytic import cantilever_tip_deflection, rect_inertia
    from app.geom.export import export_step
    from app.optimize import eval_once
    from app.families.bracket import make_l_bracket
    E, nu = MATERIALS[material]["E"], MATERIALS[material]["nu"]
    out = step.parent / "ansys"
    out.mkdir(parents=True, exist_ok=True)
    if family == "bracket":
        L, b, h = params["H"], 20.0, params["t"]
    else:
        L, b, h = params["L"], params["b"], params["h"]
    specimen, _ = make_cantilever(L=L, b=b, h=h, material=material)
    sp_step = out / "specimen.step"
    export_step(specimen, sp_step)
    I = rect_inertia(b, h)
    ana = cantilever_tip_deflection(load_N, L, E, I)
    # Fixed-face corner is a stress singularity: max SEQV diverges under
    # refinement. Gate sigma at the mid-span top surface, where beam theory
    # holds; the diverging max is reported as a reference row only.
    probe = (L / 2, 0.0, h / 2)
    sigma_mid = load_N * (L / 2) / (I / (h / 2))
    # gmsh tet10/SOLID187 failed mesh convergence on this install (tip delta
    # +3.9% @1.5 -> +13.1% @0.75, no inverted elems); the gated cross uses the
    # kernel structured hex mesh with SOLID185 enhanced strain instead.
    from app.fem.mesh import mesh_box
    nx, ny, nz = 64, 16, 6
    refined = False
    for attempt in (1, 2):
        na, e8, _ = mesh_box(specimen, nx, ny, nz)
        nodes = {i + 1: tuple(na[i]) for i in range(len(na))}
        elems = [(j + 1, [int(v) + 1 for v in e8[j]]) for j in range(len(e8))]
        deck = out / "specimen.apdl"
        _deck(nodes, elems, E, nu, L, load_N, deck,
              et="SOLID185", keyopts=("KEYOPT,1,2,2",))
        fem, err = _solve(bins["mapdl"], deck, out, "specimen",
                          nodes=nodes, probe=probe, tip_x=L)
        if err:
            return {"ok": False, **err, "found": bins}
        dev_d = abs(fem["tip_delta_mm"] - ana) / ana
        dev_s = abs(fem["sigma_probe_MPa"] - sigma_mid) / sigma_mid
        if dev_d <= 0.05 and dev_s <= 0.05:
            break
        if attempt == 1:
            nx, ny, nz, refined = 128, 32, 12, True
            continue
        return {"ok": False, "status": "deviation_fail", "fem": fem,
                "analytic": {"delta_mm": ana, "sigma_mid_MPa": sigma_mid},
                "deviation": {"deflection": dev_d, "von_mises": dev_s},
                "mesh": {"nodes": len(nodes), "elems": len(elems)},
                "mesh_refined": refined, "found": bins}
    res = {"ok": True, "status": "verified",
           "fem": fem, "analytic": {"delta_mm": ana, "sigma_mid_MPa": sigma_mid},
           "deviation": {"deflection": dev_d, "von_mises": dev_s},
           "stress_gate_point": list(probe),
           "note": "sigma gated at mid-span surface; fixed-corner max SEQV is a "
                   "singularity reference row, not gated",
           "mesh": {"nodes": len(nodes), "elems": len(elems), "hex": [nx, ny, nz]},
           "mesh_refined": refined, "found": bins}
    pdeck = out / "part.apdl"
    Lp = params["H"] if family == "bracket" else params["L"]
    if family == "bracket":
        # vertical leg rises along Z; base bottom face fixed. Kernel loads the
        # weak axis (I=W*t^3/12, thickness along Y) -> tip push in Y, not X.
        pnodes, pe8 = _mesh_bracket_hex(params["W"], params["t"],
                                        params["H"], params["L_base"])
        pelems = [(j + 1, c) for j, c in enumerate(pe8)]
        _deck(pnodes, pelems, E, nu, Lp, load_N, pdeck, axis="Z", load_dir="FY",
              et="SOLID185", keyopts=("KEYOPT,1,2,2",))
        pmesh = {"hex_blocks": 2, "elems": len(pelems), "fillet": "omitted"}
    else:
        from app.fem.mesh import mesh_box
        psolid, _ = make_cantilever(L=params["L"], b=params["b"],
                                    h=params["h"], material=material)
        na, e8, _ = mesh_box(psolid, 64, 16, 6)
        pnodes = {i + 1: tuple(na[i]) for i in range(len(na))}
        pelems = [(j + 1, [int(v) + 1 for v in e8[j]]) for j in range(len(e8))]
        _deck(pnodes, pelems, E, nu, Lp, load_N, pdeck,
              et="SOLID185", keyopts=("KEYOPT,1,2,2",))
        pmesh = {"hex": [64, 16, 6], "elems": len(pelems)}
    pfem, perr = _solve(bins["mapdl"], pdeck, out, "part")
    fn = make_l_bracket if family == "bracket" else make_cantilever
    kernel = eval_once(fn, {**params, "P": load_N}, material)
    if pfem:
        res["part_reference"] = {
            "note": "reference row, not gated: kernel is beam theory (arm=H, "
                    "narrow-beam E), part is 3D solid (arm~H-t + base "
                    "compliance, wide-plate effect); SOLID185 hex, bracket "
                    "reference mesh omits the fillet; gmsh tet10/SOLID187 "
                    "path failed specimen mesh convergence and is not used",
            "mesh": pmesh,
            "fem": pfem,
            "kernel": {"delta_mm": kernel["delta"], "sigma_max_MPa": kernel["sigma_max"]},
            "deviation": {"deflection": abs(pfem["max_deformation_mm"] - kernel["delta"]) / kernel["delta"],
                          "von_mises": abs(pfem["max_von_mises_MPa"] - kernel["sigma_max"]) / kernel["sigma_max"]}}
    else:
        res["part_reference"] = {"note": "part solve failed", **perr}
    return res


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    step = Path(sys.argv[1])
    load = float(sys.argv[sys.argv.index("--load") + 1]) if "--load" in sys.argv else 500.0
    res = verify(step, load)
    out = step.parent / "ansys"
    out.mkdir(parents=True, exist_ok=True)
    (out / "spike_ansys.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())