"""Small editable examples for the shared desktop/API/CLI engineering workflows."""

from .structural import StructuralCase, FrameMember, StructuralSupport, StructuralLoad
from .thermal import ThermalCase, TemperatureCondition
from .mesh import MeshDefinition


def rectangle_mesh(nx=8, ny=4, length=1.0, height=0.5):
    if (
        type(nx) is not int
        or type(ny) is not int
        or nx < 1
        or ny < 1
        or (nx + 1) * (ny + 1) > 10000
    ):
        raise ValueError("Choose a rectangular mesh with at most 10000 nodes.")
    nodes = [
        (length * i / nx, height * j / ny) for j in range(ny + 1) for i in range(nx + 1)
    ]
    triangles = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            b = a + 1
            d = a + nx + 1
            c = d + 1
            triangles.extend([(a, b, c), (a, c, d)])
    left = [j * (nx + 1) for j in range(ny + 1)]
    right = [v + nx for v in left]
    bottom = list(range(nx + 1))
    top = [ny * (nx + 1) + i for i in range(nx + 1)]
    return MeshDefinition(
        name="Rectangular engineering mesh",
        nodes=nodes,
        triangles=triangles,
        node_regions={"left": left, "right": right, "bottom": bottom, "top": top},
        edge_regions={
            k: list(zip(v[:-1], v[1:]))
            for k, v in [
                ("left", left),
                ("right", right),
                ("bottom", bottom),
                ("top", top),
            ]
        },
    )


def portal_frame():
    return StructuralCase(
        name="Planar portal frame",
        nodes=[(0, 0), (0, 1), (1, 1), (1, 0)],
        members=[FrameMember(nodes=(i, i + 1)) for i in range(3)],
        supports=[StructuralSupport(node=i, dofs=[1, 2, 6]) for i in [0, 3]],
        loads=[StructuralLoad(node=2, force_n=(100, 0, 0))],
    )


def shell_plate(nx=8, ny=4, pressure_pa=100.0):
    mesh = rectangle_mesh(nx, ny)
    loads = {i: 0.0 for i in range(len(mesh.nodes))}
    import numpy as np

    p = np.array(mesh.nodes)
    for tri in mesh.triangles:
        a, b = p[tri[1]] - p[tri[0]], p[tri[2]] - p[tri[0]]
        area = (a[0] * b[1] - a[1] * b[0]) / 2
        for i in tri:
            loads[i] -= pressure_pa * area / 3
    return StructuralCase(
        name="Clamped flat shell under uniform pressure",
        kind="flat_shell",
        nodes=mesh.nodes,
        triangles=mesh.triangles,
        thickness_m=0.01,
        supports=[
            StructuralSupport(node=i, dofs=[1, 2, 3, 4, 5])
            for i in mesh.node_regions["left"]
        ],
        loads=[StructuralLoad(node=i, force_n=(0, 0, f)) for i, f in loads.items()],
    )


def thermal_plate(nx=8, ny=4, mechanical=False):
    mesh = rectangle_mesh(nx, ny)
    supports = (
        [StructuralSupport(node=0, dofs=[1, 2]), StructuralSupport(node=nx, dofs=[2])]
        if mechanical
        else []
    )
    return ThermalCase(
        name="Steady conduction and optional plane stress expansion",
        mesh=mesh,
        conductivity_w_mk=205,
        temperatures=[
            TemperatureCondition(region="left", temperature_k=293.15),
            TemperatureCondition(region="right", temperature_k=343.15),
        ],
        mechanical=mechanical,
        supports=supports,
    )
