"""Three-layer geometry validation. Units: mm, mm^3. L1 scalars, L2 topology, L3 point sampling."""

import math
import time

import numpy as np
from build123d import CenterOf, GeomType


def L1_scalar(shape) -> dict:
    bb = shape.bounding_box()
    com = shape.center(CenterOf.MASS)
    return {
        "volume_mm3": float(shape.volume),
        "bbox_mm": [float(bb.size.X), float(bb.size.Y), float(bb.size.Z)],
        "solids": float(len(shape.solids())),
        "faces": float(len(shape.faces())),
        "com_mm": [float(com.X), float(com.Y), float(com.Z)],
    }


def L2_topology(shape, mesh) -> dict:
    V = len(shape.vertices())
    E = len(shape.edges())
    F = len(shape.faces())
    # BRep seam vertices/edges break V-E+F on the BRep; diagnostic only, never used for pass/fail
    chi = int(mesh.euler_number)
    genus = (2 - chi) // 2
    holes = 0
    for face in shape.faces():
        if face.geom_type != GeomType.CYLINDER:
            continue
        r = face.geom_adaptor().Cylinder().Radius()
        h = face.bounding_box().size.Z
        full = 2 * math.pi * r * h
        if abs(face.area - full) / full < 0.15:
            holes += 1
    return {
        "brep_vef": (V, E, F),
        "chi_mesh": chi,
        "genus_mesh": genus,
        "holes_by_cylinder": holes,
        "watertight": bool(mesh.is_watertight),
    }


def L3_sample(shape, mesh, n=8000, seed=0) -> dict:
    rng = np.random.default_rng(seed)
    bb = shape.bounding_box()
    lo = np.array([bb.min.X, bb.min.Y, bb.min.Z])
    hi = np.array([bb.max.X, bb.max.Y, bb.max.Z])
    pts = rng.uniform(lo, hi, size=(n, 3))

    t0 = time.perf_counter()
    if hasattr(shape, "is_inside"):
        occ = np.array([bool(shape.is_inside(tuple(p), 1e-6)) for p in pts])
    else:
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_IN, TopAbs_ON

        cls = BRepClass3d_SolidClassifier(shape.solids()[0].wrapped)
        states = []
        for p in pts:
            cls.Perform(gp_Pnt(*p), 1e-6)
            states.append(cls.State() in (TopAbs_IN, TopAbs_ON))
        occ = np.array(states)
    tri = _mesh_contains(mesh, pts)
    elapsed = time.perf_counter() - t0

    return {
        "mismatch_rate": float(np.mean(occ != tri)),
        "n_checked": int(n),
        "elapsed_s": float(elapsed),
    }


def _mesh_contains(mesh, pts):
    try:
        return np.asarray(mesh.contains(pts))
    except (ImportError, ModuleNotFoundError):
        # trimesh's ray backends need rtree/embreex; fall back to vectorized
        # +Z ray parity (Moller-Trumbore), valid for watertight meshes
        tri = np.asarray(mesh.triangles)
        v0, e1, e2 = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
        h = np.stack([-e2[:, 1], e2[:, 0], np.zeros(len(e2))], axis=1)
        a = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(a) > 1e-12
        v0, e1, e2, h, a = v0[ok], e1[ok], e2[ok], h[ok], a[ok]
        f = 1.0 / a
        inside = np.zeros(len(pts), dtype=bool)
        for i in range(0, len(pts), 256):
            s = pts[i:i + 256, None, :] - v0[None, :, :]
            u = f * np.einsum("btk,tk->bt", s, h)
            q = np.cross(s, e1[None, :, :])
            v = f * q[..., 2]
            t = f * np.einsum("tk,btk->bt", e2, q)
            hit = (u >= 0) & (u <= 1) & (v >= 0) & (u + v <= 1) & (t > 1e-9)
            inside[i:i + 256] = hit.sum(axis=1) % 2 == 1
        return inside