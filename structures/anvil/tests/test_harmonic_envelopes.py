import numpy as np
import pytest
from anvil.harmonic_envelopes import vector_cycle_envelope, harmonic_envelope_grid, export_harmonic_envelope_vtu
from anvil.harmonic import physical_field
from test_harmonic_fields import archive


def test_linear_circular_and_zero_oracles():
    z = np.array([[3, 4, 0], [1, 1j, 0], [0, 0, 0]], complex)
    e = vector_cycle_envelope(z)
    np.testing.assert_allclose(e["peak_magnitude"], [5, 1, 0])
    np.testing.assert_allclose(e["minimum_magnitude"], [0, 1, 0])
    np.testing.assert_allclose(e["rms_magnitude"], [5/np.sqrt(2), 1, 0])
    assert e["phase_unique"].tolist() == [True, False, False]
    assert e["phase_at_peak_rad"][1:].tolist() == [0, 0]
    # Independent component amplitudes incorrectly give sqrt(2) for a unit circle.
    assert np.linalg.norm(e["component_amplitude"][1]) > e["peak_magnitude"][1]


def test_random_dense_sampling_and_phase_shift():
    rng = np.random.default_rng(74)
    z = rng.normal(size=(20, 3)) + 1j*rng.normal(size=(20, 3))
    e = vector_cycle_envelope(z)
    angles = np.linspace(0, 2*np.pi, 20001)
    norms = np.linalg.norm(np.real(z[:, None, :] * np.exp(1j*angles)[None, :, None]), axis=2)
    np.testing.assert_allclose(norms.max(axis=1), e["peak_magnitude"], rtol=2e-8)
    np.testing.assert_allclose(norms.min(axis=1), e["minimum_magnitude"], atol=2e-7)
    np.testing.assert_allclose(np.linalg.norm(e["vector_at_local_peak"],axis=1),e["peak_magnitude"])
    expected = np.real(z*np.exp(1j*e["phase_at_peak_rad"])[:, None])
    np.testing.assert_allclose(e["vector_at_local_peak"],expected,atol=1e-14)
    shifted = vector_cycle_envelope(z*np.exp(1j*.78))
    np.testing.assert_allclose(shifted["peak_magnitude"],e["peak_magnitude"])
    np.testing.assert_allclose(np.mod(shifted["phase_at_peak_rad"]+.78, np.pi),e["phase_at_peak_rad"])
    np.testing.assert_allclose(e["rms_magnitude"],np.linalg.norm(np.abs(z),axis=1)/np.sqrt(2))


@pytest.mark.parametrize("scale", [1e-250, 1e250])
def test_scaling_without_gram_overflow(scale):
    base = np.array([[1+2j, 3-1j, .2j]])
    e = vector_cycle_envelope(base*scale)
    ref = vector_cycle_envelope(base)
    np.testing.assert_allclose(e["peak_magnitude"]/scale,ref["peak_magnitude"])
    np.testing.assert_allclose(e["phase_at_peak_rad"],ref["phase_at_peak_rad"])


@pytest.mark.parametrize("z", [[], [[1,2]], [[True,False,True]], [["1","2","3"]], [[np.nan,0,0]], [[np.inf,0,0]]])
def test_invalid(z):
    with pytest.raises(ValueError):
        vector_cycle_envelope(z)


def test_unrepresentable():
    with pytest.raises(ValueError,match="representable"):
        vector_cycle_envelope([[1.7e308, 1.7e308, 1.7e308]])


def test_archive_vtu_cli_and_guards(archive, tmp_path):
    import pyvista as pv
    from anvil.cli import main
    g = harmonic_envelope_grid(archive,frequency_index=1)
    np.testing.assert_array_equal(g["node_id_zero_based"],np.arange(g.n_points))
    assert "forcing_phase_rad" not in g.field_data
    assert "NOT a simultaneous" in g.field_data["field_interpretation"][0]
    path = export_harmonic_envelope_vtu(archive,tmp_path/"env.vtu",frequency_index=1)
    restored = pv.read(path)
    for name in g.point_data:
        np.testing.assert_array_equal(g[name],restored[name])
    assert main(["export-harmonic-envelope-vtu",str(archive),"--output",str(tmp_path/"cli.vtu")]) == 0
    for output in (path, archive/"inside.vtu",tmp_path/"bad.csv"):
        with pytest.raises(ValueError):
            export_harmonic_envelope_vtu(archive,output)
    with pytest.raises(ValueError):
        harmonic_envelope_grid(archive,frequency_index=True)
    with pytest.raises(ValueError):
        harmonic_envelope_grid(archive,expected_report={})
    with (archive/"eigen/native/model.dat").open("ab") as f:
        f.write(b"tamper")
    with pytest.raises(ValueError):
        export_harmonic_envelope_vtu(archive,tmp_path/"corrupt.vtu")
    assert not (tmp_path/"corrupt.vtu").exists()
