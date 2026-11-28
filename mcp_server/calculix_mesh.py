"""Subprocess entry for Gmsh volume meshing used by the CalculiX adapter."""

import re
import sys
from pathlib import Path


def keep_volume_elements(path: Path):
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    filtered = []
    in_elements = False
    keep = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("*"):
            in_elements = stripped.upper().startswith("*ELEMENT")
            keep = bool(re.search(r"TYPE\s*=\s*C3D", stripped.upper())) if in_elements else True
            filtered.append(line)
        elif not in_elements or keep:
            filtered.append(line)
    path.write_text("\n".join(filtered) + "\n", encoding="utf-8")


def main():
    if len(sys.argv) != 4:
        raise SystemExit("usage: python -m mcp_server.calculix_mesh STEP INP SIZE")
    step, inp, size = Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3])
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.open(str(step))
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", min(1.0, size / 3))
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(inp))
    finally:
        gmsh.finalize()
    keep_volume_elements(inp)


if __name__ == "__main__":
    main()
