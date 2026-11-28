"""S1 orchestrator selftest: python -m orchestrator.selftest. Zero commercial
software. Rows cover NL parse (SPEC §10 demo sentence), closed-loop tune,
FEM cross gate, bounded self-heal, honest FAIL, manifest sha roundtrip."""

import hashlib
import json
import sys
from pathlib import Path

from app.families.plate import DEFAULTS as PLATE_DEFAULTS
from app.optimize import eval_once
from app.families.beam import make_cantilever

from . import nl
from .pipeline import run as _run


def run(*a, **k):
    k.setdefault("legs", False)
    return _run(*a, **k)

SPEC_DEMO = ("做一个 200×120×8 的 Q235 安装底板，四角 4 个 M8 通孔，"
             "中心承受 500 N 垂直向下载荷，最大挠度不超过 0.5 mm。")
BRACKET_SENT = ("做一个 80×60×3 的 Q235 L 型支架，底座长 100，承受 500 N 载荷，"
                "安全系数 1.5，挠度不超过 0.32 mm，质量不超过 1 kg")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rows = []

    def row(phase, case, ok, detail):
        rows.append((phase, case, ok, detail))

    p = nl.with_inferred(nl.parse(SPEC_DEMO), PLATE_DEFAULTS)
    ok = (p["family"] == "plate" and p["params"] == {"w": 200.0, "h": 120.0, "t": 8.0,
          "hole_d": 9.0, "rows": 2, "cols": 2} and p["load_N"] == 500.0
          and p["criteria_raw"] == {"delta_max_mm": 0.5} and p["material"] == "Q235"
          and p["inferred"] == ["fillet_r", "inset"])
    row("S1 NL", "SPEC demo sentence", ok,
        f"params={p['params']} load={p['load_N']} inferred={p['inferred']}")

    pb = nl.parse(BRACKET_SENT)
    ok = (pb["family"] == "bracket" and pb["params"] == {"H": 80.0, "W": 60.0, "t": 3.0,
          "L_base": 100.0} and pb["load_N"] == 500.0
          and pb["criteria_raw"] == {"n_req": 1.5, "delta_max_mm": 0.32, "mass_target": 1.0})
    row("S1 NL", "bracket sentence", ok, f"params={pb['params']} criteria={pb['criteria_raw']}")

    r = run(BRACKET_SENT, tag="s1_bracket")
    man = r.get("manifest", {})
    fem = r.get("fem")
    import trimesh as _tm
    from app.families.bracket import make_l_bracket as _mlb
    stl_vol = float(_tm.load(Path(r["dir"]) / "part.stl", force="mesh").volume)
    ker_vol = float(_mlb(**{k: v for k, v in r.get("params", {}).items()}, material="Q235")[0].volume)
    vol_ok = abs(stl_vol - ker_vol) / ker_vol < 1e-3
    ok = (r["status"] == "PASS" and abs(r.get("params", {}).get("t", 0) - 6.6) < 1e-9
          and len(man.get("tune_history", [])) == 5 and fem
          and fem["mesh"] == [64, 16, 6] and abs(fem["dev"] - 0.03136854782349385) < 1e-9
          and vol_ok)
    row("S1 loop", "bracket FAIL->tune->PASS", ok,
        f"status={r['status']} t={r.get('params', {}).get('t')} "
        f"iters={len(man.get('tune_history', [])) - 1} "
        + (f"fem_dev={fem['dev'] * 100:.3f}% " if fem else "no fem ")
        + f"stl_vol={stl_vol:.2f} kernel={ker_vol:.2f} rel={abs(stl_vol - ker_vol) / ker_vol:.2e}")

    r2 = run(parsed={**pb, "criteria_raw": {**pb["criteria_raw"], "mass_target": 0.1}},
             bounds={"t": (3.0, 4.0)}, tag="s1_unfixable")
    ok = (r2["status"] == "FAIL"
          and any(s["stage"] == "judge" and s["status"] == "FAIL" for s in r2["stages"]))
    row("S1 loop", "unfixable honest FAIL", ok,
        f"status={r2['status']} judge_fail={any(s['stage'] == 'judge' and s['status'] == 'FAIL' for s in r2['stages'])}")

    r3 = run(SPEC_DEMO, tag="s1_plate")
    ok = (r3["status"] == "GEOMETRY_ONLY_DECLARED" and r3["verdicts"] is None
          and len(r3["limitations"]) >= 1
          and all(l["level"] == "WARN" and l["reason"] and l["evidence"] and l["mitigation"]
                  for l in r3["limitations"])
          and (Path(r3["dir"]) / "part.step").exists())
    row("S1 loop", "plate declared skip", ok,
        f"status={r3['status']} limitations={len(r3['limitations'])} step_exists=True")

    r4 = run(parsed={"family": "plate", "params": {"w": 80, "h": 60, "t": 10, "fillet_r": 40},
                     "material": "Q235", "load_N": None, "criteria_raw": {}, "notes": []},
             tag="s1_geoheal")
    healed = [s for s in r4["stages"] if s["stage"] == "model" and s["status"] == "REPAIR"]
    ok = (r4["status"] == "GEOMETRY_ONLY_DECLARED" and len(healed) == 1
          and r4["params"]["fillet_r"] == 20.0)
    row("S1 heal", "fillet over-cap halve", ok,
        f"repairs={len(healed)} fillet_r={r4['params'].get('fillet_r')} status={r4['status']}")

    man4 = json.loads((Path(r4["dir"]) / "manifest.json").read_text(encoding="utf-8"))
    step_sha = hashlib.sha256((Path(r4["dir"]) / "part.step").read_bytes()).hexdigest()
    log_lines = (Path(r4["dir"]) / "loop_log.jsonl").read_text(encoding="utf-8").strip().splitlines()
    ok = (step_sha == man4["files"]["part.step"]["sha256"]
          and len(log_lines) == len(r4["stages"])
          and all(json.loads(l)["stage"] for l in log_lines))
    row("S1 evidence", "manifest sha + log", ok,
        f"sha_match={step_sha == man4['files']['part.step']['sha256']} log_lines={len(log_lines)} stages={len(r4['stages'])}")

    d200 = eval_once(make_cantilever, {"P": 200.0}, "Q235")
    ddef = eval_once(make_cantilever, {}, "Q235")
    ok = (abs(d200["delta"] - 2 * 0.77669903) < 1e-6 and abs(d200["sigma_max"] - 120.0) < 1e-9
          and abs(ddef["delta"] - 0.77669903) < 1e-6)
    row("S1 kernel", "P override linearity", ok,
        f"P200 delta={d200['delta']:.6f} sigma={d200['sigma_max']:.2f}; default delta={ddef['delta']:.6f}")

    r5 = run("hello world", tag="s1_nofamily")
    ok = r5["status"] == "FAIL" and r5["stages"][0]["stage"] == "parse"
    row("S1 NL", "no family honest FAIL", ok, f"status={r5['status']} first_stage={r5['stages'][0]['stage']}")

    if "--legs" in sys.argv:
        rl = _run(BRACKET_SENT, tag="s1_legs", legs=True)
        legs = rl.get("manifest", {}).get("legs", {})
        rsw, rac, ran = legs.get("sw", {}), legs.get("acad", {}), legs.get("ansys", {})
        rccx = legs.get("calculix", {})
        ok = (rl["status"] == "PASS" and rsw.get("ok")
              and rsw.get("volume_dev", 1) <= 1e-4
              and "sw/part.sldprt" in rl.get("files", {}))
        row("S3 legs", "SW verify+save", ok,
            f"status={rl['status']} sw={rsw.get('status')} dev={rsw.get('volume_dev')} "
            f"drawing={rsw.get('drawing', {}).get('status')}")
        ok = (rac.get("ok") and rac.get("entities_before") == rac.get("entities_after")
              and "acad/part.dwg" in rl.get("files", {}))
        row("S0 legs", "AutoCAD DWG roundtrip", ok,
            f"acad={rac.get('status')} entities={rac.get('entities_after')}")
        side = json.loads((Path(rl["dir"]) / "part.json").read_text(encoding="utf-8"))
        ok = (ran.get("status") in ("component_missing", "no_license", "verified")
              and any(s["stage"] == "ansys" and s["status"] in ("SKIPPED_DECLARED", "PASS")
                      for s in rl["stages"])
              and side == {"family": rl["manifest"]["family"], "params": rl["manifest"]["params"],
                           "material": rl["manifest"]["material"]})
        row("S4 legs", "Ansys gate + sidecar", ok,
            f"ansys={ran.get('status')} sidecar_keys={sorted(side)}")
        ok = (rccx.get("status") == "verified" and rccx.get("deviation", {}).get("deflection", 1) <= 0.05
              and "calculix/specimen.dat" in rl.get("files", {}))
        row("S4 legs", "CalculiX Gmsh cross-check", ok,
            f"ccx={rccx.get('status')} δ={rccx.get('fem', {}).get('max_deformation_mm')} "
            f"解析={rccx.get('analytic', {}).get('delta_mm')} "
            f"偏差={rccx.get('deviation', {}).get('deflection')} "
            f"σ参考偏差={rccx.get('stress_reference', {}).get('deviation')}（参考行，不参与判定）")

    print("Phase      Case                     Result Detail")
    n_pass = 0
    for phase, case, ok, detail in rows:
        n_pass += ok
        print(f"{phase:<10} {case:<24} {'PASS' if ok else 'FAIL':<6} {detail}")
    print(f"{n_pass}/{len(rows)} PASS")
    return 0 if n_pass == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())