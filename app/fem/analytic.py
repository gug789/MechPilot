"""Euler-Bernoulli beam theory. Units: length mm, force N, E MPa, I mm^4; deflection mm, stress MPa.

Formula source: Gere & Timoshenko, Mechanics of Materials (cantilever with end load,
simply supported beam with mid-span point load).
"""


def cantilever_tip_deflection(P, L, E, I) -> float:
    """Tip deflection of a cantilever with end load P.

    Input: P [N], L [mm], E [MPa], I [mm^4]. Output: delta [mm].
    delta = P*L^3 / (3*E*I).
    """
    return P * L**3 / (3 * E * I)


def cantilever_deflection_at(x, P, L, E, I) -> float:
    """Deflection at position x along a cantilever with end load P (valid for any 0 <= x <= L).

    Input: x [mm], P [N], L [mm], E [MPa], I [mm^4]. Output: v(x) [mm].
    v(x) = P*x^2 * (3*L - x) / (6*E*I).
    """
    return P * x**2 * (3 * L - x) / (6 * E * I)


def cantilever_max_stress(P, L, b, h) -> float:
    """Max bending stress at the root of a cantilever with end load P.

    Input: P [N], L [mm], b [mm], h [mm]. Output: sigma [MPa].
    sigma = M/W = P*L / (b*h^2/6) = 6*P*L / (b*h^2).
    """
    return 6 * P * L / (b * h**2)


def simply_supported_mid_deflection(P, L, E, I) -> float:
    """Mid-span deflection of a simply supported beam with central point load P.

    Input: P [N], L [mm], E [MPa], I [mm^4]. Output: delta [mm].
    delta = P*L^3 / (48*E*I).
    """
    return P * L**3 / (48 * E * I)


def simply_supported_max_stress(P, L, b, h) -> float:
    """Max bending stress at mid-span of a simply supported beam with central point load P.

    Input: P [N], L [mm], b [mm], h [mm]. Output: sigma [MPa].
    sigma = M/W = (P*L/4) / (b*h^2/6) = 3*P*L / (2*b*h^2).
    """
    return 3 * P * L / (2 * b * h**2)


def rect_inertia(b, h) -> float:
    """Second moment of area of a rectangle about its horizontal centroidal axis.

    Input: b [mm], h [mm]. Output: I [mm^4]. I = b*h^3/12.
    """
    return b * h**3 / 12


def rect_section_modulus(b, h) -> float:
    """Elastic section modulus of a rectangle.

    Input: b [mm], h [mm]. Output: W [mm^3]. W = b*h^2/6.
    """
    return b * h**2 / 6