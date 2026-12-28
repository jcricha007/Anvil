# WHISPER -> ANVIL pressure coupling

This workflow executes the first complete **one-way, steady pressure-only**
path: verified native SU2 run -> distributed pressure -> C3D10 nodal loads ->
native CalculiX -> independently replayable combined archive. It is available
through Python, the CLI and ANVIL's guided pressure-study dialog. The dialog can
preview verified loads, run CalculiX and load the retained result into ANVIL.

## Supported envelope

- Canonical WHISPER SU2 8.5.0 steady Euler execution with captured inputs,
  output hashes, equation residuals and force/moment histories passing release
  gates. Euler is inviscid; shear and thermal loads are not included.
- Completed Windows saved-3D Euler capsules are also supported. Their captured
  receipt and full inventory are replayed before the same equation-residual and
  force/moment stability gates are applied. The source receipt is not rewritten
  as a canonical run. A pressure bundle identifies its capsule receipt hash and
  retains the original source files for independent replay.
- Dimensional SI output, metre mesh, +x aft, +y right, +z up. ANVIL's model must
  already use that same frame. No inferred units or automatic alignment.
- One convex planar wall patch, coincident with a named ANVIL C3D10 face region.
  Different triangulations are supported. Holes, offsets, curved edges, warped
  quads, reversed normals, partial coverage and extrapolation are rejected.
- An unloaded, restrained, linear elastic solid. Existing loads are rejected to
  prevent accidental addition of the same CFD load twice.

This qualification does **not** establish complete-aircraft coupling, viscous
traction, conjugate heat transfer, large displacement, transient FSI or flight
envelope validity. Interface mesh refinement is required: conservation alone
does not establish a converged local load distribution or stress field.

For the planar method described here, choose **Coincident planar patch:
quadratic transfer** in the pressure dialog. The other methods retain their own
projected/shared-boundary coverage contracts. The initially-converged uniform
flow checkbox exposes the explicit policy below and defaults to off.

## Use

Install both applications from the same checkout. The optional `coupling` extra
adds SciPy and PyCCX; WHISPER stays a separate application dependency.

```powershell
python -m pip install -e './structures/anvil[coupling,gmsh,test]' -e ./aero/whisper -e ./software/owned-process

python -m whisper.pressure_exchange C:\runs\cfd-run C:\runs\pressure-packet --marker wing --reference-pressure-pa 101325
python -m anvil.cfd_transfer C:\runs\pressure-packet C:\models\solid-case.json --region wing_upper --output C:\runs\coupled --preview
python -m anvil.cfd_transfer C:\runs\pressure-packet C:\models\solid-case.json --region wing_upper --output C:\runs\coupled --calculix C:\CalculiX\ccx_static.exe
python -m anvil.cfd_transfer --inspect C:\runs\coupled\one-way-ARCHIVE
```

Select the actual physical opposing/reference pressure explicitly. The force
uses `absolute_pressure - reference_pressure`; choosing zero applies absolute
pressure. SU2 surface CSV may supply either dimensional Pressure or the complete
dimensional conservative state. For a declared constant-gamma ideal gas only,
pressure is reconstructed as `(gamma - 1) * (rhoE - |rhoU|^2 / (2*rho))`.
Pressure coefficients alone are rejected. Fluid cell ownership determines the
normal pointing from the solid into the fluid, regardless of boundary winding.

`--criteria criteria.json` supplies explicit WHISPER convergence criteria. The
optional `--allow-initially-converged` policy accepts a failed residual-drop
gate only when **every recorded equation residual** already meets the absolute
threshold. This is useful for a uniform flow initialized at its solution; it
does not relax residual or stability limits. Both choices are saved and replayed.

## Transfer and evidence

Linear CFD triangle pressure is integrated into consistent CFD nodal forces.
Quadratic solid interpolation defines displacement operator H; load transfer
uses H transpose. This preserves total force, reference-coordinate moment and
discrete virtual work. Rigid translations/rotations and quadratic displacement
fields are regression tested on nonmatching interface meshes. The map cannot
repair inconsistent geometry.

The producer captures a bounded run snapshot (256 files, current shared byte limits), verifies
its recorded inventory and numerical gates, and publishes a fresh bundle.
Inspection recomputes the pressure field from that source. ANVIL freezes it
before solving and retains `cfd/`, `solid/`, `unloaded-case.json`, `pressure.json`
and `transfer.json` in a new `one-way-*` archive. Call
`anvil.cfd_transfer.read_one_way_run(path)` to replay CFD extraction, transfer,
the native solid deck, native results and physical checks. Hashes detect drift;
they are not an authenticity signature. The solver-free `--inspect` command
performs that same replay. The model and CFD evidence are frozen before launch;
failed or canceled solves keep those reviewed inputs and a `coupling-run.json`
lifecycle record. Cancellation is checked during capture and interpolation as
well as native execution. A failed or canceled archive cannot be opened as a
successful coupled result. Preview does not require an output directory.

## Native acceptance, 2026-11-16

Executed on Windows using SU2 8.5.0, Gmsh 4.15.2 and CalculiX 2.23. A uniform
Mach 0.3 flow supplies 101325 Pa absolute pressure to a 1 m² patch. The opposing
pressure is 100325 Pa. The solid is 0.1 m thick, E = 10 MPa, nu = 0, fixed at its
bottom face; analytical compression is -10 micrometres.

| Check | Result |
| --- | --- |
| Native CFD | Completed; absolute residual/stability gates passed under the explicit initially-converged policy |
| Transferred resultant | (0, 0, -999.9999999999633) N |
| Moment about origin | (-499.9999999999814, 499.9999999999847, 0) N m |
| Coarse CFD interface, 169 points | Mean displacement -10.4055 micrometres; 4.055% error |
| Fine CFD interface, 625 points | Mean displacement -10.0480 micrometres; 0.4804% error |
| Structural mesh | 322 nodes / 137 C3D10 elements |
| Native solid checks / combined archive replay | Passed |
| Focused regression after review | 22 passed |

The mean displacement is sampled at the CFD interface vertices. These two
meshes demonstrate decreasing transfer error on this benchmark, not general
mesh independence. Repeat the retained acceptance using explicit installed
executable paths and a fresh output folder:

```powershell
python structures/anvil/scripts/validate_one_way_coupling.py --output C:\runs\one-way-acceptance --su2 C:\SU2\SU2_CFD.exe --calculix C:\CalculiX\ccx_static.exe
```

The script writes `acceptance.json` and retains all solver evidence. It fails
unless the fine-interface mean displacement is within 2% of the reference.
