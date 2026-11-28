"""AutoCAD accoreconsole adapter (local enhancement leg, SPEC §9; headless, no GUI).

convert(dxf_path, out_dir): DXF -> DWG (2018) -> DXF roundtrip via accoreconsole
scripts, then ezdxf entity-count comparison original vs roundtrip. Honest status
dicts on missing exe / license failure / entity drift. Units: none (2D entities).
"""

import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ACAD = Path(os.environ["MECHPILOT_ACAD_EXE"]) if os.environ.get("MECHPILOT_ACAD_EXE") else None


def available():
    return ACAD is not None and ACAD.exists()


def _run(dxf_in, script_lines, out_dir, tag):
    scr = (out_dir / f"{tag}.scr").resolve()
    scr.write_text("\n".join(script_lines) + "\n", encoding="ascii")
    p = subprocess.Popen([str(ACAD), "/i", str(Path(dxf_in).resolve()), "/s", str(scr), "/l", "en-US"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(out_dir))
    try:
        out_bytes, _ = p.communicate(timeout=240)
    except subprocess.TimeoutExpired:
        p.kill()
        out_bytes, _ = p.communicate()
        (out_dir / f"{tag}_console.txt").write_text(out_bytes.decode("utf-16-le", "replace"), encoding="utf-8")
        raise
    (out_dir / f"{tag}_console.txt").write_text(out_bytes.decode("utf-16-le", "replace"), encoding="utf-8")
    return p


def _entities(dxf_path):
    import ezdxf
    doc = ezdxf.readfile(str(dxf_path))
    return Counter(e.dxftype() for e in doc.modelspace())


def convert(dxf_path, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res = {"ok": False, "status": "component_missing", "files": {}, "detail": ""}
    if not available():
        res["detail"] = f"{ACAD or 'MECHPILOT_ACAD_EXE'} not found"
        return res
    dxf_in = Path(dxf_path).resolve()
    dwg = out / "part.dwg"
    try:
        # Rename-aside avoids accoreconsole's overwrite confirmation loop when
        # a script supplies an invalid answer; keeps the previous artifact too.
        if dwg.exists():
            dwg.replace(out / "part.prev.dwg")
        p1 = _run(dxf_in, ["FILEDIA", "0", "_SAVEAS", "2018", str(dwg.resolve()), "_QUIT", "_Y"], out, "to_dwg")
        if not dwg.exists():
            res.update(status="convert_failed",
                       detail=f"DWG not produced; rc={p1.returncode}; see to_dwg_console.txt")
            return res
        magic = dwg.read_bytes()[:6].decode("ascii", "replace")
        back = out / "roundtrip.dxf"
        if back.exists():
            back.replace(out / "roundtrip.prev.dxf")
        p2 = _run(dwg, ["FILEDIA", "0", "_DXFOUT", str(back.resolve()), "16", "_QUIT", "_Y"], out, "to_dxf")
        if not back.exists():
            res.update(status="roundtrip_failed",
                       detail=f"roundtrip DXF not produced; rc={p2.returncode}; see to_dxf_console.txt")
            return res
        before, after = _entities(dxf_in), _entities(back)
        res["entities_before"] = dict(before)
        res["entities_after"] = dict(after)
        res["files"] = {"part.dwg": dwg.stat().st_size, "roundtrip.dxf": back.stat().st_size}
        res["dwg_version"] = magic
        if before != after:
            res.update(status="entity_drift", detail=f"{dict(before)} -> {dict(after)}")
            return res
        res.update(ok=True, status="verified",
                   detail=f"DWG {magic} {dwg.stat().st_size}B; entities {dict(before)} roundtrip identical")
        return res
    except subprocess.TimeoutExpired:
        res.update(status="timeout", detail="accoreconsole exceeded 240s")
        return res
    except Exception as e:
        res.update(status="error", detail=f"{type(e).__name__}: {e}")
        return res


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    dxf = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("runs/spike_acad")
    res = convert(dxf, out)
    import json
    (out / "spike_acad.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())