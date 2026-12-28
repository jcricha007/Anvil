"""Thin adapter for the pinned upstream SolidsPy API; no ANVIL FE solver."""

from importlib.metadata import PackageNotFoundError, version
import warnings

import numpy as np

from ..models import AnalysisCase, AnalysisResult, SolveError


class SolidsPyBackend:
    def solve(self, case: AnalysisCase) -> AnalysisResult:
        try:
            installed = version("solidspy")
            if installed != "1.1.0.post1":
                raise SolveError(f"SolidsPy {installed} is unverified; install solidspy==1.1.0.post1.")
            from solidspy import assemutil, femutil, solutil
            from scipy.sparse.linalg import MatrixRankWarning
        except (ImportError, PackageNotFoundError) as exc:
            raise SolveError('SolidsPy backend unavailable. Install: python -m pip install -e ".[solidspy]"') from exc

        points = np.asarray(case.nodes, dtype=float)
        triangles = np.asarray(case.triangles, dtype=int)
        n = len(points)
        # Normalization avoids upstream's absolute Jacobian tolerance at small SI sizes.
        # 2D unit-thickness stiffness is invariant under uniform coordinate scaling.
        length = float(np.ptp(points, axis=0).max())
        scaled = (points - points.min(axis=0))/length
        nodes = np.column_stack((np.arange(n), scaled))
        elements = np.column_stack((np.arange(len(triangles)), np.full(len(triangles), 3),
                                    np.zeros(len(triangles), dtype=int), triangles))
        mats = np.array([[case.material.young_modulus_pa, case.material.poisson_ratio]])
        fixed = np.zeros((n, 2), dtype=bool)
        force = np.zeros((n, 2))
        for c in case.constraints:
            fixed[c.node] |= (c.ux, c.uy)
        for load in case.loads:
            # Accumulate repeated loads; upstream loadasem overwrites duplicates.
            force[load.node] += (load.fx_n, load.fy_n)
        free = ~fixed.ravel()
        try:
            op, _, neq = assemutil.DME(np.zeros((n, 2), dtype=int), elements)
            stiffness, _ = assemutil.assembler(elements, mats, nodes, neq, op)
            stiffness = stiffness*case.thickness_m
            reduced = stiffness[free][:, free].tocsr()
            displacement = np.zeros(2*n)
            if free.any():
                with warnings.catch_warnings():
                    warnings.simplefilter("error", MatrixRankWarning)
                    displacement[free] = solutil.static_sol(reduced, force.ravel()[free])
            if not np.isfinite(displacement).all():
                raise SolveError("Nonfinite displacement; check mesh connectivity and supports.")
            residual = stiffness @ displacement - force.ravel()
            force_scale = max(float(np.linalg.norm(force)), np.finfo(float).tiny)
            relative = float(np.linalg.norm(residual[free])/force_scale)
            if not np.isfinite(relative) or relative > 1e-7:
                raise SolveError(f"Free-DOF equilibrium failed (relative residual {relative:.3g}).")
            reaction = np.where(fixed.ravel(), residual, 0).reshape(n, 2)
            displacement = displacement.reshape(n, 2)
            strain, stress = [], []
            constitutive = femutil.umat(mats[0])
            for tri in triangles:
                _, gradient, _ = femutil.elast_diff_2d(1/3, 1/3, scaled[tri], femutil.shape_tri3)
                eps = gradient @ displacement[tri].ravel()/length
                strain.append(eps)
                stress.append(constitutive @ eps)
        except SolveError:
            raise
        except (ValueError, RuntimeError, ArithmeticError, MatrixRankWarning) as exc:
            raise SolveError(f"SolidsPy could not solve this mesh: {exc}") from exc
        stress = np.asarray(stress)
        sx, sy, tau = stress.T
        vm = np.sqrt(np.maximum(0, sx*sx - sx*sy + sy*sy + 3*tau*tau))
        total = force + reaction
        balance = float(np.linalg.norm(total.sum(axis=0))/max(float(np.linalg.norm(force, axis=1).sum()),
                                                             np.finfo(float).tiny))
        centered = points - points.mean(axis=0)
        moment = np.sum(centered[:, 0]*total[:, 1] - centered[:, 1]*total[:, 0])
        moment_scale = max(length*float(np.linalg.norm(force, axis=1).sum()), np.finfo(float).tiny)
        moment_balance = float(abs(moment)/moment_scale)
        if not np.isfinite(stress).all() or not np.isfinite([balance, moment_balance]).all():
            raise SolveError("Nonfinite recovered stress or equilibrium check.")
        if max(balance, moment_balance) > 1e-7:
            raise SolveError("Global force or moment equilibrium failed.")
        notes = ["Linear elastic plane stress; small displacements; uniform isotropic material and thickness.",
                 "TRI3 stresses are constant per element and are not smoothed; check mesh convergence."]
        maximum = float(np.linalg.norm(displacement, axis=1).max())
        if maximum > 0.05*length:
            notes.append("Displacement exceeds 5% of model span; small-displacement assumptions may be invalid.")
        from ..io import case_digest
        from .. import __version__
        return AnalysisResult(case_sha256=case_digest(case), case_name=case.name,
                              backend="solidspy", backend_version=installed, application_version=__version__,
                              displacement_m=displacement.tolist(), reaction_n=reaction.tolist(),
                              element_strain=np.asarray(strain).tolist(), element_stress_pa=stress.tolist(),
                              element_von_mises_pa=vm.tolist(), max_displacement_m=maximum,
                              max_von_mises_pa=float(vm.max()),
                              strain_energy_j=float(0.5*np.sum(displacement*force)),
                              free_residual_relative=relative, force_balance_relative=balance,
                              moment_balance_relative=moment_balance, warnings=notes)
