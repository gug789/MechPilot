"""MCP add-on self-test: python -m mcp_server.selftest (no commercial software)."""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
rows = []


def payload(res):
    if res.structuredContent is not None:
        return res.structuredContent
    return json.loads(res.content[0].text)


async def main() -> int:
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "mcp_server.server"], cwd=str(ROOT))
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            rows.append(("MCP 工具表", "list_tools", tools == ["ansys_verify", "mechpilot_design"],
                         f"tools={tools}"))

            res = await s.call_tool("mechpilot_design", {
                "family": "bracket", "params": dict(H=80, W=60, t=3, L_base=100, fillet_r=2),
                "material": "Q235", "criteria": dict(n_req=1.5, ratio_req=250.0, mass_target=1.0),
                "tune": True, "bounds": dict(t=(3, 12)), "max_iter": 6})
            d = payload(res)
            ok = (not res.isError and d["all_pass"] and abs(d["mass_kg"] - 0.53943555) < 1e-6
                  and len(d["history"]) == 5 and Path(d["step_path"]).exists()
                  and Path(d["step_path"]).with_suffix(".json").exists())
            rows.append(("MCP 调参", "bracket tune", ok,
                         f"mass={d['mass_kg']:.4f} all_pass={d['all_pass']} iters={len(d['history'])} step={Path(d['step_path']).name}"))
            bracket_step = d["step_path"]

            res = await s.call_tool("mechpilot_design", {"family": "plate", "params": {}})
            d = payload(res)
            ok = not res.isError and abs(d["volume_mm3"] - 45912.12404052561) < 1e-6 and d["verdicts"] is None
            rows.append(("MCP 几何", "plate default", ok,
                         f"vol={d['volume_mm3']:.2f} verdicts={d['verdicts']}"))

            res = await s.call_tool("mechpilot_design", {"family": "cantilever", "params": {}})
            d = payload(res)
            ok = not res.isError and abs(d["delta_mm"] - 0.776699) < 1e-5 and abs(d["sigma_max_MPa"] - 60.0) < 1e-6
            rows.append(("MCP 解析", "cantilever", ok,
                         f"delta={d['delta_mm']:.6f} sigma={d['sigma_max_MPa']:.2f}"))

            res = await s.call_tool("mechpilot_design", {"family": "plate", "params": {"w": 5}})
            rows.append(("MCP 越界", "plate w=5", res.isError,
                         f"isError={res.isError} msg={res.content[0].text[:60]}"))

            res = await s.call_tool("ansys_verify", {"step_path": bracket_step, "load_N": 500.0})
            d = payload(res)
            ok = not res.isError and d["ok"] is False and d["status"] == "component_missing"
            rows.append(("MCP Ansys闸门", "component_missing", ok,
                         f"status={d['status']} found={sorted(d['found'])}"))

    print("Phase      Case                     Result Detail")
    bad = 0
    for phase, case, ok, detail in rows:
        bad += not ok
        print(f"{phase:<10} {case:<24} {'PASS' if ok else 'FAIL'}   {detail}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))