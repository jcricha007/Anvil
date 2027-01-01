"""Experimental displacement-controlled, symmetric double-cantilever coupon.

Use N, mm and MPa. Euler-Bernoulli arms and a discrete bilinear opening
interface. Only the upper arm is assembled. The midplane gap is twice
its displacement. This is a separate specimen model, never an aircraft
crack-growth prediction.
"""
import numpy as np
from pydantic import Field, StrictInt, model_validator

from .io import case_digest
from .models import Record
from .print_strength import Positive, PrintCard


class OpeningTest(Record):
    card_sha256: str
    source: str = Field(min_length=1, max_length=512)
    length_mm: Positive
    width_mm: Positive
    arm_thickness_mm: Positive
    precrack_mm: Positive
    normal_stiffness_n_mm3: Positive
    normal_peak_mpa: Positive
    fracture_energy_n_mm: Positive
    elements: StrictInt = Field(ge=12, le=500)
    opening_mm: list[Positive] = Field(min_length=2, max_length=500)
    measured_force_n: list[float] | None = None

    @model_validator(mode="after")
    def check(self):
        if not self.source.strip() or not 0 < self.precrack_mm < self.length_mm:
            raise ValueError("Identify the specimen and enter an interior starter crack.")
        if self.precrack_mm < 2*self.length_mm/self.elements or self.length_mm-self.precrack_mm < 3*self.length_mm/self.elements:
            raise ValueError("Resolve both the free and bonded arms with more elements.")
        if self.final_gap <= self.onset_gap:
            raise ValueError("Fracture energy must exceed the stored elastic energy at onset.")
        if np.any(np.diff(self.opening_mm) <= 0):
            raise ValueError("Enter increasing positive opening measurements.")
        if self.measured_force_n is not None and (
                len(self.measured_force_n) != len(self.opening_mm) or min(self.measured_force_n) < 0):
            raise ValueError("Provide a nonnegative measured force at every opening.")
        return self

    @property
    def onset_gap(self):
        return self.normal_peak_mpa/self.normal_stiffness_n_mm3

    @property
    def final_gap(self):
        return 2*self.fracture_energy_n_mm/self.normal_peak_mpa


def damage(gap, history, onset, final):
    """Irreversible secant stiffness loss. Unload to the origin."""
    peak = np.maximum(np.maximum(gap, history), onset)
    return np.where(peak >= final, 1., final*(peak-onset)/(peak*(final-onset)))


def run(card: PrintCard, test: OpeningTest):
    from scipy.linalg import solveh_banded
    if test.card_sha256 != case_digest(card):
        raise ValueError("Coupon settings are for a different material card.")
    # One arm along material direction 1, crack plane normal to direction 3.
    n = test.elements
    x = np.linspace(0., test.length_mm, n+1)
    h = test.length_mm/n
    width = test.width_mm
    ei = card.young_mpa[0]*width*test.arm_thickness_mm**3/12
    local = ei/h**3*np.array([
        [12., 6*h, -12., 6*h], [6*h, 4*h*h, -6*h, 2*h*h],
        [-12., -6*h, 12., -6*h], [6*h, 2*h*h, -6*h, 4*h*h]])
    # Lower symmetric band storage. Each node has displacement and rotation.
    beam = np.zeros((4, 2*n+2))
    for e in range(n):
        for j in range(4):
            beam[:4-j, 2*e+j] += local[j:, j]
    bonded = np.maximum(0., np.minimum(x+h/2, test.length_mm)
                        - np.maximum(x-h/2, test.precrack_mm))
    stiffness = 2*test.normal_stiffness_n_mm3*width*bonded
    history = np.zeros_like(x)
    gap = history.copy()
    previous = 0.
    rows = []
    onset, final = test.onset_gap, test.final_gap
    for opening in test.opening_mm:
        rhs = np.zeros(2*n+1)
        rhs[:3] = -beam[1:, 0]*opening/2
        if previous:
            gap *= opening/previous
        for iteration in range(1, 501):
            loss = damage(gap, history, onset, final)
            # Compression closes the crack. Only intact tensile stiffness
            # is available on reopening. The precrack has no springs.
            springs = stiffness*np.where(gap < 0., 1., 1.-loss)
            if np.count_nonzero(springs) < 2:
                raise ValueError("No stable bonded ligament remains. Reduce the opening range.")
            band = beam[:, 1:].copy()
            band[0, 1::2] += springs[1:]
            u = np.r_[opening/2, solveh_banded(band, rhs, lower=True)]
            gap = 2*u[::2]
            updated = damage(gap, history, onset, final)
            traction = stiffness*gap/2*np.where(gap < 0., 1., 1.-updated)
            force = float(local[0] @ u[:4])
            error = max(abs(force-traction.sum()), abs(traction @ x)/test.length_mm,
                        np.abs(traction-springs*gap/2).sum())
            if error <= 1.e-6*max(abs(force), 1.e-8):
                break
        else:
            raise ValueError(f"Opening {opening:g} mm failed equilibrium. Use smaller increments or refine.")
        if not np.all(np.isfinite(u)) or force < 0:
            raise ValueError("Invalid opening solution.")
        history = np.maximum(history, gap)
        previous = opening
        released = float(bonded @ (updated >= 1.))
        rows.append(dict(opening_mm=opening, force_n=force, released_length_mm=released,
                         max_damage=float(updated[bonded > 0].max()), iterations=iteration,
                         balance_error_n=float(error)))
    result = dict(source=test.source, card_sha256=test.card_sha256, input_sha256=case_digest(test),
                  onset_mm=onset, final_gap_mm=final, history=rows,
                  peak_force_n=max(row["force_n"] for row in rows),
                  interface_x_mm=x[bonded > 0].tolist(), final_damage=updated[bonded > 0].tolist(),
                  scope="Symmetric Mode I coupon only. Review arm slenderness, process-zone and increment convergence.")
    if test.measured_force_n is not None:
        errors = np.array([row["force_n"] for row in rows])-test.measured_force_n
        result.update(measured_force_n=test.measured_force_n, rmse_n=float(np.sqrt(np.mean(errors**2))),
                      peak_difference_n=result["peak_force_n"]-max(test.measured_force_n))
    return result
