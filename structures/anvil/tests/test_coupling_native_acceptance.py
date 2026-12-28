"""Opt-in real preCICE binding/runtime and two-process acceptance."""

import os
import pytest
from anvil.coupling import (
    CouplingReference,
    probe_coupling_runtime,
    run_coupling_reference,
    read_coupling_run,
)


@pytest.mark.skipif(
    os.environ.get("ANVIL_PRECICE_TEST") != "1",
    reason="Set ANVIL_PRECICE_TEST=1 and ANVIL_PRECICE_PYTHON for native preCICE qualification",
)
@pytest.mark.parametrize("ratio,windows", [(0.4, 3), (0.7, 4)])
def test_native_precice_pair_and_reopen(tmp_path, ratio, windows):
    runtime = probe_coupling_runtime(tmp_path)
    assert runtime["core_version"] == "3.4.0"
    assert runtime["bindings_version"] == "3.4.0"
    if not runtime["socket_transport_ready"]:
        pytest.skip(
            "Native library loaded; host blocks socket network-interface discovery: "
            + str(runtime["socket_transport_error"])
        )
    folder, report = run_coupling_reference(CouplingReference(loading_stiffness_n_m=1000*ratio, windows=windows), output=tmp_path)
    assert report["passed"]
    assert read_coupling_run(folder)["result"]["passed"]
