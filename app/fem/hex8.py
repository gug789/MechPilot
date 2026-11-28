"""Trilinear Hex8 elasticity, full 2x2x2 Gauss integration. Units: mm, N, MPa.

NOTE: the P4 task card wrote element_stiffness(nu) -> (8,8); a 3D Hex8 has
8 nodes x 3 translations = 24 DOF, so the stiffness is (24,24) and depends on
element geometry and E. Implemented as element_stiffness(coord, E_MPa, nu).
"""

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.linalg import spsolve

_G = 1.0 / np.sqrt(3.0)
_GAUSS = [(-_G, -_G, -_G), (_G, -_G, -_G), (_G, _G, -_G), (-_G, _G, -_G),
          (-_G, -_G, _G), (_G, -_G, _G), (_G, _G, _G), (-_G, _G, _G)]
_LOCAL = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                   [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], dtype=float)


def _shape_grad(xi, eta, zeta):
    s = _LOCAL
    return np.column_stack([
        s[:, 0] * (1 + s[:, 1] * eta) * (1 + s[:, 2] * zeta) / 8,
        s[:, 1] * (1 + s[:, 0] * xi) * (1 + s[:, 2] * zeta) / 8,
        s[:, 2] * (1 + s[:, 0] * xi) * (1 + s[:, 1] * eta) / 8,
    ])


def element_B(coord, xi, eta, zeta):
    """Strain-displacement matrix (6,24) at natural point (xi,eta,zeta).

    coord: (8,3) node coords [mm]. Voigt rows: exx, eyy, ezz, gxy, gyz, gxz
    (engineering shear). Output unit: 1/mm.
    """
    dN = _shape_grad(xi, eta, zeta)
    J = dN.T @ coord
    grad = dN @ np.linalg.inv(J)
    B = np.zeros((6, 24))
    for i in range(8):
        gx, gy, gz = grad[i]
        B[0, 3 * i] = gx
        B[1, 3 * i + 1] = gy
        B[2, 3 * i + 2] = gz
        B[3, 3 * i:3 * i + 2] = (gy, gx)
        B[4, 3 * i + 1:3 * i + 3] = (gz, gy)
        B[5, 3 * i] = gz
        B[5, 3 * i + 2] = gx
    return B


def _D(E_MPa, nu):
    lam = E_MPa * nu / ((1 + nu) * (1 - 2 * nu))
    mu = E_MPa / (2 * (1 + nu))
    D = np.zeros((6, 6))
    D[:3, :3] = lam
    D[0, 0] = D[1, 1] = D[2, 2] = lam + 2 * mu
    D[3, 3] = D[4, 4] = D[5, 5] = mu
    return D


def element_stiffness(coord, E_MPa, nu):
    """Hex8 element stiffness (24,24) [N/mm], full 2x2x2 Gauss (8 points, weight 1).

    coord: (8,3) node coords [mm]; E_MPa [MPa]; nu [-].
    """
    D = _D(E_MPa, nu)
    Ke = np.zeros((24, 24))
    for xi, eta, zeta in _GAUSS:
        dN = _shape_grad(xi, eta, zeta)
        detJ = np.linalg.det(dN.T @ coord)
        B = element_B(coord, xi, eta, zeta)
        Ke += B.T @ D @ B * detJ
    return Ke


def assemble(nodes, elems, E_MPa, nu):
    """Global stiffness K as scipy csr (3N,3N) [N/mm]. Caches Ke per element size."""
    n_dof = 3 * len(nodes)
    cache = {}
    rows = np.empty(len(elems) * 576, dtype=np.int32)
    cols = np.empty(len(elems) * 576, dtype=np.int32)
    vals = np.empty(len(elems) * 576, dtype=np.float64)
    for e, conn in enumerate(elems):
        coord = nodes[conn]
        key = (round(coord[1, 0] - coord[0, 0], 9),
               round(coord[3, 1] - coord[0, 1], 9),
               round(coord[4, 2] - coord[0, 2], 9))
        Ke = cache.get(key)
        if Ke is None:
            Ke = element_stiffness(coord, E_MPa, nu)
            cache[key] = Ke
        dofs = (3 * conn[:, None] + np.arange(3)).ravel()
        sl = slice(e * 576, (e + 1) * 576)
        rows[sl] = np.repeat(dofs, 24)
        cols[sl] = np.tile(dofs, 24)
        vals[sl] = Ke.ravel()
    return coo_matrix((vals, (rows, cols)), shape=(n_dof, n_dof)).tocsr()


def solve_cantilever(nodes, elems, E_MPa, nu, F_tip_N):
    """Cantilever: all DOF fixed at X=min face; total force F_tip_N in -Z at X=max face.

    Load distribution: the tip force is split EQUALLY among all nodes on the
    X=max face (F_tip_N / n_face_nodes per node, per the task card; not the
    consistent traction weighting). Returns disp (N,3) [mm].
    """
    K = assemble(nodes, elems, E_MPa, nu)
    x = nodes[:, 0]
    fixed = np.flatnonzero(x == x.min())
    load = np.flatnonzero(x == x.max())
    F = np.zeros(3 * len(nodes))
    F[3 * load + 2] = -F_tip_N / len(load)
    fixed_dofs = (3 * fixed[:, None] + np.arange(3)).ravel()
    free = np.setdiff1d(np.arange(3 * len(nodes)), fixed_dofs)
    u = spsolve(K[free][:, free].tocsc(), F[free])
    disp = np.zeros((len(nodes), 3))
    disp.ravel()[free] = u
    return disp


def tip_deflection(disp, nodes):
    """Mean Z displacement of the X=max face nodes, sign-flipped so downward is positive [mm]."""
    x = nodes[:, 0]
    return float(-disp[x == x.max(), 2].mean())