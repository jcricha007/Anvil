"""Checked native assembly replay and exports with explicit material/bond IDs."""

import csv
import json
from pathlib import Path
import shutil
from uuid import uuid4
from .assemblies import BondedAssemblyCase, render_assembly_deck
from .assembly_results import assembly_result
from .solid_archives import _read_static_run
from .nonlinear_archives import _outside
from .models import CaseError


def read_assembly_run(directory):
    loaded = _read_static_run(directory, case_type=BondedAssemblyCase,
                              render_deck=render_assembly_deck, check_result=assembly_result,
                              kind="bonded_assembly_run")
    root = loaded["directory"].resolve()
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked assembly archive artifact.")
        if path.is_file() and path != root / "run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != loaded["report"]["files"].keys():
        raise CaseError("Assembly inventory does not cover every artifact.")
    loaded["directory"] = root
    return loaded


def checked_assembly_snapshot(directory, expected_report=None):
    loaded = read_assembly_run(directory)
    if expected_report is not None and expected_report != loaded["report"]:
        raise CaseError("Assembly archive changed since review; reopen it.")
    return loaded


def export_assembly_csv(directory, output, *, expected_report=None):
    loaded = checked_assembly_snapshot(directory, expected_report)
    case, result = loaded["case"], loaded["result"]
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent / (".assembly-csv-" + uuid4().hex)
    stage.mkdir()
    try:
        with (stage / "nodes.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["node_zero_based", "x_m", "y_m", "z_m", "ux_m", "uy_m", "uz_m", "rx_n", "ry_n", "rz_n"])
            for i, xyz in enumerate(case.mesh.nodes):
                w.writerow([i, *xyz, *result["displacement_m"][i], *result["reaction_n"][i]])
        with (stage / "integration-points.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["body", "material", "element_zero_based", "gauss_point_one_based",
                        "sxx_pa", "syy_pa", "szz_pa", "sxy_pa", "syz_pa", "szx_pa", "von_mises_pa"])
            for e, values in enumerate(result["ip_stress_pa"]):
                body = case.bodies[result["element_body_index"][e]]
                for q, stress in enumerate(values):
                    w.writerow([body.name, body.material.name, e, q+1, *stress, result["ip_von_mises_pa"][e][q]])
        with (stage / "bond-node-forces.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["bond", "body_a", "body_b", "node_zero_based", "a_fx_n", "a_fy_n", "a_fz_n", "b_fx_n", "b_fy_n", "b_fz_n"])
            for bond in result["bonds"]:
                for node, a, b in zip(bond["nodes"], bond["node_force_on_a_n"], bond["node_force_on_b_n"]):
                    w.writerow([bond["name"], bond["body_a"], bond["body_b"], node, *a, *b])
        (stage / "summary.json").write_text(json.dumps(dict(
            kind="bonded_assembly_csv", request_sha256=result["request_sha256"],
            checks=result["checks"], bodies=result["bodies"],
            bonds=[{k:v for k,v in b.items() if k not in {"nodes", "node_force_on_a_n", "node_force_on_b_n"}}
                   for b in result["bonds"]], moment_origin_m=result["moment_origin_m"],
            warnings=result["warnings"],
        ), indent=2, allow_nan=False)+"\n", encoding="utf-8")
        target = parent / ("assembly-csv-" + uuid4().hex[:12])
        stage.rename(target)
        return target
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def export_assembly_vtu(directory, output, *, expected_report=None):
    import numpy as np
    from .solid_viewer import solid_grid

    loaded = checked_assembly_snapshot(directory, expected_report)
    case, result = loaded["case"], loaded["result"]
    path = _outside(directory, output)
    if path.suffix.lower() != ".vtu" or path.exists():
        raise CaseError("Choose a new .vtu file outside the immutable archive.")
    grid = solid_grid(case)
    grid.point_data["displacement_m"] = np.asarray(result["displacement_m"])
    grid.point_data["reaction_n"] = np.asarray(result["reaction_n"])
    grid.cell_data["body_index_zero_based"] = result["element_body_index"]
    # Retain all four IP values per cell; no stress is mapped to mesh nodes.
    grid.cell_data["ip_stress_pa_xx_yy_zz_xy_yz_zx"] = np.asarray(result["ip_stress_pa"]).reshape(-1, 24)
    grid.cell_data["ip_von_mises_pa"] = np.asarray(result["ip_von_mises_pa"])
    grid.field_data["body_names"] = [body.name for body in case.bodies]
    grid.field_data["request_sha256"] = [result["request_sha256"]]
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".assembly-" + uuid4().hex + ".vtu")
    try:
        grid.save(stage)
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
