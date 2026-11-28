"""CLI: python -m orchestrator "<需求句子>" -> closed loop + package under runs/loop_<tag>/."""

import argparse
import json

from .pipeline import run


def main():
    ap = argparse.ArgumentParser(description="MechPilot local closed-loop orchestrator (S1)")
    ap.add_argument("text", help="natural-language requirement, e.g. the SPEC demo sentence")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--no-legs", action="store_true",
                    help="skip desktop SW/AutoCAD/Ansys/CalculiX legs (kernel-only loop)")
    args = ap.parse_args()
    r = run(args.text, tag=args.tag, legs=not args.no_legs)
    print("Stage      Attempt Status          Detail")
    for s in r["stages"]:
        print(f"{s['stage']:<10} {s['attempt']:<7} {s['status']:<15} {s['detail']}"
              + (f" | {s['action']}" if s["action"] else ""))
    print(f"STATUS={r['status']}  package={r['dir']}")
    if r.get("manifest"):
        print(json.dumps({k: r["manifest"][k] for k in ("params", "status", "files")},
                         ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()