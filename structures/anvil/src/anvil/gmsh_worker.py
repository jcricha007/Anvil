"""Private child-process entry point for the pinned optional Gmsh API."""
import json
from pathlib import Path
import traceback

from .geometry import GeometryRequest, GMSH_VERSION


def mesh_recipe(gmsh, request):
    geo = gmsh.model.geo
    L, H, h = request.length_m, request.height_m, request.mesh_size_m
    points, curves = [], []
    def point(x, y, size=h):
        tag = geo.addPoint(x, y, 0, size)
        points.append(tag)
        return tag
    def line(a, b):
        tag = geo.addLine(a, b)
        curves.append(tag)
        return tag
    origin, end = point(0, 0), point(L, 0)
    groups = {}
    if request.shape == 'plate_hole':
        upper_right, upper_left = point(L, H), point(0, H)
        outer = [line(origin, end), line(end, upper_right), line(upper_right, upper_left), line(upper_left, origin)]
        groups.update(bottom=[outer[0]], **{'loaded-end': [outer[1]]}, top=[outer[2]], left=[outer[3]])
        x, y, r = request.hole_center_x_m, request.hole_center_y_m, request.hole_radius_m
        center = point(x, y, min(h, r/4))
        ring = [point(x+r, y, min(h, r/4)), point(x, y+r, min(h, r/4)),
                point(x-r, y, min(h, r/4)), point(x, y-r, min(h, r/4))]
        arcs = [geo.addCircleArc(ring[i], center, ring[(i+1)%4]) for i in range(4)]
        loops = [geo.addCurveLoop(outer), geo.addCurveLoop(arcs)]
        groups['hole'] = arcs
    else:
        w, r = request.leg_width_m, request.fillet_radius_m
        right_top, arc_start = point(L, w), point(w+r, w, min(h, r/4))
        center = point(w+r, w+r, min(h, r/4))
        arc_end, upper_right, upper_left = point(w, w+r, min(h, r/4)), point(w, H), point(0, H)
        outer = [line(origin, end), line(end, right_top), line(right_top, arc_start),
                 geo.addCircleArc(arc_start, center, arc_end), line(arc_end, upper_right),
                 line(upper_right, upper_left), line(upper_left, origin)]
        loops = [geo.addCurveLoop(outer)]
        groups.update(bottom=[outer[0]], **{'loaded-end': [outer[1]]}, inner=[outer[2], outer[4]],
                      fillet=[outer[3]], top=[outer[5]], left=[outer[6]])
    surface = geo.addPlaneSurface(loops)
    geo.synchronize()
    for name, tags in groups.items():
        gmsh.model.addPhysicalGroup(1, tags, name=name)
    gmsh.model.addPhysicalGroup(0, [origin], name='anchor')
    gmsh.model.addPhysicalGroup(2, [surface], name='body')
    gmsh.write('model.geo_unrolled')
    gmsh.model.mesh.generate(2)
    gmsh.write('model.msh')


def main():
    try:
        request = GeometryRequest.model_validate_json(Path('geometry.json').read_text(encoding='utf-8'))
        import gmsh
        if gmsh.__version__ != GMSH_VERSION:
            raise RuntimeError(f'Require Gmsh API {GMSH_VERSION}, found {gmsh.__version__}.')
        gmsh.initialize([], readConfigFiles=False, run=False)
        try:
            version = gmsh.option.getString('General.Version')
            if version != GMSH_VERSION:
                raise RuntimeError(f'Require native Gmsh {GMSH_VERSION}, found {version}.')
            gmsh.model.add('anvil_geometry')
            for option, value in {'General.NumThreads': 1, 'Mesh.MaxNumThreads1D': 1, 'Mesh.MaxNumThreads2D': 1,
                'Mesh.MshFileVersion': 2.2, 'Mesh.Binary': 0, 'Mesh.ElementOrder': 1, 'Mesh.RecombineAll': 0,
                'Mesh.Algorithm': 6, 'Mesh.MeshSizeMax': request.mesh_size_m,
                'Mesh.MinimumCirclePoints': 32, 'Mesh.SaveAll': 0}.items():
                gmsh.option.setNumber(option, value)
            mesh_recipe(gmsh, request)
            Path('worker.json').write_text(json.dumps({'gmsh_version': version, 'api_version': gmsh.__version__})+'\n', encoding='utf-8')
        finally:
            gmsh.finalize()
        return 0
    except Exception:
        traceback.print_exc()
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
