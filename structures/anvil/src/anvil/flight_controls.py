"""Fixed and intentionally varied inputs for a retained fluid study."""
from typing import Annotated

from pydantic import Field, FiniteFloat, StringConstraints, model_validator

from .models import Record
from .fitted_case import digest

Hash = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Triple = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Controls(Record):
    aircraft_sha256: Hash
    mechanical_control_sha256: Hash
    solver_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    velocity_m_s: Triple
    ambient_pa: FiniteFloat = Field(gt=0.)
    temperature_k: FiniteFloat = Field(gt=0.)
    density_kg_m3: FiniteFloat = Field(gt=0.)
    boundary_conditions_sha256: Hash
    volume_mesh_sha256: Hash
    mesh_policy_sha256: Hash
    domain_min_m: Triple
    domain_max_m: Triple

    @model_validator(mode="after")
    def bounds(self):
        if any(a >= b for a,b in zip(self.domain_min_m,self.domain_max_m)):
            raise ValueError("Use strictly increasing domain bounds on each axis.")
        return self


def validate_controls(mode, cases):
    supplied = [c.controls is not None for c in cases]
    if not any(supplied) and mode!="domain":
        return
    if not all(supplied):
        raise ValueError("Provide controls for every case in a controlled comparison.")
    varies = {"domain":("domain_min_m","domain_max_m"), "fluid":("volume_mesh_sha256",),
              "structure":(), "envelope":("velocity_m_s","ambient_pa","temperature_k","density_kg_m3")}
    fixed, varied, volumes = set(), set(), set()
    for case in cases:
        data = case.controls.model_dump(mode="json")
        volumes.add(data["volume_mesh_sha256"])
        keys = varies[mode]
        varied.add(digest([data.pop(k) for k in keys]))
        if mode=="domain":
            # Moving an outer boundary changes the volume mesh, even with unchanged sizing.
            data.pop("volume_mesh_sha256")
        elif mode=="fluid":
            data.pop("mesh_policy_sha256")
        fixed.add(digest(data))
    if len(fixed)!=1:
        raise ValueError("A fixed flight input changed. Isolate the requested variable.")
    if mode!="structure" and len(varied)!=len(cases):
        raise ValueError("Duplicate comparison input.")
    if mode=="domain" and len(volumes)!=len(cases):
        raise ValueError("Record the new volume mesh at each outer boundary.")


def check_flow(root, route, reference, controls):
    import numpy as np
    from .fitted_pair import wind
    source = root/"pressure"/"source"
    actual = wind(source, "openfoam" if route=="slipstream" else "su2", reference)
    expected = dict(velocity_m_s=controls.velocity_m_s, density_kg_m3=controls.density_kg_m3,
                    pressure_pa=controls.ambient_pa)
    if route!="slipstream":
        from whisper.adapters.su2 import read_su2_config
        cfg = read_su2_config(source/"inputs/case.cfg")
        actual["temperature_k"] = float(cfg["FREESTREAM_TEMPERATURE"])
        expected["temperature_k"] = controls.temperature_k
    for key,value in expected.items():
        if not np.allclose(value,actual[key],rtol=1.e-6,atol=1.e-8):
            raise ValueError("Declared flight input differs from retained source at "+key)
    return actual
