import pytest

from anvil.fitted_flights import Plan


def cases():
    controls = dict(aircraft_sha256="a"*64, mechanical_control_sha256="b"*64, solver_version="fixture",
                    velocity_m_s=[20.,0.,0.],ambient_pa=101325.,temperature_k=288.,density_kg_m3=1.2,
                    boundary_conditions_sha256="c"*64, mesh_policy_sha256="d"*64, volume_mesh_sha256="1"*64,
                    domain_min_m=[-1,-1,-1],domain_max_m=[1,1,1])
    return [dict(label=str(i),condition="control",directory=str(i),preview_sha256=str(i)*64,
                 controls=dict(controls,volume_mesh_sha256=str(i)*64,domain_max_m=[i,1,1])) for i in (1,2)]


def test_domain_only():
    rows=cases()
    Plan(mode="domain",cases=rows)
    with pytest.raises(ValueError):
        Plan(mode="fluid",cases=rows)
    rows[1]["controls"]["velocity_m_s"][0]=30.
    rows[0]["controls"]["velocity_m_s"]=[20.,0.,0.]
    with pytest.raises(ValueError, match="fixed"):
        Plan(mode="domain",cases=rows)


@pytest.mark.parametrize("key",["solver_version","aircraft_sha256","mechanical_control_sha256",
                                "boundary_conditions_sha256","mesh_policy_sha256"])
def test_fixed_inputs(key):
    rows=cases()
    rows[1]["controls"][key]="9"*64
    with pytest.raises(ValueError,match="fixed"):
        Plan(mode="domain",cases=rows)


def test_volume_only():
    rows=cases()
    rows[1]["controls"]["domain_max_m"]=[1,1,1]
    Plan(mode="fluid",cases=rows)
    with pytest.raises(ValueError,match="Duplicate"):
        Plan(mode="domain",cases=rows)
    rows[0].pop("controls")
    with pytest.raises(ValueError,match="every"):
        Plan(mode="domain",cases=rows)


def test_wind_from_retained_source(tmp_path,monkeypatch):
    from anvil import fitted_pair
    from anvil.flight_controls import check_flow
    cfg=Plan(mode="domain",cases=cases()).cases[0].controls
    monkeypatch.setattr(fitted_pair,"wind",lambda *a:dict(velocity_m_s=[21,0,0],density_kg_m3=1.2,pressure_pa=101325))
    with pytest.raises(ValueError,match="velocity"):
        check_flow(tmp_path,"slipstream",101325,cfg)


def test_installed_plan(tmp_path,monkeypatch):
    import json
    from anvil import fitted_flights,retained_review
    p=tmp_path/"plan.json"
    p.write_text(json.dumps(dict(mode="domain",cases=cases())))
    view=dict(root=tmp_path/"1",preview=dict(sha256="a"*64))
    with pytest.raises(ValueError,match="open retained"):
        retained_review.flights(view,dict(plan_file=p),print)
    view["preview"]["sha256"]="1"*64
    monkeypatch.setattr(fitted_flights,"compare",lambda *a,**kw:dict(data="ok"))
    assert retained_review.flights(view,dict(plan_file=p),print)["data"]=="ok"
