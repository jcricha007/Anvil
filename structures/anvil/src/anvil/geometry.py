"""Validated SI geometry recipes and isolated optional Gmsh meshing service."""
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import metadata
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Literal
from uuid import uuid4

import numpy as np
from pydantic import Field, FiniteFloat, model_validator

from .gmsh_import import import_gmsh, MAX_FILE_BYTES
from .io import write_json_record
from .models import CaseError, Record, SolveError
from .regions import MeshProject, RegionSetup, write_mesh_project

GMSH_VERSION = '4.15.2'


def geometry_setup(preset, force_n):
    if preset not in {'tension', 'cantilever'}:
        raise CaseError('Geometry preset must be tension or cantilever.')
    return RegionSetup.model_validate({
        'supports': ([{'name': 'left axial support', 'region_kind': 'edges', 'region': 'left', 'ux': True, 'uy': False},
                      {'name': 'anchor', 'region_kind': 'nodes', 'region': 'anchor', 'ux': False, 'uy': True}]
                     if preset == 'tension' else [{'name': 'left clamp', 'region_kind': 'edges', 'region': 'left'}]),
        'edge_forces': [{'name': 'end force', 'region': 'loaded-end',
                        'total_fx_n': force_n if preset == 'tension' else 0,
                        'total_fy_n': force_n if preset == 'cantilever' else 0}]})


class GeometryRequest(Record):
    schema_version: Literal['1.0'] = '1.0'
    name: str = Field(default='Generated geometry', min_length=1)
    shape: Literal['plate_hole', 'filleted_l_bracket'] = 'plate_hole'
    length_m: FiniteFloat = Field(default=.5, ge=1e-6, le=1000)
    height_m: FiniteFloat = Field(default=.2, ge=1e-6, le=1000)
    mesh_size_m: FiniteFloat = Field(default=.015, ge=1e-6, le=1000)
    hole_radius_m: FiniteFloat = Field(default=.035, ge=1e-6, le=1000)
    hole_center_x_m: FiniteFloat = Field(default=.25, ge=0, le=1000)
    hole_center_y_m: FiniteFloat = Field(default=.1, ge=0, le=1000)
    leg_width_m: FiniteFloat = Field(default=.08, ge=1e-6, le=1000)
    fillet_radius_m: FiniteFloat = Field(default=.02, ge=1e-6, le=1000)
    setup: RegionSetup = Field(default_factory=RegionSetup)

    @model_validator(mode='after')
    def check_geometry(self):
        L, H, h = self.length_m, self.height_m, self.mesh_size_m
        if max(L, H)/min(L, H) > 100:
            raise ValueError('Geometry aspect ratio must not exceed 100.')
        if self.shape == 'plate_hole':
            r, x, y = self.hole_radius_m, self.hole_center_x_m, self.hole_center_y_m
            gap = min(x-r, L-x-r, y-r, H-y-r)
            if gap <= max(L, H)*1e-6:
                raise ValueError('The circular hole must lie strictly inside the plate with a resolved ligament.')
            if r < min(L, H)*1e-4:
                raise ValueError('Hole radius is too small relative to the plate.')
        else:
            w, r = self.leg_width_m, self.fillet_radius_m
            if w >= min(L, H) or r >= min(L-w, H-w):
                raise ValueError('Leg width and fillet radius must fit inside the L-bracket.')
            if min(w, r) < max(L, H)*1e-4:
                raise ValueError('Leg width or fillet radius is too small relative to the bracket.')
        if h > min(L, H) or self.analytic_area_m2()/h**2 > 5000:
            raise ValueError('Mesh size is outside the supported coarse/fine recipe budget.')
        return self

    def analytic_area_m2(self):
        if self.shape == 'plate_hole':
            return self.length_m*self.height_m-math.pi*self.hole_radius_m**2
        w, r = self.leg_width_m, self.fillet_radius_m
        return w*(self.length_m+self.height_m)-w*w+r*r*(1-math.pi/4)


def validate_geometry_mesh(request, mesh):
    """Validate imported topology plus independent recipe geometry/group checks."""
    xy, tri = np.asarray(mesh.nodes), np.asarray(mesh.triangles)
    scale = max(request.length_m, request.height_m)
    tol = scale*1e-8
    if not np.allclose(xy.min(axis=0), [0, 0], atol=tol, rtol=0) or not np.allclose(
            xy.max(axis=0), [request.length_m, request.height_m], atol=tol, rtol=0):
        raise SolveError('Generated mesh bounding box does not match the recipe.')
    required = {'left', 'loaded-end', 'bottom', 'top', 'hole'} if request.shape == 'plate_hole' else {
        'left', 'loaded-end', 'bottom', 'top', 'inner', 'fillet'}
    if set(mesh.edge_regions) != required or set(mesh.element_regions) != {'body'} or set(mesh.node_regions) != {'anchor'}:
        raise SolveError('Generated mesh is missing the expected named physical groups.')
    def members(name):
        return xy[sorted({i for edge in mesh.edge_regions[name] for i in edge})]
    if not np.allclose(members('left')[:, 0], 0, atol=tol, rtol=0) or not np.allclose(
            members('loaded-end')[:, 0], request.length_m, atol=tol, rtol=0):
        raise SolveError('Generated support/load boundary does not match the recipe.')
    if not np.allclose(xy[mesh.node_regions['anchor']], [[0, 0]], atol=tol, rtol=0):
        raise SolveError('Generated anchor must be the origin node.')
    if request.shape == 'plate_hole':
        center = [request.hole_center_x_m, request.hole_center_y_m]
        radial = np.linalg.norm(members('hole')-center, axis=1)
        radius = request.hole_radius_m
    else:
        center = [request.leg_width_m+request.fillet_radius_m]*2
        radial = np.linalg.norm(members('fillet')-center, axis=1)
        radius = request.fillet_radius_m
    if not np.allclose(radial, radius, atol=tol, rtol=0):
        raise SolveError('Generated curved-boundary nodes do not match the recipe radius.')
    a, b = xy[tri[:, 1]]-xy[tri[:, 0]], xy[tri[:, 2]]-xy[tri[:, 0]]
    area = float(np.sum(a[:, 0]*b[:, 1]-a[:, 1]*b[:, 0])/2)
    error = abs(area/request.analytic_area_m2()-1)
    if not math.isfinite(error) or error > .01:
        raise SolveError('Generated polygon mesh area differs from analytic area by more than 1%.')
    if len(mesh.element_regions['body']) != len(tri):
        raise SolveError('Generated body region must include every triangle.')
    return {'mesh_area_m2': area, 'analytic_area_m2': request.analytic_area_m2(),
            'area_relative_difference': error, 'nodes': len(xy), 'triangles': len(tri)}


@dataclass
class GeometryMesh:
    directory: Path
    project: MeshProject
    report: dict


class GeometryMeshError(SolveError):
    def __init__(self, message, directory):
        self.directory = Path(directory)
        super().__init__(f'{message} Diagnostics: {self.directory}')


def _run_worker(folder, timeout_s):
    """Native code stays in a bounded child; no user config or shell script runs."""
    env = dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
    started = time.monotonic()
    with (folder/'stdout.log').open('wb') as out, (folder/'stderr.log').open('wb') as err:
        with subprocess.Popen([sys.executable, '-m', 'anvil.gmsh_worker'], cwd=folder, env=env,
                stdin=subprocess.DEVNULL, stdout=out, stderr=err, shell=False) as process:
            try:
                while True:
                    sizes = [p.stat().st_size for p in folder.iterdir() if p.is_file()]
                    if any(s > MAX_FILE_BYTES for s in sizes) or sum(sizes) > 128*1024*1024:
                        raise SolveError('Gmsh output exceeded the configured size limit.')
                    code = process.poll()
                    if code is not None:
                        if code:
                            raise SolveError(f'Gmsh worker exited with status {code}; inspect stderr.log.')
                        return
                    if time.monotonic()-started > timeout_s:
                        raise SolveError(f'Gmsh meshing timed out after {timeout_s:g} seconds.')
                    time.sleep(.05)
            except BaseException:
                if process.poll() is None:
                    process.kill()
                process.wait()
                raise


def generate_geometry_mesh(request: GeometryRequest | dict, root='runs', *, timeout_s=120) -> GeometryMesh:
    request = GeometryRequest.model_validate(request.model_dump() if isinstance(request, GeometryRequest) else request)
    if not math.isfinite(timeout_s) or not 0 < timeout_s <= 600:
        raise CaseError('Gmsh timeout must be positive, finite and at most 600 seconds.')
    try:
        version = metadata.version('gmsh')
    except metadata.PackageNotFoundError as exc:
        raise CaseError('Install the optional mesher with: python -m pip install -e ".[gmsh]"') from exc
    if version != GMSH_VERSION:
        raise CaseError(f'Geometry generation requires gmsh=={GMSH_VERSION}; found {version}.')
    folder = (Path(root)/f'gmsh-mesh-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")}-{uuid4().hex[:8]}').resolve()
    folder.mkdir(parents=True, exist_ok=False)
    from . import __version__
    report = {'schema_version': '1.0', 'kind': 'gmsh_geometry_mesh', 'status': 'failed',
              'application_version': __version__, 'gmsh_version': version, 'timeout_s': timeout_s, 'files': {}}
    try:
        write_json_record(request, folder/'geometry.json')
        _run_worker(folder, timeout_s)
        completion = json.loads((folder/'worker.json').read_text(encoding='utf-8'))
        if completion['gmsh_version'] != GMSH_VERSION or completion['api_version'] != GMSH_VERSION:
            raise SolveError('Gmsh native/API version did not match the supported release.')
        mesh = import_gmsh(folder/'model.msh', units='m')
        mesh.name = request.name
        checks = validate_geometry_mesh(request, mesh)
        project = MeshProject(name=request.name, mesh=mesh, setup=request.setup)
        write_mesh_project(project, folder/'mesh-project.json')
        report.update(status='mesh_generated', checks=checks, runtime=completion,
                      warnings=['Linear TRI3 boundaries approximate circles/fillets with chords.',
                        'Uniform midpoint refinement preserves those chords; remesh the analytic recipe at a smaller size to refine curved geometry.',
                        'Area and boundary checks do not certify stress convergence or a design allowable.'])
    except (OSError, ValueError, KeyError, SolveError) as exc:
        report['error'] = str(exc)
        raise GeometryMeshError(str(exc), folder) from exc
    finally:
        report['files'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())
                           if p.is_file() and not p.is_symlink() and p.stat().st_size <= MAX_FILE_BYTES}
        (folder/'meshing-report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    return GeometryMesh(folder, project, report)
