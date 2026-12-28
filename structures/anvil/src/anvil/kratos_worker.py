"""Standalone pinned native Kratos small-displacement plane-stress worker."""
import json
from pathlib import Path
from importlib.metadata import version
import KratosMultiphysics as K
import KratosMultiphysics.StructuralMechanicsApplication as S


def main():
    packages = {name: version(name) for name in ("KratosMultiphysics", "KratosStructuralMechanicsApplication", "KratosLinearSolversApplication")}
    if any(v != "10.4.4" for v in packages.values()):
        raise RuntimeError("Qualified Kratos core/StructuralMechanics/LinearSolvers packages must be 10.4.4.")
    kernel_version = K.KratosGlobals.Kernel.Version()
    if not kernel_version.replace('"', '').startswith("10.4.4-"):
        raise RuntimeError("Loaded Kratos kernel version does not match package metadata.")
    request = json.loads(Path("request.json").read_text(encoding="utf-8"))
    model = K.Model()
    part = model.CreateModelPart("ANVIL")
    part.SetBufferSize(2)
    part.ProcessInfo[K.DOMAIN_SIZE] = 2
    for variable in [K.DISPLACEMENT, K.REACTION, K.VOLUME_ACCELERATION, S.POINT_LOAD]:
        part.AddNodalSolutionStepVariable(variable)
    for i, (x, y) in enumerate(request["nodes"], 1):
        part.CreateNewNode(i, x, y, 0.0)
    for dof, reaction in [(K.DISPLACEMENT_X, K.REACTION_X), (K.DISPLACEMENT_Y, K.REACTION_Y), (K.DISPLACEMENT_Z, K.REACTION_Z)]:
        K.VariableUtils().AddDof(dof, reaction, part)
    for node in part.Nodes:
        node.Fix(K.DISPLACEMENT_Z)
    for constraint in request["constraints"]:
        node = part.GetNode(constraint["node"] + 1)
        if constraint["ux"]: node.Fix(K.DISPLACEMENT_X)
        if constraint["uy"]: node.Fix(K.DISPLACEMENT_Y)
    properties = part.CreateNewProperties(1)
    properties.SetValue(K.YOUNG_MODULUS, request["material"]["young_modulus_pa"])
    properties.SetValue(K.POISSON_RATIO, request["material"]["poisson_ratio"])
    properties.SetValue(K.THICKNESS, request["thickness_m"])
    properties.SetValue(K.DENSITY, 0.0)
    properties.SetValue(K.CONSTITUTIVE_LAW, S.LinearElasticPlaneStress2DLaw())
    for i, tri in enumerate(request["triangles"], 1):
        part.CreateNewElement("SmallDisplacementElement2D3N", i, [n+1 for n in tri], properties)
    loads = {}
    for load in request["loads"]:
        target = loads.setdefault(load["node"], [0.0, 0.0, 0.0])
        target[0] += load["fx_n"]
        target[1] += load["fy_n"]
    for i, (node, force) in enumerate(loads.items(), 1):
        part.GetNode(node+1).SetSolutionStepValue(S.POINT_LOAD, force)
        part.CreateNewCondition("PointLoadCondition2D1N", i, [node+1], properties)
    solver = K.SkylineLUFactorizationSolver()
    builder = K.ResidualBasedBlockBuilderAndSolver(solver)
    scheme = K.ResidualBasedIncrementalUpdateStaticScheme()
    strategy = K.ResidualBasedLinearStrategy(part, scheme, builder, True, True, False, False)
    strategy.SetEchoLevel(0)
    strategy.Initialize()
    strategy.Check()
    strategy.Solve()
    result = {"backend": "kratos", "packages": packages, "kernel_version": kernel_version,
        "completed": True, "element_type": "SmallDisplacementElement2D3N",
        "constitutive_law": "LinearElasticPlaneStress2DLaw", "coordinates": "global_XY",
        "strain_shear": "engineering_gamma_xy",
        "displacement_m": [[float(v) for v in part.GetNode(i).GetSolutionStepValue(K.DISPLACEMENT)][:2] for i in range(1, len(request["nodes"])+1)],
        "reaction_n": [[float(v) for v in part.GetNode(i).GetSolutionStepValue(K.REACTION)][:2] for i in range(1, len(request["nodes"])+1)],
        "strain_at_integration_points": [[[float(v) for v in row] for row in part.GetElement(i).CalculateOnIntegrationPoints(K.GREEN_LAGRANGE_STRAIN_VECTOR, part.ProcessInfo)] for i in range(1, len(request["triangles"])+1)],
        "stress_at_integration_points_pa": [[[float(v) for v in row] for row in part.GetElement(i).CalculateOnIntegrationPoints(K.PK2_STRESS_VECTOR, part.ProcessInfo)] for i in range(1, len(request["triangles"])+1)]}
    Path("native-result.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
