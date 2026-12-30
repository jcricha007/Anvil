"""Exact quadratic stiffness and consistent weight in planar, straight C3D10 cuts."""
import numpy as np

from .fitted_elasticity import lame
from .solids import EDGES, shape


def cut_moments(heights, level):
    """Normalized integral of L_i L_j below a plane, via two repeated knots."""
    from .fitted_sections import fraction
    out = np.empty((len(heights), 4, 4))
    for i in range(4):
        for j in range(i, 4):
            z = np.column_stack((heights, heights[:, i], heights[:, j]))
            out[:, i, j] = out[:, j, i] = fraction(z, level)*(.1 if i == j else .05)
    return out


def weights(m):
    # N_i = 2 L_i² - L_i. N_ij = 4 L_i L_j. Individual corner weights can be negative.
    return np.column_stack((2*m.diagonal(axis1=1, axis2=2)-m.sum(axis=2),
                            np.stack([4*m[:, a, b] for a, b in EDGES], axis=1)))


def constitutive(card):
    lam, mu = lame(card)
    c = np.diag([2*mu, 2*mu, mu, 2*mu, mu, mu])
    c[np.ix_([0, 1, 3], [0, 1, 3])] += lam
    return c


def integrate(grad, volume, material, axes, moments):
    """Straight C3D10 strain is affine in the four parent coordinates."""
    from .fitted_sections import strain_matrix
    derivatives = np.stack([shape(p)[1] for p in np.eye(4)])
    g = derivatives[None]@grad[:, None, 1:]
    b = strain_matrix(g.reshape(-1, 10, 3), axes).reshape(-1, 4, 6, 30)
    db = (material@b).reshape(-1, 4, 180)
    weighted = (moments@db).reshape(-1, 24, 30)
    return (b.reshape(-1, 24, 30).transpose(0, 2, 1)@weighted)*volume[:, None, None]


def update(b, x, cells, grad, volume, old, card, stack):
    from .fitted_sections import laminate
    whole = np.broadcast_to((np.eye(4)+1.)/20, (len(cells), 4, 4))
    delta = -integrate(grad, volume, constitutive(old), np.eye(3), whole)
    if card is not None:
        delta += integrate(grad, volume, constitutive(card), np.eye(3), whole)
        return delta, weights(whole)*card.density_kg_m3
    mass = np.zeros(cells.shape)
    total = np.zeros_like(whole)
    for p, axes, material, moments in laminate(b, x, cells[:, :4], stack, second=True):
        total += moments
        delta += integrate(grad, volume, material, axes, moments)
        mass += weights(moments)*stack.origin.section.materials[p.material].density_kg_m3
    if not np.allclose(total, whole, rtol=0, atol=1.e-9):
        raise ValueError("Layer integration did not cover the full quadratic element.")
    return delta, mass
