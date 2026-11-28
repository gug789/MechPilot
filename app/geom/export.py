"""STEP / STL / DXF export. Input: build123d Part (mm). DXF is the XY top-view outline."""

from pathlib import Path

import ezdxf
from build123d import Axis, GeomType
from build123d import export_step as _export_step
from build123d import export_stl as _export_stl


def _prepare(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def export_step(part, path):
    path = _prepare(path)
    _export_step(part, str(path))
    return path


def export_stl(part, path, tolerance=0.05):
    path = _prepare(path)
    _export_stl(part, str(path), tolerance=tolerance)
    return path


def export_dxf(part, path):
    """Project the top face (max Z, normal +Z) outline to XY as DXF entities."""
    path = _prepare(path)
    top = part.faces().filter_by(Axis.Z).sort_by(Axis.Z)[-1]
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for wire in top.wires():
        edges = wire.edges()
        if len(edges) == 1 and edges[0].geom_type == GeomType.CIRCLE and edges[0].is_closed:
            c = edges[0].arc_center
            msp.add_circle((c.X, c.Y), edges[0].radius)
        else:
            n = 64 * len(edges)
            pts = [wire.position_at(i / n) for i in range(n)]
            msp.add_lwpolyline([(pt.X, pt.Y) for pt in pts], close=True)
    doc.saveas(str(path))
    return path