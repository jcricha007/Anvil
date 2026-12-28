"""Portable thermoelastic evidence, including the original checked thermal run."""

from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import uuid4
import csv
import hashlib
import io
import json
import re
import shutil
import stat
import zipfile
import numpy as np
from .beam_archives import _bytes
from .models import CaseError
from .mystran_native import MAX_FILE_BYTES, MAX_WORK_BYTES
from .nonlinear_archives import _outside
from .thermal_solid_archives import read_thermal_solid_run
from .thermoelastic_solids import ThermoelasticCase, render_thermoelastic_deck, validate_thermal_transfer
from .thermoelastic_results import thermoelastic_result


def thermal_source_bytes(case, directory):
    source = read_thermal_solid_run(directory)
    root = source["directory"]
    files = {name: _bytes(root/name) for name in ["run.json", *source["report"]["files"]]}
    validate_thermal_transfer(case, source, files["run.json"])
    if any(hashlib.sha256(files[name]).hexdigest() != digest for name, digest in source["report"]["files"].items()):
        raise CaseError("Thermal source changed during transfer capture.")
    return files


def read_thermal_source(data, case):
    """No compression, links, traversal or unbounded extraction; replay without a solver."""
    if len(data) > MAX_FILE_BYTES:
        raise CaseError("Embedded thermal source exceeds the per-file archive budget.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive, TemporaryDirectory(prefix="anvil-thermal-source-") as temp:
            infos = archive.infolist()
            if not 1 <= len(infos) <= 65 or len({i.filename for i in infos}) != len(infos):
                raise CaseError("Duplicate or excessive thermal source members.")
            total = 0
            for entry in infos:
                parts = PurePosixPath(entry.filename).parts
                total += entry.file_size
                if (entry.filename != "/".join(parts) or not 1 <= len(parts) <= 3
                        or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p) for p in parts)
                        or entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16)
                        or entry.compress_type != zipfile.ZIP_STORED or entry.flag_bits & 1
                        or entry.file_size > MAX_FILE_BYTES or total > MAX_WORK_BYTES):
                    raise CaseError("Unsafe or oversized embedded thermal evidence.")
                path = Path(temp)/entry.filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(entry))
            source = read_thermal_solid_run(temp)
            validate_thermal_transfer(case, source, _bytes(Path(temp)/"run.json", 128*1024))
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError) as exc:
        raise CaseError("Invalid embedded thermal archive.") from exc


def write_thermal_source(path, case, evidence):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in sorted(evidence.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = (stat.S_IFREG | 0o600) << 16
            archive.writestr(info, data)
    payload = stream.getvalue()
    read_thermal_source(payload, case)
    Path(path).write_bytes(payload)


def read_thermoelastic_run(directory):
    from .solid_archives import _read_static_run
    from .thermoelastic_replay import same_thermoelastic_result

    loaded = _read_static_run(directory, case_type=ThermoelasticCase,
        render_deck=render_thermoelastic_deck, check_result=thermoelastic_result,
        kind="thermoelastic_solid_run", compare_result=same_thermoelastic_result)
    root = loaded["directory"].resolve()
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise CaseError("Linked thermoelastic archive artifact.")
        if path.is_file() and path != root/"run.json":
            actual.add(path.relative_to(root).as_posix())
    if actual != loaded["report"]["files"].keys() or "thermal-source.zip" not in actual:
        raise CaseError("Thermoelastic inventory must cover every artifact and its thermal source.")
    read_thermal_source(_bytes(root/"thermal-source.zip"), loaded["case"])
    loaded["directory"] = root
    return loaded


def checked_thermoelastic_snapshot(directory, expected_report=None):
    loaded = read_thermoelastic_run(directory)
    if expected_report is not None and expected_report != loaded["report"]:
        raise CaseError("Thermoelastic archive changed since review; reopen it.")
    return loaded


def export_thermoelastic_csv(directory, output, *, expected_report=None):
    loaded = checked_thermoelastic_snapshot(directory, expected_report)
    case, result = loaded["case"], loaded["result"]
    parent = _outside(directory, output)
    parent.mkdir(parents=True, exist_ok=True)
    stage = parent/(".thermoelastic-csv-"+uuid4().hex)
    stage.mkdir()
    try:
        with (stage/"nodes.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["node_zero_based", "x_m", "y_m", "z_m", "temperature_k", "ux_m", "uy_m", "uz_m", "rx_n", "ry_n", "rz_n"])
            for n, xyz in enumerate(case.mesh.nodes):
                writer.writerow([n, *xyz, case.temperature_k[n], *result["displacement_m"][n], *result["reaction_n"][n]])
        with (stage/"integration-points.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            components = ["xx", "yy", "zz", "xy", "yz", "zx"]
            writer.writerow(["body", "element_zero_based", "gauss_point_one_based", "temperature_k"]
                + ["stress_"+c+"_pa" for c in components]
                + [kind+"_engineering_strain_"+c for kind in ("total", "thermal", "elastic") for c in components])
            for e, body in enumerate(result["element_body_index"]):
                for q in range(4):
                    writer.writerow([case.bodies[body].name, e, q+1, result["ip_temperature_k"][e][q],
                        *result["ip_stress_pa"][e][q], *result["ip_total_strain_engineering"][e][q],
                        *result["ip_thermal_strain_engineering"][e][q], *result["ip_elastic_strain_engineering"][e][q]])
        summary = {key: result[key] for key in ("request_sha256", "thermal_request_sha256", "thermal_report_sha256",
            "reference_temperature_k", "bodies", "bonds", "errors", "error_limits", "checks", "strain_energy_j",
            "native_strain_energy_j", "thermal_strain_work_j", "external_work_j", "warnings")}
        (stage/"summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        target = parent/("thermoelastic-csv-"+uuid4().hex[:12])
        stage.rename(target)
        return target
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def export_thermoelastic_vtu(directory, output, *, expected_report=None):
    from .solid_viewer import solid_grid

    loaded = checked_thermoelastic_snapshot(directory, expected_report)
    c, r = loaded["case"], loaded["result"]
    path = _outside(directory, output)
    if path.suffix.lower() != ".vtu" or path.exists():
        raise CaseError("Choose a new .vtu file outside the immutable archive.")
    grid = solid_grid(c)
    for key in ("temperature_k", "displacement_m", "reaction_n"):
        grid.point_data[key] = np.asarray(r[key])
    grid.cell_data["body_index_zero_based"] = r["element_body_index"]
    for key in ("ip_stress_pa", "ip_total_strain_engineering", "ip_thermal_strain_engineering", "ip_elastic_strain_engineering"):
        grid.cell_data[key+"_xx_yy_zz_xy_yz_zx"] = np.asarray(r[key]).reshape(-1, 24)
    grid.cell_data["ip_temperature_k"] = np.asarray(r["ip_temperature_k"])
    grid.cell_data["ip_von_mises_pa"] = np.asarray(r["ip_von_mises_pa"])
    for key in ("request_sha256", "thermal_request_sha256", "thermal_report_sha256"):
        grid.field_data[key] = [r[key]]
    grid.field_data["body_names"] = [b.name for b in c.bodies]
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(".thermoelastic-"+uuid4().hex+".vtu")
    try:
        grid.save(stage)
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)
    return path
