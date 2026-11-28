"""Self-test entry: python -m app.selftest. Prints a PASS/FAIL table. Units: mm, mm^3."""

import sys
from pathlib import Path

import numpy as np
import trimesh
import ezdxf
from build123d import CenterOf, import_step
from scipy.sparse.linalg import spsolve

from .criteria import (
    buckling_check,
    euler_buckling_cantilever,
    known_limitation,
    l2_pass,
    mass_check,
    resonance_check,
    stiffness_check,
    strength_check,
)
from .families.base import ParamError
from .families.beam import make_cantilever, make_simply_supported
from .families.bracket import make_l_bracket
from .families.plate import DEFAULTS, make_plate
from .fem.analytic import (
    cantilever_deflection_at,
    cantilever_max_stress,
    cantilever_tip_deflection,
    rect_inertia,
    simply_supported_mid_deflection,
)
from .fem.hex8 import assemble, solve_cantilever, tip_deflection
from .fem.mesh import mesh_box
from .geom.export import export_dxf, export_step, export_stl
from .geom.validate import L1_scalar, L2_topology, L3_sample
from .optimize import P_BRACKET, auto_tune, eval_once

EXPECTED_VOL = 45912.12


def _solve_simply_supported(nodes, elems, E, nu, P):
    """Pin-roller equivalent: Uz=0 on BOTH end faces; Ux=0 and Uy=0 at ONE
    anchor node only. Face-wide Ux would block end-section rotation and turn
    the pin into a clamp. Load -P split equally over mid-span section nodes."""
    K = assemble(nodes, elems, E, nu)
    x = nodes[:, 0]
    xmin, xmax = x.min(), x.max()
    left = np.flatnonzero(x == xmin)
    right = np.flatnonzero(x == xmax)
    mid = np.flatnonzero(x == 0.5 * (xmin + xmax))
    F = np.zeros(3 * len(nodes))
    F[3 * mid + 2] = -P / len(mid)
    anchor = left[0]
    constrained = np.concatenate([3 * left + 2, 3 * right + 2, [3 * anchor, 3 * anchor + 1]])
    free = np.setdiff1d(np.arange(3 * len(nodes)), constrained)
    u = spsolve(K[free][:, free].tocsc(), F[free])
    disp = np.zeros((len(nodes), 3))
    disp.ravel()[free] = u
    return disp, mid


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rows = []

    part = make_plate()
    vol = part.volume
    print(f"raw_volume={vol!r}")
    c = part.center(CenterOf.MASS)
    print(f"com=({c.X!r}, {c.Y!r}, {c.Z!r})")
    rel = abs(vol - EXPECTED_VOL) / EXPECTED_VOL
    rows.append(("P1 建模", "plate 80x60x10 r3", rel < 0.01,
                 f"vol={vol:.2f} mm3 (rel err {rel * 100:.4f}%)"))

    try:
        make_plate(w=5)
        rows.append(("P1 校验", "w=5 -> ParamError", False, "no error raised"))
    except ParamError as e:
        rows.append(("P1 校验", "w=5 -> ParamError", e.field == "w", str(e)))

    for name, fn in (("STEP", export_step), ("STL", export_stl), ("DXF", export_dxf)):
        p = Path("runs/p1") / f"plate.{name.lower()}"
        fn(part, p)
        size = p.stat().st_size if p.exists() else 0
        rows.append(("P1 导出", f"plate.{name.lower()}", size > 0, f"{size} bytes"))

    l1 = L1_scalar(part)
    bad = []
    if abs(l1["volume_mm3"] - EXPECTED_VOL) / EXPECTED_VOL >= 0.01:
        bad.append(f"vol={l1['volume_mm3']:.2f} expect {EXPECTED_VOL}")
    if l1["solids"] != 1:
        bad.append(f"solids={l1['solids']:.0f} expect 1")
    for got, want, name in zip(l1["bbox_mm"], [80, 60, 10], "xyz"):
        if abs(got - want) > 1e-6:
            bad.append(f"bbox[{name}]={got:.4f} expect {want}")
    for got, want, name in zip(l1["com_mm"], [0, 0, 5], "xyz"):
        if abs(got - want) > 1e-15:
            bad.append(f"com[{name}]={got!r} expect {want} (diff {got - want:+.3e})")
    rows.append(("P2 L1", "plate", not bad,
                 "; ".join(bad) if bad else
                 f"vol={l1['volume_mm3']:.2f} solids={l1['solids']:.0f} "
                 f"bbox={l1['bbox_mm']} com={l1['com_mm']}"))

    mesh = trimesh.load("runs/p1/plate.stl", force="mesh")

    l2 = L2_topology(part, mesh)
    expected_holes = DEFAULTS["rows"] * DEFAULTS["cols"]
    ok2, failures2 = l2_pass(l2, expected_holes)
    detail2 = (f"genus={l2['genus_mesh']} holes={l2['holes_by_cylinder']} "
               f"chi_mesh={l2['chi_mesh']} watertight={l2['watertight']} "
               f"brep_vef={l2['brep_vef']}(诊断)")
    if not ok2:
        detail2 = "; ".join(failures2) + "; " + detail2
    rows.append(("P2 L2", "plate", ok2, detail2))

    l3 = L3_sample(part, mesh)
    ok3 = l3["mismatch_rate"] < 0.001
    detail3 = f"mismatch={l3['mismatch_rate'] * 100:.3f}% ({l3['elapsed_s']:.1f}s, n={l3['n_checked']})"
    if not ok3:
        detail3 = (f"mismatch_rate={l3['mismatch_rate']:.6f} >= 0.001 "
                   f"(超限 {(l3['mismatch_rate'] - 0.001) * 100:.3f} 个百分点); " + detail3)
    rows.append(("P2 L3", "plate", ok3, detail3))

    back = import_step(str(Path("runs/p1/plate.step")))
    rel_step = abs(back.volume - part.volume) / part.volume
    rel_stl = abs(mesh.volume - part.volume) / part.volume
    doc = ezdxf.readfile(str(Path("runs/p1/plate.dxf")))
    ents = list(doc.modelspace())
    n_circ = sum(e.dxftype() == "CIRCLE" for e in ents)
    lw = [e for e in ents if e.dxftype() == "LWPOLYLINE"]
    n_pts = len(lw[0].get_points("xy")) if lw else 0
    closed = bool(lw[0].closed) if lw else False
    com_rt = max(abs(a - b) for a, b in zip(back.center(), part.center()))
    com_an = max(abs(a - b) for a, b in zip(part.center(), (0, 0, 5)))
    ok_rt = (rel_step < 1e-9 and rel_stl < 2e-5 and n_circ == 4 and len(lw) == 1
             and n_pts == 512 and closed and com_rt < 1e-9 and com_an < 1e-15)
    rows.append(("P2 往返", "STEP/STL/DXF", ok_rt,
                 f"STEP rel={rel_step:.3e} STL rel={rel_stl:.3e} "
                 f"DXF={n_circ}xCIRCLE+{len(lw)}xLWPOLYLINE({n_pts}pts,closed={closed}) "
                 f"com往返={com_rt:.3e} com解析={com_an:.3e}"))

    P, L, b, h, E = 100, 200, 20, 10, 206000.0
    I = rect_inertia(b, h)
    I_expect = b * h**3 / 12
    bad_i = []
    if abs(I - I_expect) / I_expect >= 1e-12:
        bad_i.append(f"I={I!r} expect {I_expect!r} (diff {I - I_expect:+.3e})")
    rows.append(("P3 惯性矩", "beam I", not bad_i,
                 "; ".join(bad_i) if bad_i else f"I={I:.4f} mm4"))

    delta = cantilever_tip_deflection(P, L, E, I)
    sigma = cantilever_max_stress(P, L, b, h)
    bad_a = []
    if abs(delta - 0.77669903) / 0.77669903 >= 1e-6:
        bad_a.append(f"delta={delta!r} expect 0.77669903 (rel {abs(delta - 0.77669903) / 0.77669903:.3e})")
    if abs(sigma - 60.0) / 60.0 >= 1e-9:
        bad_a.append(f"sigma={sigma!r} expect 60.0 (rel {abs(sigma - 60.0) / 60.0:.3e})")
    if abs(cantilever_deflection_at(L, P, L, E, I) - delta) / delta >= 1e-12:
        bad_a.append(f"v(L)={cantilever_deflection_at(L, P, L, E, I)!r} != tip delta={delta!r}")
    if cantilever_deflection_at(0, P, L, E, I) != 0.0:
        bad_a.append(f"v(0)={cantilever_deflection_at(0, P, L, E, I)!r} expect 0")
    rows.append(("P3 解析解", "cantilever P=100", not bad_a,
                 "; ".join(bad_a) if bad_a else f"delta={delta:.6f} mm sigma={sigma:.2f} MPa"))

    beam, meta = make_cantilever()
    bb = beam.bounding_box()
    bad_g = []
    vol_expect = L * b * h
    if abs(beam.volume - vol_expect) / vol_expect >= 1e-9:
        bad_g.append(f"vol={beam.volume!r} expect {vol_expect} (diff {beam.volume - vol_expect:+.3e})")
    if len(beam.solids()) != 1:
        bad_g.append(f"solids={len(beam.solids())} expect 1")
    for got, want, name in zip((bb.size.X, bb.size.Y, bb.size.Z), (200, 20, 10), "xyz"):
        if abs(got - want) > 1e-9:
            bad_g.append(f"bbox[{name}]={got!r} expect {want}")
    if abs(meta["I"] - I_expect) / I_expect >= 1e-12:
        bad_g.append(f"meta.I={meta['I']!r} expect {I_expect!r}")
    ss, ss_meta = make_simply_supported()
    ss_vol_expect = 300 * 20 * 10
    if abs(ss.volume - ss_vol_expect) / ss_vol_expect >= 1e-9:
        bad_g.append(f"ss vol={ss.volume!r} expect {ss_vol_expect}")
    rows.append(("P3 几何", "beam solid", not bad_g,
                 "; ".join(bad_g) if bad_g else
                 f"vol={beam.volume:.1f} mm3 solids={len(beam.solids())} "
                 f"bbox=[{bb.size.X:.0f},{bb.size.Y:.0f},{bb.size.Z:.0f}] ss_vol={ss.volume:.1f}"))

    nu = 0.3
    delta_ana = cantilever_tip_deflection(P, L, E, I)
    tiers = [(40, 4, 2), (80, 8, 4), (160, 16, 8)]
    deltas = []
    finest = None
    for ti, (nx, ny, nz) in enumerate(tiers):
        nodes, elems, node_ids = mesh_box(beam, nx, ny, nz)
        bad_m = []
        bb_s = beam.bounding_box()
        for got, want, name in zip(nodes.min(axis=0), (bb_s.min.X, bb_s.min.Y, bb_s.min.Z), "xyz"):
            if abs(got - want) > 1e-12 * max(1.0, abs(want)):
                bad_m.append(f"bbox_min[{name}]={got!r} expect {want}")
        for got, want, name in zip(nodes.max(axis=0), (bb_s.max.X, bb_s.max.Y, bb_s.max.Z), "xyz"):
            if abs(got - want) > 1e-12 * max(1.0, abs(want)):
                bad_m.append(f"bbox_max[{name}]={got!r} expect {want}")
        rows.append((f"P4 网格", f"n={nx}x{ny}x{nz}", not bad_m,
                     "; ".join(bad_m) if bad_m else
                     f"nodes={len(nodes)} elems={len(elems)} dof={3 * len(nodes)}"))

        if ti == 0:
            K = assemble(nodes, elems, E, nu)
            bad_k = []
            asym = float(abs(K - K.T).max() / abs(K).max())
            if asym >= 1e-9:
                bad_k.append(f"asymmetry={asym:.3e} >= 1e-9")
            N = len(nodes)
            rigid = [np.tile([1, 0, 0], N), np.tile([0, 1, 0], N), np.tile([0, 0, 1], N),
                     np.column_stack([-nodes[:, 1], nodes[:, 0], np.zeros(N)]).ravel()]
            worst_rigid = max(float(np.linalg.norm(K @ m) / (abs(K).max() * np.linalg.norm(m)))
                              for m in rigid)
            if worst_rigid >= 1e-8:
                bad_k.append(f"rigid residual={worst_rigid:.3e} >= 1e-8")
            rows.append(("P4 刚度", "sym+rigid", not bad_k,
                         "; ".join(bad_k) if bad_k else
                         f"asym={asym:.2e} rigid={worst_rigid:.2e}"))

        disp = solve_cantilever(nodes, elems, E, nu, P)
        d = tip_deflection(disp, nodes)
        deltas.append(d)
        dev = abs(d - delta_ana) / delta_ana
        ok_d = 0 < d < delta_ana
        detail_d = f"delta={d:.6f} mm  解析={delta_ana:.6f}  偏差={dev * 100:.3f}%"
        if not ok_d:
            detail_d = f"delta={d!r} not in (0, {delta_ana:.6f}); " + detail_d
        rows.append(("P4 挠度", f"n={nx}x{ny}x{nz}", ok_d, detail_d))
        finest = (nodes, disp)

    print(f"raw_deltas={deltas!r}")
    monotonic = deltas[0] < deltas[1] < deltas[2]
    dev_finest = abs(deltas[2] - delta_ana) / delta_ana
    ok_c = monotonic and dev_finest < 0.05
    detail_c = f"单调={monotonic} 最密档偏差={dev_finest * 100:.3f}%"
    if not ok_c:
        if not monotonic:
            detail_c = f"deltas={deltas!r} 非单调递增; " + detail_c
        if dev_finest >= 0.05:
            detail_c = f"最密档偏差超限 {(dev_finest - 0.05) * 100:.3f} 个百分点; " + detail_c
    rows.append(("P4 收敛", "三档偏差", ok_c, detail_c))

    nodes_f, disp_f = finest
    xs_u = np.unique(nodes_f[:, 0])
    v_layers = np.array([-disp_f[nodes_f[:, 0] == xv, 2].mean() for xv in xs_u])
    x20 = np.linspace(0, L, 20)
    v_fem = np.interp(x20, xs_u, v_layers)
    v_ana = np.array([cantilever_deflection_at(x, P, L, E, I) for x in x20])
    devs = np.abs(v_fem - v_ana) / delta_ana
    max_dev = float(devs.max())
    ok_x = max_dev < 0.05
    detail_x = f"max_dev={max_dev * 100:.3f}% (20点全段, 以尖端挠度归一)"
    if not ok_x:
        detail_x = (f"max_dev 超限 {(max_dev - 0.05) * 100:.3f} 个百分点 "
                    f"at x={x20[int(devs.argmax())]:.1f}mm; " + detail_x)
    rows.append(("P4 交叉", "cantilever", ok_x, detail_x))

    br, br_meta = make_l_bracket()
    br_vol_theory = 60 * 8 * 80 + 60 * 100 * 8 - 60 * 8 * 8 + 60 * (25 - 25 * np.pi / 4)
    bad_b = []
    if len(br.solids()) != 1:
        bad_b.append(f"solids={len(br.solids())} expect 1")
    if abs(br.volume - br_vol_theory) / br_vol_theory >= 1e-9:
        bad_b.append(f"vol={br.volume!r} expect {br_vol_theory!r} (diff {br.volume - br_vol_theory:+.3e})")
    for got, want, name in zip(br_meta["bbox"], [60, 100, 80], "xyz"):
        if abs(got - want) > 1e-9:
            bad_b.append(f"bbox[{name}]={got!r} expect {want}")
    mass_theory = br_vol_theory * 7850 * 1e-9
    if abs(br_meta["mass_kg"] - mass_theory) / mass_theory >= 1e-9:
        bad_b.append(f"mass={br_meta['mass_kg']!r} expect {mass_theory!r}")
    rows.append(("P5 建模", "bracket", not bad_b,
                 "; ".join(bad_b) if bad_b else
                 f"vol={br.volume:.2f} mm3 solids={len(br.solids())} "
                 f"bbox={br_meta['bbox']} mass={br_meta['mass_kg']:.4f} kg"))

    def criterion_row(phase, case, check_result, expect_ok):
        ok, value, limit, label = check_result
        good = ok == expect_ok
        detail = f"{label} value={value:.4g} limit={limit:.4g}"
        if not good:
            detail = f"判错: ok={ok} expect {expect_ok}; " + detail
        elif not expect_ok:
            detail += " 正确判 FAIL"
        rows.append((phase, case, good, detail))

    sigma_beam = cantilever_max_stress(P, L, b, h)
    criterion_row("P5 判据", "强度 n=1.5", strength_check(sigma_beam, 235.0), True)
    criterion_row("P5 判据", "强度 FAIL反例", strength_check(200.0, 235.0), False)
    criterion_row("P5 判据", "刚度 delta/L", stiffness_check(delta_ana, L), True)
    criterion_row("P5 判据", "刚度 FAIL反例", stiffness_check(1.0, L), False)
    P_crit = euler_buckling_cantilever(E, I, L)
    criterion_row("P5 判据", "屈曲 P_crit", buckling_check(P_crit, P), True)
    criterion_row("P5 判据", "屈曲 FAIL反例", buckling_check(P_crit, 15000.0), False)
    criterion_row("P5 判据", "共振 避开", resonance_check(50.0, 30.0), True)
    criterion_row("P5 判据", "共振 2倍频", resonance_check(60.0, 30.0), True)
    criterion_row("P5 判据", "共振 FAIL反例", resonance_check(32.0, 30.0), False)
    criterion_row("P5 判据", "质量", mass_check(br_meta["mass_kg"], 1.0), True)
    criterion_row("P5 判据", "质量 FAIL反例", mass_check(br_meta["mass_kg"], 0.5), False)

    ss_beam, _ = make_simply_supported()
    nodes_ss, elems_ss, _ = mesh_box(ss_beam, 80, 8, 4)
    disp_ss, mid_ss = _solve_simply_supported(nodes_ss, elems_ss, E, nu, P)
    delta_ss = float(-disp_ss[mid_ss, 2].mean())
    delta_ss_ana = simply_supported_mid_deflection(P, 300, E, rect_inertia(b, h))
    dev_ss = abs(delta_ss - delta_ss_ana) / delta_ss_ana
    ok_ss = dev_ss < 0.05
    detail_ss = f"标准档(80x8x4) delta={delta_ss:.6f} 偏差={dev_ss * 100:.3f}% > 5%"
    if not ok_ss:
        detail_ss = f"偏差超限 {(dev_ss - 0.05) * 100:.3f} 个百分点; " + detail_ss
    rows.append(("P5 FEM", "简支梁", ok_ss, detail_ss))

    nodes_sp, elems_sp, _ = mesh_box(ss_beam, 160, 16, 8)
    disp_sp, mid_sp = _solve_simply_supported(nodes_sp, elems_sp, E, nu, P)
    delta_sp = float(-disp_sp[mid_sp, 2].mean())
    dev_sp = abs(delta_sp - delta_ss_ana) / delta_ss_ana
    detail_sp = f"精度档(160x16x8) 偏差={dev_sp * 100:.3f}% 收敛确认（参考行，不参与判定）"
    if dev_sp >= 0.05:
        detail_sp = f"精度档仍超限 {(dev_sp - 0.05) * 100:.3f} 个百分点; " + detail_sp
    rows.append(("P5 FEM", "简支梁", None, detail_sp))

    p6_base = dict(H=80, W=60, t=3, L_base=100, fillet_r=2)
    p6_bounds = dict(t=(3, 12))
    p6_spec = dict(n_req=1.5, ratio_req=250.0)

    try:
        auto_tune(make_l_bracket, p6_base, dict(t=(3, 12), L_base=(60, 100)),
                  "Q235", p6_spec, max_iter=1)
        ok_illegal = False
        illegal_detail = "design_bounds 含 L_base 未抛异常"
    except ValueError as e:
        ok_illegal = "L_base" in str(e)
        illegal_detail = f"抛 ValueError: {e}" if ok_illegal else f"异常未点名 L_base: {e}"
    rows.append(("P6.1 边界", "非法设计变量", ok_illegal, illegal_detail))
    r0 = eval_once(make_l_bracket, p6_base, "Q235", p6_spec)
    n0 = next(v[2] for v in r0["verdicts"] if v[0] == "strength")
    ok_init = (not r0["all_pass"]) and n0 < 1.5
    rows.append(("P6 调参", "初值不达标", ok_init,
                 f"初始 mass={r0['mass_kg']:.4f} kg n={n0:.4f} <1.5 正确判 FAIL"
                 if ok_init else f"初值判定错误: all_pass={r0['all_pass']} n={n0:.4f}"))

    hist = auto_tune(make_l_bracket, p6_base, p6_bounds, "Q235", p6_spec, max_iter=6)
    print("P6 history:")
    for h in hist:
        print(f"  iter={h['iter']} t={h['params']['t']:.3g} L_base={h['params']['L_base']:.3g} "
              f"H={h['params']['H']:.3g} W={h['params']['W']:.3g} mass={h['mass_kg']:.4f} kg "
              f"all_pass={h['all_pass']} | {h['action']}")
    final = hist[-1]
    ok_conv = final["all_pass"] and 3 <= len(hist) - 1 <= 6 and final["params"]["t"] > 3
    rows.append(("P6 调参", "收敛到 PASS", ok_conv,
                 f"iter={len(hist) - 1} mass={final['mass_kg']:.4f} kg "
                 f"判据={[(v[0], round(v[2], 4)) for v in final['verdicts']]} 全部通过"
                 if ok_conv else f"未收敛: all_pass={final['all_pass']} rounds={len(hist) - 1}"))

    first_pass = next(h for h in hist if h["all_pass"])
    drop = (first_pass["mass_kg"] - final["mass_kg"]) / first_pass["mass_kg"]
    ok_drop = drop > 0
    rows.append(("P6 调参", "质量下降", ok_drop,
                 f"首个PASS mass={first_pass['mass_kg']:.4f} kg 终值 mass={final['mass_kg']:.4f} kg "
                 f"下降={drop * 100:.2f}%"
                 if ok_drop else f"质量未下降: {first_pass['mass_kg']:.4f} -> {final['mass_kg']:.4f}"))

    try:
        known_limitation(False, "", "", "")
        ok_gate = False
        gate_detail = "空理由未抛异常"
    except ValueError as e:
        ok_gate = True
        gate_detail = f"空理由抛异常: {e}"
    rows.append(("P6 调参", "KNOWN_LIM 闸门", ok_gate, gate_detail))

    need_keys = {"iter", "params", "mass_kg", "all_pass", "verdicts", "action"}
    ok_hist = all(need_keys <= set(h) for h in hist)
    rows.append(("P6 调参", "迭代历史完整", ok_hist,
                 f"len(history)={len(hist)} 每轮含 iter/params/mass/verdicts/action"
                 if ok_hist else "history 字段缺失"))

    fixed_keys = ("H", "W", "L_base")
    drift = [(h["iter"], k, p6_base[k], h["params"][k]) for h in hist
             for k in fixed_keys if h["params"][k] != p6_base[k]]
    ok_fixed = not drift and P_BRACKET == 500.0
    rows.append(("P6.1 边界", "固定量不变", ok_fixed,
                 f"H/W/L_base 全程={p6_base['H']}/{p6_base['W']}/{p6_base['L_base']} "
                 f"P={P_BRACKET} 逐位不变 ({len(hist)} 轮)"
                 if ok_fixed else f"固定量漂移: {drift} P={P_BRACKET}"))

    fp = final["params"]
    beam_n, _ = make_cantilever(L=fp["H"], b=20, h=fp["t"])
    nodes_n6, elems_n6, _ = mesh_box(beam_n, 64, 16, 6)
    disp_n6 = solve_cantilever(nodes_n6, elems_n6, E, nu, 500.0)
    delta_n6 = tip_deflection(disp_n6, nodes_n6)
    ana_n6 = cantilever_tip_deflection(500.0, fp["H"], E, rect_inertia(20, fp["t"]))
    dev_n6 = abs(delta_n6 - ana_n6) / ana_n6
    beam_w, _ = make_cantilever(L=fp["H"], b=fp["W"], h=fp["t"])
    nodes_w6, elems_w6, _ = mesh_box(beam_w, 64, 48, 6)
    disp_w6 = solve_cantilever(nodes_w6, elems_w6, E, nu, 500.0)
    delta_w6 = tip_deflection(disp_w6, nodes_w6)
    r_final = eval_once(make_l_bracket, fp, "Q235", p6_spec)
    dev_w6 = abs(delta_w6 - r_final["delta"]) / r_final["delta"]
    beam_w8, _ = make_cantilever(L=fp["H"], b=fp["W"], h=7.5)
    nodes_w8, elems_w8, _ = mesh_box(beam_w8, 64, 48, 6)
    delta_w8 = tip_deflection(solve_cantilever(nodes_w8, elems_w8, E, nu, 500.0), nodes_w8)
    r_w8 = eval_once(make_l_bracket, {**fp, "t": 7.5}, "Q235", p6_spec)
    dev_w8 = abs(delta_w8 - r_w8["delta"]) / r_w8["delta"]
    lim = known_limitation(
        False,
        reason="eval_once 用窄梁理论；bracket 竖板 W/t=8 属宽板，FEM 含反挠曲约束刚化，梁理论偏柔",
        evidence=f"同网格(64x?x6, dx=1.25) b=20 偏差 {dev_n6 * 100:.2f}% vs b=60 偏差 {dev_w6 * 100:.2f}%；"
                 f"宽板上界 (1-nu^2)=0.91",
        mitigation="宽板工况判据改用板理论或 FEM 直接判定；调参循环内梁理论仅作快速筛选")
    ok_fem6 = dev_n6 < 0.05
    rows.append(("P6 交叉", "竖板 FEM", ok_fem6,
                 f"窄试样 delta_fem={delta_n6:.6f} 解析={ana_n6:.6f} 偏差={dev_n6 * 100:.3f}%; "
                 f"宽板差={dev_w6 * 100:.3f}%; b/t=8(t=7.5) 宽板差={dev_w8 * 100:.3f}% 模型局限={lim}"))

    print(f"{'Phase':<10} {'Case':<24} {'Result':<6} Detail")
    for phase, case, ok, detail in rows:
        res = "INFO" if ok is None else ("PASS" if ok else "FAIL")
        print(f"{phase:<10} {case:<24} {res:<6} {detail}")

    assert rel < 0.01, f"volume {vol:.2f} deviates from {EXPECTED_VOL} by {rel * 100:.4f}% (>=1%)"
    return 0 if all(ok for _, _, ok, _ in rows if ok is not None) else 1


if __name__ == "__main__":
    sys.exit(main())