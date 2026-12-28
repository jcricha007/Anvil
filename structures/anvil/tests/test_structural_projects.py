import copy
from pathlib import Path
from threading import Event
import numpy as np
import pytest
from anvil.models import CaseError
from anvil.io import case_digest
from anvil.structural_projects import (
    StructuralProject,
    compile_case,
    duplicate_case,
    project_from_case,
)
from anvil.displacement import (
    DisplacementRequest,
    render_displacement_deck,
    solve_displacement,
    displacement_result,
)
from anvil.structural_project_runs import run_structural_project

EXAMPLE = Path(__file__).parents[1] / "examples/structural-project.json"


@pytest.fixture
def project():
    return StructuralProject.model_validate_json(EXAMPLE.read_text())


def test_resolved_boundaries_and_step_deck(project):
    request = compile_case(project, project.cases[0], 0.5)
    target = request.targets()
    np.testing.assert_allclose(target[project.selection_nodes("xmax"), 0], 2.5e-6)
    np.testing.assert_array_equal(target[:, 1:], 0)
    deck = render_displacement_deck(request)
    model, step = deck.split("*STEP")
    assert "2.500000000000e-06" not in model
    assert "*STATIC\n1., 1., 1.e-6, 1.\n*BOUNDARY\n" in step
    assert len(request.prescribed) == len(project.selection_nodes("xmax"))
    assert "*CLOAD" not in deck
    mixed = compile_case(project, project.cases[1])
    assert "*CLOAD" in render_displacement_deck(mixed)


@pytest.mark.parametrize(
    "mutation",
    [
        "mesh",
        "duplicate_selection",
        "unknown_node",
        "unknown_face",
        "empty_selection",
        "selection_kind",
        "unknown_selection",
        "duplicate_case",
        "overlap",
        "all_free",
        "factors",
        "body_overlap",
        "missing_bond",
        "bad_material",
        "pressure_on_nodes",
        "two_load_types",
        "unknown_dof",
        "too_many_cases",
    ],
)
def test_contract_refuses_invalid_project(project, mutation):
    d = project.model_dump(mode="json")
    c = d["cases"][0]
    if mutation == "mesh":
        d["mesh"]["nodes"][0][0] += 0.001
    elif mutation == "duplicate_selection":
        d["selections"]["bad"] = {"nodes": [0, 0]}
    elif mutation == "unknown_node":
        d["selections"]["bad"] = {"nodes": [-1]}
    elif mutation == "unknown_face":
        d["selections"]["bad"] = {"faces": [[999999, 1]]}
    elif mutation == "empty_selection":
        d["selections"]["bad"] = {}
    elif mutation == "selection_kind":
        d["selections"]["bad"] = {"nodes": [0], "faces": [[0, 1]]}
    elif mutation == "unknown_selection":
        c["boundaries"][0]["selection"] = "missing"
    elif mutation == "duplicate_case":
        d["cases"].append(copy.deepcopy(c))
    elif mutation == "overlap":
        c["boundaries"].append(dict(c["boundaries"][0], name="other"))
    elif mutation == "all_free":
        c["boundaries"][0]["displacement_m"] = [None, None, None]
    elif mutation == "factors":
        c["factors"] = [1, 0.5]
    elif mutation == "body_overlap":
        d["bodies"][1]["elements"].append(d["bodies"][0]["elements"][0])
    elif mutation == "missing_bond":
        d["bonds"] = []
    elif mutation == "bad_material":
        d["bodies"][0]["material"]["young_modulus_pa"] = -1
    elif mutation == "pressure_on_nodes":
        c["loads"] = [dict(selection="Support_1", pressure_pa=100)]
    elif mutation == "two_load_types":
        c["loads"] = [dict(selection="xmax", pressure_pa=100, total_force_n=[1, 0, 0])]
    elif mutation == "unknown_dof":
        c["boundaries"][0]["displacement_m"] = [0, 0, 0, 0]
    else:
        d["cases"] = [
            dict(
                c, name="Case" + str(i), factors=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 1]
            )
            for i in range(5)
        ]
    with pytest.raises((ValueError, CaseError)):
        StructuralProject.model_validate(d)


def test_reusable_independent_cases_and_materials(project):
    copied = duplicate_case(project, 0, "Extension_copy")
    assert len(copied.cases) == len(project.cases) + 1
    assert copied.cases[-1].boundaries == project.cases[0].boundaries
    data = copied.model_dump(mode="json")
    data["cases"][-1]["boundaries"][-1]["displacement_m"][0] *= 2
    data["bodies"][0]["material"]["young_modulus_pa"] *= 0.9
    changed = StructuralProject.model_validate(data)
    assert changed.cases[0] == project.cases[0]
    assert case_digest(changed) != case_digest(project)
    original = compile_case(project, project.cases[-1]).case
    converted = project_from_case(original)
    a, b = compile_case(converted, converted.cases[0]).case, original
    from anvil.solids import applied_forces

    np.testing.assert_allclose(applied_forces(a), applied_forces(b))
    assert a.bodies == b.bodies and a.bonds == b.bonds


def test_targets_bound_to_existing_dofs_and_cancel(project, tmp_path):
    r = compile_case(project, project.cases[0])
    d = r.model_dump(mode="json")
    d["prescribed"].append(d["prescribed"][0])
    with pytest.raises(ValueError, match="unique"):
        DisplacementRequest.model_validate(d)
    d = r.model_dump(mode="json")
    d["prescribed"][0]["dof"] = 2
    with pytest.raises(ValueError, match="supports"):
        DisplacementRequest.model_validate(d)
    event = Event()
    event.set()
    for runner, request in ((solve_displacement, r), (run_structural_project, project)):
        with pytest.raises(CaseError, match="cancelled"):
            runner(request, tmp_path, cancel_event=event)
    assert not list(tmp_path.iterdir())


def test_physical_mutations_fail_independent_checks(tmp_path):
    pytest.importorskip("pyccx")
    from structural_project_test_support import extract_project
    from anvil.structural_project_runs import read_structural_project_run

    loaded = read_structural_project_run(extract_project(tmp_path))["children"][0]
    raw = copy.deepcopy(loaded["raw"])
    r = loaded["request"]
    raw["displacement_m"][r.prescribed[0].node][0] *= 1.5
    result = displacement_result(r, raw)
    assert (
        not result["passed"] and result["checks"]["fixed_displacement_relative"] > 2e-4
    )
    raw = copy.deepcopy(loaded["raw"])
    raw["ip_stress_pa"][0][0][0] *= 1.1
    assert not displacement_result(r, raw)["passed"]


def test_unloaded_project_can_be_edited_but_not_solved(project, tmp_path):
    c = compile_case(project, project.cases[-1]).case.model_dump(mode="json")
    c["surface_loads"] = []
    from anvil.assemblies import BondedAssemblyCase

    unloaded = project_from_case(BondedAssemblyCase.model_validate(c))
    assert unloaded.cases[0].loads == []
    with pytest.raises(ValueError, match="nonzero"):
        run_structural_project(unloaded, tmp_path)
    assert not list(tmp_path.iterdir())
