"""Isolated Gmsh 4.15.2 meshing; explicit Gmsh -> CalculiX quadratic order."""

import hashlib, json, math, shutil, sys
from pathlib import Path
from .solids import SolidMesh, MAX_SOLID_NODES, MAX_SOLID_ELEMENTS
from .mesh_refinement import RefinedBoxGeometry, geometry_recipe, refinement_evidence
from .models import CaseError
from .io import write_json_record
from .engineering_runs import new_run, seal_run
from .mystran_native import _execute, NativeCheckError
from .native_workspace import native_workspace


def _mesh_workspace(archive, report, *, short_path=None):
    return native_workspace(
        archive,
        report,
        short_path=short_path,
        root_env="ANVIL_GMSH_WORK_ROOT",
        directory_name="anvil-gmsh",
    )


def mesh_solid(
    request,
    output="runs",
    *,
    step_file=None,
    cad_file=None,
    body_index=None,
    heal=False,
    timeout_s=120,
    cancel_event=None,
    expected_cad_sha256=None,
    _inspect_only=False,
    preview=False,
    progress_path=None,
):
    request = geometry_recipe(request)
    refined = isinstance(request, RefinedBoxGeometry)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 3600:
        raise CaseError("Meshing timeout must be in (0, 3600] seconds.")
    folder = new_run(request, output, "solid-mesh")
    report = {"kind": "refined_box_mesh" if refined else "solid_mesh", "passed": False}
    try:
        from .cad_import import CAD_FILES, CadOptions, source_file

        is_cad = request.shape in CAD_FILES
        if is_cad:
            if step_file and cad_file:
                raise CaseError("Choose one CAD source file.")
            source, _ = source_file(cad_file or step_file, request.shape)
            (folder / CAD_FILES[request.shape]).write_bytes(source.read_bytes())
            if (
                expected_cad_sha256 is not None
                and hashlib.sha256(
                    (folder / CAD_FILES[request.shape]).read_bytes()
                ).hexdigest()
                != expected_cad_sha256
            ):
                raise CaseError(
                    "CAD source changed after inspection; inspect and select its body again."
                )
            write_json_record(
                CadOptions(body_index=body_index, heal=heal),
                folder / "cad-options.json",
            )
            if _inspect_only:
                (folder / "inspect-only").write_text("preview" if preview else "1", encoding="ascii")
        elif step_file or cad_file or body_index is not None or heal or _inspect_only:
            raise CaseError("CAD import options require STEP, IGES or BREP geometry.")
        with _mesh_workspace(folder, report) as execution:
            if execution != folder:
                shutil.copyfile(folder / "request.json", execution / "request.json")
                if is_cad:
                    name = CAD_FILES[request.shape]
                    shutil.copyfile(folder / name, execution / name)
                    shutil.copyfile(
                        folder / "cad-options.json", execution / "cad-options.json"
                    )
                    if _inspect_only:
                        shutil.copyfile(
                            folder / "inspect-only", execution / "inspect-only"
                        )
            if progress_path is not None:
                progress_path(execution / "mesh-progress.json")
            _execute(
                [sys.executable, "-m", "anvil.solid_meshing", str(execution)],
                execution,
                timeout_s,
                "mesh",
                solver_name="Gmsh",
                cancel_event=cancel_event,
            )
        if _inspect_only:
            info = json.loads(
                (folder / "cad-inspection.json").read_text(encoding="utf-8")
            )
            report.update(
                passed=True, body_count=info["body_count"], status="inspected"
            )
            return folder
        mesh = SolidMesh.model_validate_json(
            (folder / "mesh.json").read_text(encoding="utf-8")
        )
        if refined:
            evidence = refinement_evidence(mesh, request)
            (folder / "quality.json").write_text(json.dumps(evidence, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        report.update(
            passed=True,
            nodes=len(mesh.nodes),
            elements=len(mesh.tetrahedra),
            provenance=mesh.provenance,
        )
        return folder
    except Exception as exc:
        message = str(exc)
        # Native stderr is preserved in full; show the worker's concise failure
        # reason in the desktop instead of only a process exit code.
        detail = folder / "mesh-error.json"
        if (
            detail.is_file()
            and not detail.is_symlink()
            and detail.stat().st_size <= 16384
        ):
            try:
                reason = json.loads(detail.read_text(encoding="utf-8")).get("error")
                if isinstance(reason, str):
                    message += ": " + reason[:2000]
            except (ValueError, OSError, AttributeError):
                pass
        report["error"] = message
        raise NativeCheckError("3D meshing failed: " + message, folder) from exc
    finally:
        seal_run(folder, report)


def _stage(folder, stage, **details):
    (folder / "mesh-progress.json").write_text(
        json.dumps({"stage": stage, **details}, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _check_mesh_budget(gmsh, *, quadratic=False):
    types, _, connectivity = gmsh.model.mesh.getElements(3)
    expected, size = (11, 10) if quadratic else (4, 4)
    if list(types) != [expected]:
        raise CaseError("Only tetrahedral volume meshes are supported.")
    count = len(connectivity[0]) // size
    nodes = len(gmsh.model.mesh.getNodes()[0])
    if count > MAX_SOLID_ELEMENTS or nodes > MAX_SOLID_NODES:
        raise CaseError(
            f"Mesh has {nodes} nodes and {count} tetrahedra; this release supports "
            f"at most {MAX_SOLID_NODES:,} nodes / {MAX_SOLID_ELEMENTS:,} C3D10 elements. Increase mesh size, "
            "remove small CAD details, or import a simpler single solid."
        )


def _generate(folder):
    from importlib.metadata import version

    if version("gmsh") != "4.15.2":
        raise CaseError("3D meshing requires gmsh==4.15.2.")
    import gmsh

    recipe = geometry_recipe(json.loads((folder / "request.json").read_text(encoding="utf-8")))
    refinement = recipe if isinstance(recipe, RefinedBoxGeometry) else None
    r = refinement.base_geometry() if refinement else recipe
    gmsh.initialize(["anvil-solid", "-nopopup"], readConfigFiles=False, run=False)
    gmsh.option.setNumber("General.NumThreads", 1)
    try:
        gmsh.model.add("solid")
        occ = gmsh.model.occ
        if r.shape == "box":
            occ.addBox(0, 0, 0, r.length_m, r.width_m, r.height_m)
        elif r.shape == "cylinder":
            occ.addCylinder(0, 0, 0, r.length_m, 0, 0, r.radius_m)
        else:
            from .cad_import import load_cad, select_body

            _stage(folder, "importing_cad")
            options, info = load_cad(gmsh, r, folder)
            if (folder / "inspect-only").exists():
                _cad_artifact(gmsh, folder, info)
                if (folder / "inspect-only").read_text(encoding="ascii") == "preview":
                    _stage(folder, "tessellating_cad")
                    try:
                        from .cad_preview import export_preview
                        export_preview(gmsh, folder, info)
                    except Exception as exc:
                        # A display failure must not invalidate a successful inspection.
                        (folder / "preview-error.txt").write_text(str(exc)[:300], encoding="utf-8")
                return
            selected_body = select_body(gmsh, options, info)
            _cad_artifact(gmsh, folder, info)
        occ.synchronize()
        vol = gmsh.model.getEntities(3)
        if len(vol) != 1:
            raise CaseError(
                f"CAD contains {len(vol)} solid bodies. Import one watertight solid body; "
                "assemblies and open surface models are not supported yet."
            )
        box = np_array(gmsh.model.getBoundingBox(3, vol[0][1]))
        span = box[3:] - box[:3]
        volume = occ.getMass(3, vol[0][1])
        volume_check = None
        if r.shape in {"step", "iges", "brep"} and r.cad_mesh_profile == "thin_features":
            from .cad_volume import adaptive_volume
            volume_check = adaptive_volume(folder / 'geometry.brep')
            volume_check['gmsh_reported_volume_m3'] = volume
            (folder / 'cad-volume.json').write_text(json.dumps(volume_check, indent=2), encoding='utf-8')
            volume = volume_check['volume_m3']
        if min(span) <= 0 or max(span) / min(span) > 500:
            raise CaseError(
                "Solid bounds are degenerate or exceed the supported 500:1 aspect ratio."
            )
        # Scale the original coarse volume estimate with the supported element
        # count. Actual linear and quadratic counts are checked after generation.
        estimate_budget = MAX_SOLID_ELEMENTS * (3500 / 12000)
        if volume / r.mesh_size_m**3 > estimate_budget:
            minimum = (volume / estimate_budget) ** (1 / 3)
            raise CaseError(
                f"Requested mesh size {r.mesh_size_m:g} m exceeds the initial "
                f"{MAX_SOLID_ELEMENTS:,}-element volume estimate. Increase mesh size "
                f"to at least {minimum:.6g} m; CAD details may require a larger size."
            )
        gmsh.option.setNumber("Mesh.MeshSizeMin", r.mesh_size_m)
        gmsh.option.setNumber("Mesh.MeshSizeMax", r.mesh_size_m)
        feature_sizing = None
        if r.shape in {"step", "iges", "brep"} and r.cad_mesh_profile == "thin_features":
            # Resolve curved/thin surfaces before tetrahedralization. Straight
            # midside nodes retain the valid faceted boundary instead of bending
            # thin tetrahedra through one another when projecting onto CAD.
            gmsh.option.setNumber("Mesh.MeshSizeMin", r.mesh_size_m / 10)
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
            gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
            from .cad_feature_sizing import refine_periodic_bands
            feature_sizing = refine_periodic_bands(gmsh, r.mesh_size_m)
            (folder/'cad-feature-sizing.json').write_text(json.dumps(feature_sizing, indent=2), encoding='utf-8')
        if refinement is not None:
            refinement.set_background_field(gmsh)
        gmsh.option.setNumber("Mesh.Algorithm3D", 10 if feature_sizing and feature_sizing['narrow_band_faces'] else 1)
        _stage(folder, "generating_linear_mesh")
        try:
            gmsh.model.mesh.generate(3)
        except Exception as exc:
            if "PLC Error" in str(exc):
                raise CaseError(
                    "Gmsh found intersecting boundary mesh facets or edges. "
                    "This is a geometry/mesh-quality failure, not the memory budget. "
                    + ("Try the Thin features CAD mesh profile. " if r.cad_mesh_profile == 'standard' else
                       "Inspect thin or overlapping CAD features and refine or repair their surfaces. ")
                    + "The source CAD is unchanged. " + str(exc)
                ) from exc
            raise
        _check_mesh_budget(gmsh)
        _stage(folder, "generating_quadratic_mesh")
        gmsh.model.mesh.setOrder(2)
        _check_mesh_budget(gmsh, quadratic=True)
        _stage(folder, "validating_mesh")
        # Curved boundary nodes are retained; validate the quadratic Jacobians.
        import numpy as np

        tags, coords, _ = gmsh.model.mesh.getNodes()
        nodes = np.asarray(coords).reshape(-1, 3)
        order = np.argsort(tags)
        tags = np.asarray(tags)[order]
        nodes = nodes[order]
        lookup = {int(tag): i for i, tag in enumerate(tags)}
        types, etags, con = gmsh.model.mesh.getElements(3)
        if list(types) != [11]:
            raise CaseError("Only quadratic tetrahedral volume meshes are supported.")
        # Gmsh edge nodes 9=34 and 10=24; CCX/VTK 9=24 and 10=34.
        tet = np.asarray(con[0]).reshape(-1, 10)[:, [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
        tet = np.array([[lookup[int(n)] for n in row] for row in tet])
        from .solids import FACES

        boundary = {
            tuple(sorted(row[list(face[:3])])): (e, f)
            for e, row in enumerate(tet)
            for f, face in enumerate(FACES, 1)
        }
        groups = {}
        tol = max(span) * 1e-6
        # OCCT pads its bounds by ~1e-7 m, which dominates small SI parts.
        box = np.r_[nodes.min(axis=0), nodes.max(axis=0)]
        for _, tag in gmsh.model.getEntities(2):
            ty, ids, cs = gmsh.model.mesh.getElements(2, tag)
            if len(ty) != 1 or ty[0] != 9:
                raise CaseError("Expected quadratic triangular exterior faces.")
            surface = np.asarray(cs[0]).reshape(-1, 6)
            pairs = [
                boundary[tuple(sorted(lookup[int(n)] for n in row[:3]))]
                for row in surface
            ]
            groups[f"face_{tag}"] = pairs
            allnodes = nodes[sorted({lookup[int(n)] for row in surface for n in row})]
            for axis, label in enumerate("xyz"):
                for side, end in [("min", box[axis]), ("max", box[axis + 3])]:
                    if np.max(np.abs(allnodes[:, axis] - end)) < tol:
                        groups.setdefault(label + side, []).extend(pairs)
        source_sha = (
            hashlib.sha256(
                (
                    folder
                    / {
                        "step": "source.step",
                        "iges": "source.iges",
                        "brep": "source.brep",
                    }[r.shape]
                ).read_bytes()
            ).hexdigest()
            if r.shape in {"step", "iges", "brep"}
            else None
        )
        cad_provenance = (
            {
                "cad_sha256": source_sha,
                "selected_body_index": selected_body,
                "cad_inspection": info,
            }
            if r.shape in {"step", "iges", "brep"}
            else {}
        )
        mesh = SolidMesh(
            nodes=nodes.tolist(),
            tetrahedra=tet.tolist(),
            face_regions=groups,
            provenance={
                "gmsh_version": version("gmsh"),
                "geometry": r.model_dump(mode="json"),
                **({"refinement": refinement.model_dump(mode="json")} if refinement else {}),
                "step_sha256": source_sha if r.shape == "step" else None,
                **cad_provenance,
                "cad_volume_m3": volume,
                **({'cad_volume_verification': volume_check} if volume_check else {}),
                **({'cad_feature_sizing': feature_sizing} if feature_sizing else {}),
                **({'displacement_verification': 'calculix-dat-rounding-intervals'}
                   if feature_sizing and feature_sizing['narrow_band_faces'] else {}),
                "gmsh_to_ccx_order": [1, 2, 3, 4, 5, 6, 7, 8, 10, 9],
            },
        )
        # Compare quadrature volume to CAD volume; curved meshes approximate geometry.
        from .solids import GAUSS, shape

        measure = 0.0
        for l in GAUSS:
            _, d = shape(l)
            measure += np.linalg.det(np.einsum("eni,nj->eij", nodes[tet], d)).sum() / 24
        if abs(measure - volume) / volume > 0.02:
            raise CaseError(
                f"Mesh volume differs from CAD volume by {abs(measure - volume) / volume:.2%} "
                f"(mesh {measure:.8g} m3; CAD {volume:.8g} m3); the limit is 2%. Refine the mesh."
            )
        mesh.provenance["mesh_volume_m3"] = float(measure)
        write_json_record(mesh, folder / "mesh.json")
        from .workflow import ExchangeArtifact

        parent = (
            folder / "geometry.brep"
            if r.shape in {"step", "iges", "brep"}
            else folder / "request.json"
        )
        write_json_record(
            ExchangeArtifact(
                kind="volume_mesh",
                payload="mesh.json",
                sha256=hashlib.sha256((folder / "mesh.json").read_bytes()).hexdigest(),
                parents={
                    (
                        "geometry" if r.shape in {"step", "iges", "brep"} else "request"
                    ): hashlib.sha256(parent.read_bytes()).hexdigest()
                },
            ),
            folder / "mesh-artifact.json",
        )
        _stage(
            folder, "completed", nodes=len(mesh.nodes), elements=len(mesh.tetrahedra)
        )
    finally:
        gmsh.finalize()


def np_array(value):
    import numpy as np

    return np.asarray(value)


def _cad_artifact(gmsh, folder, info):
    from .workflow import ExchangeArtifact

    gmsh.write(str(folder / "geometry.brep"))
    write_json_record(
        ExchangeArtifact(
            kind="cad_geometry",
            payload="geometry.brep",
            media_type="application/x-opencascade-brep",
            sha256=hashlib.sha256((folder / "geometry.brep").read_bytes()).hexdigest(),
            parents={"source": info["source_sha256"]},
        ),
        folder / "artifact.json",
    )


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        _generate(folder)
    except Exception as exc:
        (folder / "mesh-error.json").write_text(
            json.dumps({"error": str(exc)[:4000]}, indent=2) + "\n", encoding="utf-8"
        )
        raise
