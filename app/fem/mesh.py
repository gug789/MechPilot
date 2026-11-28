"""Structured analytic hex mesh for box solids. Units: mm. No OCC tessellation involved."""

import numpy as np


def mesh_box(solid, nx, ny, nz):
    """Analytic nx x ny x nz hex grid over the solid's bounding box.

    Returns (nodes (N,3) float64 [mm], elems (E,8) int32, node_ids (N,) int64).
    Element node order: bottom face CCW 0-3 (viewed from +Z), top face 4-7 above 0-3.
    """
    bb = solid.bounding_box()
    xs = np.linspace(bb.min.X, bb.max.X, nx + 1)
    ys = np.linspace(bb.min.Y, bb.max.Y, ny + 1)
    zs = np.linspace(bb.min.Z, bb.max.Z, nz + 1)
    gz, gy, gx = np.meshgrid(zs, ys, xs, indexing="ij")
    nodes = np.column_stack([gx.ravel(), gy.ravel(), gz.ravel()]).astype(np.float64)

    sx, sy = nx + 1, (nx + 1) * (ny + 1)
    i, j, k = np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
    n0 = (i + j * sx + k * sy).ravel()
    elems = np.column_stack([
        n0, n0 + 1, n0 + 1 + sx, n0 + sx,
        n0 + sy, n0 + 1 + sy, n0 + 1 + sx + sy, n0 + sx + sy,
    ]).astype(np.int32)
    return nodes, elems, np.arange(len(nodes))