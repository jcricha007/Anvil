"""Additional installed studies run in the existing isolated worker."""
from .fitted_case import digest


def run(view, request, progress):
    from . import fitted_clamp, fitted_routes
    from . import fitted_envelopes, fitted_modes, fitted_sections
    from . import fitted_damage, fitted_validation
    from . import fitted_correlation
    from . import fitted_vibration, fitted_heat
    from . import fitted_dynamics
    from . import fitted_environment, thermal_measurements
    from . import fitted_pressure_review
    from . import fitted_feedback, retained_review
    from . import fitted_modal_test, modal_repeat
    modes = {"failure": fitted_damage.failure, "fatigue": fitted_damage.fatigue,
             "joint_fit": fitted_correlation.fit, "joint_check": fitted_correlation.check,
             "measurements": fitted_validation.run, "benchmark": fitted_validation.run,
             "clamp": fitted_clamp.run, "routes": fitted_routes.run,
             "materials": fitted_sections.run, "campaign": fitted_envelopes.run,
             "modes": fitted_modes.run,
             "vibration": fitted_vibration.run,
             "modal_test": fitted_modal_test.run, "modal_repeat": modal_repeat.run,
             "loaded_sweep": fitted_dynamics.sweep, "pulse": fitted_dynamics.pulse,
             "thermal": fitted_heat.run,
             "environment": fitted_environment.run, "thermal_check": thermal_measurements.run,
             "pressure_balance": fitted_pressure_review.run,
             "retained_flights": retained_review.flights,
             "wall_replay": retained_review.replay,
             "feedback": fitted_feedback.run,
             "buckling": lambda v, s, p: fitted_modes.run(v, s, p, buckling=True)}
    key = request["study"]
    if key not in modes or not request.get("report") or not request.get("pin"):
        raise ValueError("Choose a study on a reviewed solution.")
    data = dict(format="anvil-installed-review-v1", study=key,
                pin=request["pin"], report=request["report"], inputs=request["inputs"])
    if key in ("benchmark", "measurements") and bool(data["inputs"]) != (key == "measurements"):
        raise ValueError("Select the matching validation operation.")
    data["results"] = modes[key](view, data["inputs"], progress)
    from .fitted_identity import identities
    data["baseline"] = identities(view)
    data["assumptions"] = {
        "joint_fit": "Initial signed branch with fixture compliance removed. No hardware correlation yet.",
        "joint_check": "Independent specimen. Two-sensor small-angle estimate. Slip flag is a residual screen.",
        "clamp": "Single elastic bond with constant clamp preload, closure and Coulomb slip.",
        "routes": "Topological loss and bounding box checks. Resolve geometry conflicts in HELIX.",
        "materials": "Straight C3D4 or C3D10 static trial. Laminate transverse Poisson coupling is zero.",
        "campaign": "Linear combinations. Each envelope value retains its own governing case.",
        "pressure_balance": "Steady wall pressure only. Restrained linear superposition on one reviewed mesh.",
        "retained_flights": "Retained comparison only. Check reviewer-supplied controls.",
        "wall_replay": "Retained pressure replies. No live CFD or flight qualification.",
        "feedback": "Sensitivity to an assumed pressure change per metre of outward motion. No live CFD.",
        "modes": "Restrained, undamped. Installed CG point masses omit rotary inertia.",
        "vibration": "Harmonic multiplier on the full fixed load vector. Constant modal damping. Sampled peaks only.",
        "modal_repeat": "Two acquisitions on the same restrained specimen. Review unmatched or ambiguous modes.",
        "modal_test": "Signed, real, isolated test modes. Positive peaks from free decay. Sensor mass must be modeled separately.",
        "loaded_sweep": "Proportional phasors about solid prestress. Linear joints and fixed load direction.",
        "pulse": "Incremental response from rest. Linear interpolation between input samples. Sampled peaks only.",
        "thermal": "Isotropic conduction and incremental thermal stress only. Fixed sinks, constant contacts and properties.",
        "thermal_check": "Signed probe errors and independent joint coupons with uncertainty bounds.",
        "environment": "Thermal stress only. Linear elasticity, constant contacts, exposed faces radiate to large surroundings.",
        "buckling": "Proportional solid stress with linear joints. Check mode and mesh sensitivity.",
        "failure": "In-plane maximum stress or supplied Tsai-Wu interaction by ply. No delamination or stiffness degradation.",
        "fatigue": "Fully reversed proportional equivalent amplitude. Linear Miner sum over supplied blocks.",
        "measurements": "Signed displacements in installed axes. Tolerances are supplied by the reviewer.",
        "benchmark": "Independent 10 mm cube, E = 2 GPa, zero Poisson ratio, 400 N axial traction."
    }[key]
    return dict(data=data, sha256=digest(data))
