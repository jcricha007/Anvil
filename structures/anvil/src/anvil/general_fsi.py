"""One quasi-static 3D equilibrium window, with explicit trial/commit semantics.

This is a geometry-independent serial fixed-point driver, not a transient solver
or a preCICE substitute. Native participants restore the immutable reference on
every evaluation. A solver exit alone never accepts a coupling iteration.
"""
from typing import Literal
import time
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt
from .models import Record


class GeneralFSISettings(Record):
    schema_version: Literal[1] = 1
    regime: Literal['quasi_static_pressure'] = 'quasi_static_pressure'
    region: str = Field(min_length=1, max_length=80)
    max_iterations: StrictInt = Field(default=30, ge=2, le=50)
    relaxation: FiniteFloat = Field(default=.5, gt=0, le=1)
    relative_tolerance: FiniteFloat = Field(default=1e-5, gt=0, le=1e-3)
    displacement_absolute_m: FiniteFloat = Field(default=1e-9, gt=0, le=1e-6)
    force_absolute_n: FiniteFloat = Field(default=1e-6, gt=0, le=.01)
    max_displacement_fraction: FiniteFloat = Field(default=.001, gt=0, le=.01)
    solver_timeout_s: FiniteFloat = Field(default=120, gt=0, le=600)
    total_timeout_s: FiniteFloat = Field(default=1800, gt=0, le=7200)
    output_limit_mib: StrictInt = Field(default=1024, ge=128, le=2048)


GENERAL_FSI_DEFAULTS = dict(pressure_bundle='', solid_case='', recipe='', region='',
    su2_cfd='', su2_def='', calculix='', output='', max_iterations='30', relaxation='0.5')


def validate_general_fsi_document(value):
    """Bounded saved editor fields; incomplete input is a draft, never a run."""
    import json
    if (type(value) is not dict or set(value)!={'format','version','fields'} or
            value['format']!='anvil-general-fsi-draft' or type(value['version']) is not int or value['version']!=1):
        raise ValueError('Unsupported general FSI draft.')
    fields=value['fields']
    if (type(fields) is not dict or set(fields)!=set(GENERAL_FSI_DEFAULTS) or
            any(type(v) is not str or len(v)>2048 or '\x00' in v for v in fields.values()) or
            len(json.dumps(value).encode('utf-8'))>32*1024):
        raise ValueError('General FSI drafts require bounded named text fields.')
    return dict(format=value['format'],version=1,fields=dict(fields))


def field(value, shape=None):
    a = np.asarray(value, dtype=float)
    if (a.ndim != 2 or a.shape[1] != 3 or not len(a) or
            (shape is not None and a.shape != shape) or not np.isfinite(a).all()):
        raise ValueError('Interface fields must be finite, ordered, nonempty N by 3 arrays.')
    return a


def residuals(displacement_in, displacement_out, force, previous_force, settings):
    """Displacement compatibility AND successive native force convergence."""
    s = GeneralFSISettings.model_validate(settings)
    u = field(displacement_in); v = field(displacement_out, u.shape)
    f = field(force, u.shape)
    if previous_force is None:
        return dict(passed=False, displacement_error_m=float(np.linalg.norm(v-u)),
                    force_error_n=None, displacement_limit_m=None, force_limit_n=None)
    p = field(previous_force, u.shape)
    with np.errstate(over='ignore',invalid='ignore'):
        du = float(np.linalg.norm(v-u)); df = float(np.linalg.norm(f-p))
        ul = s.displacement_absolute_m + s.relative_tolerance * max(float(np.linalg.norm(u)), float(np.linalg.norm(v)))
        fl = s.force_absolute_n + s.relative_tolerance * max(float(np.linalg.norm(f)), float(np.linalg.norm(p)))
    if not np.isfinite([du, df, ul, fl]).all():
        raise ValueError('Overflow in interface equilibrium assessment.')
    return dict(passed=bool(du <= ul and df <= fl), displacement_error_m=du,
                force_error_n=df, displacement_limit_m=ul, force_limit_n=fl)


def iterate(settings, *, initial, length_m, fluid, solid, restore, record,
            checkpoint=lambda: None):
    """Pure protocol; callbacks must return numerically checked native fields.

    The checkpoint is the reference state, not the previous rejected geometry.
    Iteration IDs never rewind. Only a converged final row can be committed.
    No time increment is implied by this equilibrium window.
    """
    s = GeneralFSISettings.model_validate(settings)
    u = field(initial).copy()
    if not np.isfinite(length_m) or length_m <= 0:
        raise ValueError('Positive finite reference length required.')
    limit = s.max_displacement_fraction * length_m
    previous = None
    for index in range(1, s.max_iterations+1):
        checkpoint(); restore()
        if np.linalg.norm(u, axis=1).max() > limit:
            raise ValueError('Trial interface displacement exceeds the small-displacement limit.')
        f = field(fluid(u.copy(), index), u.shape)
        checkpoint()
        v = field(solid(f.copy(), index), u.shape)
        if np.linalg.norm(v, axis=1).max() > limit:
            raise ValueError('Native interface displacement exceeds the small-displacement limit.')
        checks = residuals(u, v, f, previous, s)
        row = dict(iteration=index, displacement_in_m=u.tolist(), displacement_out_m=v.tolist(),
                   force_n=f.tolist(), checks=checks, accepted=checks['passed'],
                   restored_reference=True)
        record(row); checkpoint()
        if checks['passed']:
            return row
        previous = f.copy()
        u = u + s.relaxation * (v-u)
    raise RuntimeError('Native participants completed but interface equilibrium did not converge.')


class Budget:
    """A cancellation token shared with each owned native process."""
    def __init__(self, settings, root, cancel=None):
        self.settings = settings; self.root = root; self.cancel = cancel
        self.start = time.monotonic(); self.reason = None; self.last_evidence_scan = float('-inf')

    def is_set(self):
        from .fsi_native import scan_budget
        if self.cancel is not None and self.cancel.is_set():
            self.reason = 'canceled'
        elif time.monotonic()-self.start > self.settings.total_timeout_s:
            self.reason = 'deadline'
        elif time.monotonic()-self.last_evidence_scan>=1.0:
            try:
                scan_budget(self.root, self.settings.output_limit_mib*1024**2, 20000)
            except ValueError:
                self.reason = 'evidence budget'
            finally:
                self.last_evidence_scan=time.monotonic()
        return self.reason is not None

    def check(self, *, force_evidence=False):
        if force_evidence:self.last_evidence_scan=float('-inf')
        if self.is_set():
            if self.reason == 'canceled': raise InterruptedError('General FSI canceled.')
            if self.reason == 'deadline': raise TimeoutError('General FSI wall-time limit exceeded.')
            raise ValueError('General FSI evidence budget exceeded.')

    def remaining_solver_time(self):
        self.check()
        return min(self.settings.solver_timeout_s,
                   self.settings.total_timeout_s-(time.monotonic()-self.start))
