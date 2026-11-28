"""SolidWorks COM adapter (local enhancement leg, SPEC §9; NOT in app/ main line).

verify(step_path, out_dir): open STEP in SW -> solid count + volume cross-check
(SW mass-properties API returns SI m^3, converted to mm^3) -> save SLDPRT ->
drawing (GB template) -> PDF + DWG export. Every branch returns an honest status
dict; missing software / missing template / failed view insertion are declared,
never faked. Units: mm^3 for all reported volumes.
"""

import json
import os
import sys
import time
from pathlib import Path

SW_EXE = Path(os.environ["MECHPILOT_SW_EXE"]) if os.environ.get("MECHPILOT_SW_EXE") else None
TEMPLATES = [Path(p) for p in os.environ.get("MECHPILOT_SW_TEMPLATES", "").split(os.pathsep) if p]


def available():
    return SW_EXE is not None and SW_EXE.exists()


def _call(obj, name, *args):
    """SW late binding exposes some members as properties (GetTitle,
    GetMassProperties) and some as methods; call only when callable."""
    member = getattr(obj, name)
    return member(*args) if callable(member) else member


def verify(step_path, out_dir, expect_volume_mm3=None, drawing=True):
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    res = {"ok": False, "status": "component_missing", "files": {}, "detail": ""}
    if not available():
        res["detail"] = f"{SW_EXE or 'MECHPILOT_SW_EXE'} not found"
        return res
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    sw = None
    model = drw = None
    try:
        sw = win32com.client.Dispatch("SldWorks.Application")
        sw.Visible = True
        for _ in range(12):
            try:
                _ = sw.RevisionNumber
                break
            except Exception:
                time.sleep(5)
        tpl_dir = Path(os.environ["MECHPILOT_SW_TEMPLATE_DIR"]) if os.environ.get("MECHPILOT_SW_TEMPLATE_DIR") else None
        if tpl_dir:
            for pref, name in ((8, "gb_part.prtdot"), (9, "gb_assembly.asmdot"), (10, "gb_a3.drwdot")):
                t = tpl_dir / name
                if t.exists():
                    sw.SetUserPreferenceStringValue(pref, str(t))
        sw.SetUserPreferenceToggle(111, True)
        res["stage"] = "open"
        byref_i4 = lambda: win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        step_abs = str(Path(step_path).resolve())
        try:
            import_data = sw.GetImportFileData(step_abs)
        except Exception:
            import_data = None
        model = sw.LoadFile4(step_abs, "r", import_data, byref_i4())
        if model is None:
            model = sw.OpenDoc6(step_abs, 1, 1, "", byref_i4(), byref_i4())
        if model is None:
            res.update(status="open_failed", detail="OpenDoc6 returned None for STEP")
            return res
        res["stage"] = "mass"
        try:
            solids = _call(model, "GetSolidCount")
        except Exception:
            solids = len(_call(model, "GetBodies2", 0, 0))
        props = None
        for getter in (lambda: _call(model, "GetMassProperties"),
                       lambda: model.Extension.GetMassProperties(0),
                       lambda: model.Extension.GetMassProperties()):
            try:
                props = getter()
                if props is not None and len(props) >= 4:
                    break
            except Exception:
                props = None
        if props is None:
            res.update(status="mass_failed", detail="no mass-properties getter returned an array")
            return res
        vol_mm3 = float(props[3]) * 1e9
        res["volume_mm3"] = vol_mm3
        res["solids"] = solids
        if expect_volume_mm3:
            dev = abs(vol_mm3 - expect_volume_mm3) / expect_volume_mm3
            res["volume_dev"] = dev
            if solids != 1 or dev > 1e-4:
                res.update(status="verify_failed",
                           detail=f"solids={solids} vol={vol_mm3:.4f} expect={expect_volume_mm3:.4f} dev={dev:.3e}")
                return res
        sldprt = out / "part.sldprt"
        res["stage"] = "save"
        model.SaveAs3(str(sldprt), 0, 1)
        res["files"]["part.sldprt"] = sldprt.stat().st_size
        res.update(ok=True, status="verified",
                   detail=f"solids={solids} vol={vol_mm3:.4f} mm3")
        if drawing:
            res["stage"] = "drawing"
            try:
                tpl = next((t for t in TEMPLATES if t.exists()), None)
                if tpl is None:
                    res["drawing"] = {"status": "skipped_declared", "reason": "no GB drawing template found"}
                else:
                    for creator in ("NewDocument", "NewDocument2"):
                        try:
                            drw = _call(sw, creator, str(tpl), 0, 0, 0)
                            break
                        except Exception:
                            drw = None
                    if drw is None:
                        res["drawing"] = {"status": "failed", "reason": "NewDocument/NewDocument2 returned None"}
                    else:
                        views_ok = False
                        view_err = ""
                        try:
                            views_ok = bool(_call(drw, "Create3rdAngleViews", _call(model, "GetTitle")))
                        except Exception as e:
                            view_err = f"{type(e).__name__}: {e}"
                        n_views = _call(drw, "GetViewCount")
                        if not views_ok or n_views <= 1:
                            res["drawing"] = {"status": "skipped_declared",
                                              "reason": f"Create3rdAngleViews failed (views={n_views}) {view_err}"}
                        else:
                            pdf, dwg = out / "drawing.pdf", out / "drawing.dwg"
                            drw.SaveAs3(str(pdf), 0, 1)
                            res["files"]["drawing.pdf"] = pdf.stat().st_size
                            try:
                                drw.SaveAs3(str(dwg), 0, 1)
                                res["files"]["drawing.dwg"] = dwg.stat().st_size
                            except Exception as e:
                                res["drawing_dwg_error"] = f"{type(e).__name__}: {e}"
                            res["drawing"] = {"status": "exported",
                                              "method": "Create3rdAngleViews", "views": n_views}
            except Exception as e:
                res["drawing"] = {"status": "failed", "reason": f"{type(e).__name__}: {e}"}
        return res
    except Exception as e:
        res.update(ok=False, status="com_error", detail=f"{type(e).__name__}: {e}")
        return res
    finally:
        try:
            for doc in (drw, model):
                if doc is not None:
                    try:
                        _call(doc, "SetSavedFlag", True)
                    except Exception:
                        pass
                    sw.CloseDoc(_call(doc, "GetTitle"))
            if sw is not None:
                _call(sw, "Quit")
        except Exception:
            pass
        pythoncom.CoUninitialize()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    step = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("runs/spike_sw")
    expect = None
    if "--expect-vol" in sys.argv:
        expect = float(sys.argv[sys.argv.index("--expect-vol") + 1])
    res = verify(step, out, expect_volume_mm3=expect)
    (out / "spike_sw.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())