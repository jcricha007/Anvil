from threading import Event
import numpy as np
import pytest
from anvil.contact import (
    ContactRecipe,
    ContactRequest,
    render_contact_deck,
    prepare_contact,
)
from anvil.contact_runs import solve_contact
from anvil.contact_results import _number
from anvil.models import CaseError
from contact_test_support import box_mesh


@pytest.fixture
def contact_request():
    return ContactRequest(recipe=ContactRecipe(), left=box_mesh(), right=box_mesh(2))


@pytest.mark.parametrize(
    "change",
    [
        dict(poisson_ratio=0.3),
        dict(initial_gap_m=-1e-6),
        dict(initial_gap_m=0.1),
        dict(approach_targets_m=[0.1]),
        dict(approach_targets_m=[0.0]),
        dict(approach_targets_m=[]),
        dict(penalty_pa_per_m=1),
        dict(penalty_pa_per_m=1e18),
        dict(left_mesh_size_m=1e-5),
        dict(interface_size_m=0.02),
        dict(timeout_s=float("nan")),
        dict(friction=0.1),
    ],
)
def test_reject_unqualified_recipe(change):
    with pytest.raises(ValueError):
        ContactRecipe(**change)


def test_reference_and_unloading():
    p = ContactRecipe()
    r = p.reference(1.5e-5)
    assert r["force_n"] == pytest.approx(2621.559203545347)
    assert r["signed_gap_m"] == pytest.approx(-r["pressure_pa"] / p.penalty_pa_per_m)
    assert p.reference(0)["force_n"] == 0
    assert p.reference(-1e-6)["signed_gap_m"] == pytest.approx(11e-6)
    assert p.approach(1) == 1.5e-5 and p.approach(2) == 0
    assert p.approach(1.5) == pytest.approx(7.5e-6)


def test_separate_topology_and_deck(contact_request):
    x, t = contact_request.arrays()
    n = len(contact_request.left.nodes)
    assert min(t[len(contact_request.left.tetrahedra) :].ravel()) >= n
    assert np.min(x[n:, 0]) - np.max(x[:n, 0]) == pytest.approx(1e-5)
    deck = render_contact_deck(contact_request)
    assert deck.count("*STEP,") == 20
    assert "TYPE=SURFACE TO SURFACE" in deck and "PRESSURE-OVERCLOSURE=LINEAR" in deck
    assert "ADJUST" not in deck and "*FRICTION" not in deck and "*TIE" not in deck
    assert "CDIS,CSTR,CELS,CF,CNUM" in deck
    assert contact_request.recipe.geometry(0).shape == "box"


def test_forged_contact_surface_refused(contact_request):
    data = contact_request.model_dump()
    data["right"]["face_regions"]["xmin"] = data["right"]["face_regions"]["xmax"]
    with pytest.raises(ValueError, match="face assignment"):
        ContactRequest.model_validate(data)


def test_curved_mesh_refused(contact_request):
    data = contact_request.model_dump()
    data["left"]["nodes"][8] = list(data["left"]["nodes"][8])
    data["left"]["nodes"][8][0] += 1e-6
    with pytest.raises(ValueError):
        ContactRequest.model_validate(data)


def test_cancel_before_meshing_or_solver(contact_request, tmp_path):
    cancel = Event()
    cancel.set()
    with pytest.raises(CaseError, match="cancelled"):
        prepare_contact(contact_request.recipe, tmp_path, cancel_event=cancel)
    with pytest.raises(CaseError, match="cancelled"):
        solve_contact(contact_request, tmp_path, cancel_event=cancel)
    assert not list(tmp_path.iterdir())


def test_three_digit_fortran_exponent():
    assert _number("-3.479282-122") == float("-3.479282e-122")
    assert _number("1.234567+103") == float("1.234567e103")
    with pytest.raises(ValueError):
        _number("1.23garbage")
