import os
import pytest
from anvil.contact import ContactRecipe, ContactRequest
from anvil.contact_runs import solve_contact, read_contact_run
from contact_test_support import box_mesh


def test_fresh_contact_in_path_with_spaces(tmp_path):
    binary = os.environ.get("ANVIL_CALCULIX_EXECUTABLE")
    if not binary:
        pytest.skip("Set ANVIL_CALCULIX_EXECUTABLE for fresh contact qualification")
    request = ContactRequest(recipe=ContactRecipe(), left=box_mesh(), right=box_mesh(2))
    path = solve_contact(request, tmp_path / "native contact spaces", executable=binary)
    assert read_contact_run(path)["result"]["passed"]
