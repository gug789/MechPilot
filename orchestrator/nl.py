"""Rule-based NL parser v1 (no LLM, no deps). Input: Chinese/English engineering
sentence. Output dict: family, params, material, load_N, criteria_raw
{n_req, delta_max_mm, mass_target}, inferred (defaulted keys), notes.
Units: mm, N, kg. M-thread holes map to clearance dia = M + 1 (SPEC §10: M8 -> Φ9).
"""

import re

FAMILY_RULES = [
    ("bracket", r"支架|支座|角座|bracket"),
    ("simply_supported", r"简支"),
    ("cantilever", r"悬臂|cantilever"),
    ("plate", r"底板|平板|板|plate"),
]

DIM_KEYS = {
    "plate": ("w", "h", "t"),
    "bracket": ("H", "W", "t"),
    "cantilever": ("L", "b", "h"),
    "simply_supported": ("L", "b", "h"),
}

_NUM = r"(\d+(?:\.\d+)?)"


def parse(text: str) -> dict:
    family = next((name for name, pat in FAMILY_RULES if re.search(pat, text, re.I)), None)
    notes = []
    params = {}
    m = re.search(_NUM + r"\s*[×xX*]\s*" + _NUM + r"\s*[×xX*]\s*" + _NUM, text)
    if m and family:
        params.update(zip(DIM_KEYS[family], (float(v) for v in m.groups())))
    holes = re.search(r"(\d+)\s*个?\s*(M|Φ|φ|d)\s*" + _NUM, text, re.I)
    if holes and family == "plate":
        n, kind, dia = int(holes.group(1)), holes.group(2).upper(), float(holes.group(3))
        if kind == "M":
            dia += 1.0
            notes.append(f"M{holes.group(3)} interpreted as clearance hole Φ{dia:g}")
        params["hole_d"] = dia
        grid = re.search(r"(\d+)\s*[×xX]\s*(\d+)\s*(?:排|列|孔)", text)
        if grid:
            params["rows"], params["cols"] = int(grid.group(1)), int(grid.group(2))
        elif "四角" in text or n == 4:
            params["rows"], params["cols"] = 2, 2
        elif n == 1:
            params["rows"], params["cols"] = 1, 1
        else:
            params["rows"], params["cols"] = 1, n
    load = re.search(_NUM + r"\s*N(?![a-zA-Z])", text)
    load_N = float(load.group(1)) if load else None
    base = re.search(r"底座长(?:度)?\s*" + _NUM, text)
    if base and family == "bracket":
        params["L_base"] = float(base.group(1))
    criteria_raw = {}
    d = re.search(r"挠度(?:不超过|≤|<=)\s*" + _NUM + r"\s*mm", text)
    if d:
        criteria_raw["delta_max_mm"] = float(d.group(1))
    n = re.search(r"安全系数\s*(?:≥|>=|不小于)?\s*" + _NUM, text)
    if n:
        criteria_raw["n_req"] = float(n.group(1))
    mt = re.search(r"质量(?:不超过|≤|<=)\s*" + _NUM + r"\s*kg", text)
    if mt:
        criteria_raw["mass_target"] = float(mt.group(1))
    mat = re.search(r"Q235|Q345|6061(?:-T6)?|304", text, re.I)
    material = mat.group(0).upper() if mat else "Q235"
    if material == "6061":
        material = "6061-T6"
    if not mat:
        notes.append("material not stated; assumed Q235")
    if family is None:
        notes.append("no family keyword found")
    return {"family": family, "params": params, "material": material,
            "load_N": load_N, "criteria_raw": criteria_raw, "notes": notes}


def with_inferred(parsed: dict, defaults: dict) -> dict:
    """Flag every default key the sentence did not state (SPEC §4 step 1)."""
    inferred = sorted(k for k in defaults if k not in parsed["params"])
    return {**parsed, "inferred": inferred}