# ANVIL 047: native preCICE protocol qualification

The actual preCICE 3.4.0 / pyprecice 3.4.0 two-process protocol now passes on
Ubuntu 24.04 under WSL. This closes the previously blocked native socket gate.
It does **not** qualify a CFD/FE participant pair or aerodynamic FSI.

## Changes

- `acceptance-coupling --request case.json` executes the exact custom request,
  rather than limiting execution to the default while only permitting custom export.
- Archive reopening binds `native/request.json` to the reviewed request even when
  an edited archive has been resealed. Checksums alone are not semantic evidence.
- Opt-in native tests exercise default and nondefault stiffness/window settings,
  including archive reopening, actual implicit rollbacks and finalization.
- `ANVIL_047_CONDA_LINUX64.txt` records the actual installed package URLs/hashes.
  This optional isolated Linux runtime includes FEniCSx for the next integration;
  it does not change ANVIL's normal dependencies or existing environments.

## Verification on 2026-11-10

Real default native execution: three accepted windows, both participants executed,
maximum relative check error 6.306e-11 against a 2e-7 gate. Force/moment conservation
and both constitutive checks were zero to recorded precision. The conda-forge
binding metadata reports 0.0.0; the installed pyprecice 3.4.0 package record is
retained explicitly by the existing runtime provenance path.

From an environment containing the locked packages, run:

```sh
export PYTHONPATH=src
ANVIL_PRECICE_TEST=1 python -m pytest tests/test_coupling.py tests/test_coupling_native_acceptance.py
python -m anvil.cli acceptance-coupling --output runs --timeout 120
python -m anvil.cli acceptance-coupling --request request.json --output runs
python -m anvil.cli inspect-coupling-run runs/precice-reference-...
```

The reference remains a static matching three-point interface with algebraic load
and compliance participants, not ANVIL/WHISPER FSI. MOOSE and Kratos are not
installed or integrated by this change. No transonic/supersonic qualification is
implied. Independent solver/model qualification and actual CFD/FE integration
remain required.
