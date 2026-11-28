"""Nodal stress recovery + boundary-surface extraction for Hex8 meshes.
Units: mm, N, MPa. Voigt stress order (sxx, syy, szz, sxy, syz, sxz);
the shear entries are true shear stress (tau = mu * engineering gamma).
"""

import numpy as np

from .hex8 import _D, _GAUSS, _shape_grad, element_B

_HEX_FACES = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
              (2, 3, 7, 6), (0, 3, 7, 4), (1, 2, 6, 5)]


def von_mises(s):
    """von Mises equivalent stress [MPa] from Voigt stress (...,6)."""
    sxx, syy, szz = s[..., 0], s[..., 1], s[..., 2]
    sxy, syz, sxz = s[..., 3], s[..., 4], s[..., 5]
    return np.sqrt(0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
                   + 3.0 * (sxy ** 2 + syz ** 2 + sxz ** 2))


def nodal_von_mises(nodes, elems, disp, E_MPa, nu):
    """Per-node von Mises [MPa], volume-weighted average of the 8 Gauss-point
    values of every element sharing the node (detJ weighting).

    nodes (N,3) [mm], elems (E,8) int, disp (N,3) [mm]. Returns (N,) float.
    Elements are grouped by size so B/detJ are computed once per unique size
    (a structured grid has a single group); the gauss loop is vectorized over
    elements and scattered to nodes with np.add.at.
    """
    D = _D(E_MPa, nu)
    elems = np.asarray(elems, dtype=np.int64)
    coord_all = nodes[elems]
    sizes = np.round(np.column_stack([
        coord_all[:, 1, 0] - coord_all[:, 0, 0],
        coord_all[:, 3, 1] - coord_all[:, 0, 1],
        coord_all[:, 4, 2] - coord_all[:, 0, 2]]), 9)
    _, inverse = np.unique(sizes, axis=0, return_inverse=True)
    vm_en = np.zeros((len(elems), 8))
    w_en = np.zeros((len(elems), 8))
    for k in np.unique(inverse):
        idx = np.flatnonzero(inverse == k)
        conn = elems[idx]
        coord = nodes[conn[0]]
        ue = disp[conn].reshape(len(idx), 24)
        for xi, eta, zeta in _GAUSS:
            dN = _shape_grad(xi, eta, zeta)
            detJ = abs(np.linalg.det(dN.T @ coord))
            B = element_B(coord, xi, eta, zeta)
            vm = von_mises((ue @ B.T) @ D.T)
            vm_en[idx] += vm[:, None] * detJ
            w_en[idx] += detJ
    vm_sum = np.zeros(len(nodes))
    w_sum = np.zeros(len(nodes))
    np.add.at(vm_sum, elems, vm_en)
    np.add.at(w_sum, elems, w_en)
    return np.divide(vm_sum, w_sum, out=np.zeros_like(vm_sum), where=w_sum > 0)


def surface_triangles(elems):
    """Boundary surface of a hex mesh: faces used by exactly ONE element,
    each quad split into 2 triangles. Returns (M,3) int indexing global nodes.
    Winding is not oriented; render with a double-sided material.
    """
    count = {}
    owner = {}
    for e, conn in enumerate(elems):
        for face in _HEX_FACES:
            key = tuple(sorted(int(conn[i]) for i in face))
            count[key] = count.get(key, 0) + 1
            owner[key] = (e, face)
    tris = []
    for key, c in count.items():
        if c != 1:
            continue
        e, face = owner[key]
        a, b, cc, d = (int(elems[e][i]) for i in face)
        tris.append((a, b, cc))
        tris.append((a, cc, d))
    return np.array(tris, dtype=np.int64).reshape(-1, 3)