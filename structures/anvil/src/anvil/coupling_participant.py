"""Standalone worker for the selected preCICE Python environment (no ANVIL import).

Algebraic reference participants only. Run through ANVIL's bounded supervisor.
"""

import json, re, sys, socket
from pathlib import Path
from importlib.metadata import version
import numpy as np
import precice


def runtime():
    info = precice.get_version_information()
    if isinstance(info, bytes):
        info = info.decode("utf-8")
    core = info.split(";")[0]
    binding = version("pyprecice")
    record = None
    # conda-forge 3.4.0 reports 0.0.0 in wheel metadata; use its installed package
    # record explicitly and retain that distinction in the provenance report.
    if binding == "0.0.0":
        for p in Path(sys.prefix, "conda-meta").glob("pyprecice-*.json"):
            if p.stat().st_size > 128 * 1024:
                continue
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("name") == "pyprecice" and d.get("version") == "3.4.0":
                record = {k: d.get(k) for k in ["name", "version", "build", "sha256"]}
                break
    effective = record["version"] if record else binding
    if core != "3.4.0" or effective != "3.4.0":
        raise RuntimeError(
            "This reference requires preCICE core 3.4.0 and Python bindings 3.4.0."
        )
    required = [
        "initialize",
        "advance",
        "finalize",
        "read_data",
        "write_data",
        "requires_writing_checkpoint",
        "requires_reading_checkpoint",
        "is_time_window_complete",
    ]
    if not all(hasattr(precice.Participant, k) for k in required):
        raise RuntimeError(
            "Native binding lacks the required participant lifecycle API."
        )
    transport_ready = True
    transport_error = None
    try:
        interfaces = socket.if_nameindex()
        transport_ready = bool(interfaces)
    except OSError as exc:
        transport_ready = False
        transport_error = str(exc)
    return {
        "socket_transport_ready": transport_ready,
        "socket_transport_error": transport_error,
        "core_version": core,
        "bindings_version": effective,
        "bindings_metadata_version": binding,
        "bindings_conda_record": record,
        "core_build_information": info,
    }


def main(name):
    identity = runtime()
    if name == "probe":
        Path("runtime.json").write_text(
            json.dumps(identity, indent=2) + "\n", encoding="utf-8"
        )
        return
    if name not in {"Loading", "Compliance"}:
        raise ValueError("Unknown reference participant.")
    request = json.loads(Path("request.json").read_text(encoding="utf-8"))
    vertices = np.array([[0.0, 0, 0], [0, 1, 0], [0, 0, 1]])
    if name == "Compliance":
        vertices = vertices[::-1].copy()
    mesh = name + "-Mesh"
    participant = precice.Participant(name, "precice-config.xml", 0, 1)
    ids = participant.set_mesh_vertices(mesh, vertices)
    displacement = np.zeros((3, 3))
    force = np.zeros((3, 3))
    free = np.zeros((3, 3))
    free[:, 0] = request["free_displacement_m"] * (
        1 + 0.25 * vertices[:, 1] + 0.5 * vertices[:, 2]
    )
    loading = name == "Loading"
    write = "Force" if loading else "Displacement"
    read = "Displacement" if loading else "Force"
    initial = request["loading_stiffness_n_m"] * free if loading else displacement
    if participant.requires_initial_data():
        participant.write_data(mesh, write, ids, initial)
    participant.initialize()
    time_s = 0.0
    checkpoint = None
    history = []
    checkpoints = 0
    rollbacks = 0
    iterations = 0
    while participant.is_coupling_ongoing():
        if participant.requires_writing_checkpoint():
            checkpoint = (time_s, displacement.copy(), force.copy())
            checkpoints += 1
        dt = min(request["time_window_s"], participant.get_max_time_step_size())
        incoming = participant.read_data(mesh, read, ids, dt)
        if loading:
            displacement = incoming
            force = request["loading_stiffness_n_m"] * (free - displacement)
            outgoing = force
        else:
            force = incoming
            displacement = force / request["structural_stiffness_n_m"]
            outgoing = displacement
        participant.write_data(mesh, write, ids, outgoing)
        participant.advance(dt)
        time_s += dt
        iterations += 1
        if participant.requires_reading_checkpoint():
            if checkpoint is None:
                raise RuntimeError("Missing rollback checkpoint.")
            time_s, displacement, force = (
                checkpoint[0],
                checkpoint[1].copy(),
                checkpoint[2].copy(),
            )
            rollbacks += 1
        elif participant.is_time_window_complete():
            history.append(
                {
                    "time_s": time_s,
                    "displacement_m": displacement.tolist(),
                    "force_n": force.tolist(),
                }
            )
        if iterations > 2200:
            raise RuntimeError("Reference exceeded its iteration budget.")
    participant.finalize()
    result = {
        **identity,
        "participant": name,
        "vertices_m": vertices.tolist(),
        "history": history,
        "checkpoints": checkpoints,
        "rollbacks": rollbacks,
        "iterations": iterations,
        "finalized": True,
    }
    Path(name + ".json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main(sys.argv[1])
