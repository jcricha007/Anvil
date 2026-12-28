"""Independent beam benchmark contract and closed-form references; no FE solver.

Local x follows the straight beam; local y is its in-plane normal. Rz is positive
counterclockwise. Rectangular height lies along local y and width along local z.
"""
import math
from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator

from .models import Record


class RectangularBeamSection(Record):
    width_m: FiniteFloat = Field(default=.02, ge=1e-5, le=10)
    height_m: FiniteFloat = Field(default=.04, ge=1e-5, le=10)

    @property
    def area_m2(self):
        return self.width_m*self.height_m

    @property
    def bending_inertia_m4(self):
        return self.width_m*self.height_m**3/12

    @property
    def out_of_plane_inertia_m4(self):
        return self.height_m*self.width_m**3/12


class BeamCantilever(Record):
    schema_version: Literal['1.0'] = '1.0'
    kind: Literal['beam_cantilever'] = 'beam_cantilever'
    name: str = Field(default='Beam cantilever benchmark', min_length=1, max_length=200)
    units: Literal['SI'] = 'SI'
    length_m: FiniteFloat = Field(default=1, ge=1e-3, le=1000)
    elements: StrictInt = Field(default=4, ge=2, le=200)
    angle_deg: FiniteFloat = Field(default=0, ge=-180, le=180)
    young_modulus_pa: FiniteFloat = Field(default=70e9, ge=1e6, le=1e13)
    poisson_ratio: FiniteFloat = Field(default=.33, gt=-1, lt=.5)
    section: RectangularBeamSection = Field(default_factory=RectangularBeamSection)
    # MYSTRAN PBAR uses zero for absent transverse shear flexibility.
    shear_factor: FiniteFloat = Field(default=0, ge=0, le=1)
    axial_force_n: FiniteFloat = Field(default=0, ge=-1e9, le=1e9)
    transverse_force_n: FiniteFloat = Field(default=-100, ge=-1e9, le=1e9)
    end_moment_nm: FiniteFloat = Field(default=0, ge=-1e9, le=1e9)

    @model_validator(mode='after')
    def check_benchmark(self):
        if not any((self.axial_force_n, self.transverse_force_n, self.end_moment_nm)):
            raise ValueError('A beam benchmark needs a nonzero force or end moment.')
        if not .1 <= self.length_m/max(self.section.height_m, self.section.width_m) <= 10000:
            raise ValueError('Beam length / maximum section dimension must be between 0.1 and 10000.')
        if self.shear_factor and self.shear_factor < .01:
            raise ValueError('Use zero for Euler–Bernoulli, or a shear factor between 0.01 and 1.')
        # Explicit small-displacement envelope for this linear benchmark only.
        u, v, theta = _local_reference(self, np.linspace(0, self.length_m, 33))
        if max(float(np.max(np.abs(u))), float(np.max(np.abs(v)))) > .05*self.length_m or float(np.max(np.abs(theta))) > .1:
            raise ValueError('Beam loads exceed this benchmark\'s small-displacement/rotation envelope.')
        if _strain_energy(self) < 1e-24:
            raise ValueError('Beam reference energy must be at least 1e-24 J for meaningful output checks.')
        return self

    def basis(self):
        angle = math.radians(self.angle_deg)
        return np.array([[math.cos(angle), math.sin(angle)], [-math.sin(angle), math.cos(angle)]])

    def nodes_m(self):
        return np.linspace(0, self.length_m, self.elements+1)[:, None]*self.basis()[0]


def validated_beam(request):
    return BeamCantilever.model_validate(request.model_dump() if isinstance(request, BeamCantilever) else request)


def _local_reference(b, x):
    E, A, I, L = b.young_modulus_pa, b.section.area_m2, b.section.bending_inertia_m4, b.length_m
    N, P, M = b.axial_force_n, b.transverse_force_n, b.end_moment_nm
    u = N*x/(E*A)
    v = P*x*x*(3*L-x)/(6*E*I)+M*x*x/(2*E*I)
    theta = P*x*(2*L-x)/(2*E*I)+M*x/(E*I)
    if b.shear_factor:
        G = E/(2*(1+b.poisson_ratio))
        v += P*x/(b.shear_factor*G*A)
    return u, v, theta


def _strain_energy(b):
    # Integral [N²/(EA) + (P(L-x)+M)²/(EI) + P²/(kGA)] dx / 2.
    E, A, I, L = b.young_modulus_pa, b.section.area_m2, b.section.bending_inertia_m4, b.length_m
    N, P, M = b.axial_force_n, b.transverse_force_n, b.end_moment_nm
    energy = N*N*L/(E*A)+(P*P*L**3/12+L*(M+P*L/2)**2)/(E*I)
    if b.shear_factor:
        energy += P*P*L/(b.shear_factor*(E/(2*(1+b.poisson_ratio)))*A)
    return energy/2


def beam_reference(request):
    """Closed form at grid positions, not a substitute for running MYSTRAN."""
    b = validated_beam(request)
    x = np.linspace(0, b.length_m, b.elements+1)
    u, v, theta = _local_reference(b, x)
    displacements = np.zeros((len(x), 6))
    displacements[:, :2] = np.column_stack((u, v))@b.basis()
    displacements[:, 5] = theta
    force = np.array([b.axial_force_n, b.transverse_force_n])@b.basis()
    reactions = np.zeros_like(displacements)
    reactions[0, :2] = -force
    reactions[0, 5] = -(b.transverse_force_n*b.length_m+b.end_moment_nm)
    energy = _strain_energy(b)
    return {'kind': 'closed_form_reference', 'theory': 'Timoshenko' if b.shear_factor else 'Euler–Bernoulli',
            'nodes_m': b.nodes_m().tolist(), 'displacement_6dof': displacements.tolist(),
            'spc_force_6dof': reactions.tolist(), 'strain_energy_j': float(energy),
            'section': {'area_m2': b.section.area_m2, 'bending_inertia_m4': b.section.bending_inertia_m4,
                        'out_of_plane_inertia_m4': b.section.out_of_plane_inertia_m4},
            'warnings': ['Closed-form straight cantilever under tip loads only; not an FE solution.',
                         'Linear small displacement; no torsion, buckling, stress recovery or general frames.']}
