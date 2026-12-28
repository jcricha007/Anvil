from anvil.workbench_navigation import next_step


def test_stale_mesh_and_surface_preview_never_offer_results_or_solve():
    assert next_step(has_mesh=True, geometry_dirty=True, has_results=True).panel == "Geometry and mesh"
    assert next_step(surface_only=True, has_mesh=True).panel == "Import and exchange"
    assert next_step(busy=True, has_mesh=True, has_results=True).panel == ""


def test_static_and_modal_have_different_load_requirements():
    assert next_step(has_mesh=True).title == "Assign supports"
    assert next_step(has_mesh=True, supports=6).title == "Assign loads"
    assert next_step(has_mesh=True, supports=6, analysis="Modal").title == "Inputs assigned"
    assert next_step(has_mesh=True, supports=6, loads=1, analysis="Modal").title == "Prepare unloaded modes"
    assert next_step(has_mesh=True, supports=6, loads=1).title == "Inputs assigned"
    assert next_step(has_mesh=True, supports=6, loads=1, has_results=True).panel == "results"
