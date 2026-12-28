# ANVIL 027 — checked sequential 3D thermoelasticity

ANVIL 026 could solve and inspect steady solid temperatures. Version 0.27.0
uses that checked temperature field as an input to a separate CalculiX 2.23
small-strain elastic solve. The thermal geometry is the structural reference
geometry. Both original native outputs are retained and independently replayed.

## Contract and boundaries

- One to eight conforming bodies on the identical straight-sided C3D10 mesh.
  Node order, coordinates, face regions, provenance, element partition, names
  and bonds must match the thermal source exactly. No remesh interpolation.
- Each body has constant isotropic E, nu ≤ 0.49 and expansion coefficient in
  1/K. Negative expansion is supported. Temperatures use Kelvin, geometry metres,
  force newtons, stress pascals and elastic energy joules.
- All bodies share one explicit initial stress-free reference temperature.
  Different reference temperatures by body are not silently approximated.
- Zero prescribed displacement, nodal/surface mechanical loads and shared-node
  perfect bonds retain the 025 constraints. Supports/nodal loads at interfaces,
  loaded faces touching interfaces and intersecting bond junctions are refused.
- Native solutions use `*STATIC` without `NLGEOM`. Both thermal and total strain
  are limited to 1%; this is a declared small-strain envelope, not a strength or
  yield criterion. Materials are example inputs, not qualified material data.
- This is sequential one-way coupling. Deformation does not alter conductivity,
  temperature or thermal geometry. No plasticity, contact, transient heat,
  temperature-dependent properties or coupled equilibrium iteration is claimed.

The first step replays the source thermal archive. A prepared request contains
its request/report SHA-256 identities and the recovered native temperatures.
Before solving or exporting input, all source bindings are checked again.
The completed run embeds the original thermal run in `thermal-source.zip`;
moving the completed run does not require the original external source folder.
Reopening verifies the bounded ZIP and replays the embedded thermal evidence
without executing Elmer or CalculiX. Zip members must be unique, uncompressed,
safe relative regular files, with no links, traversal or encrypted data.
The embedded ZIP must fit the existing 64 MiB per-file budget. The completed
archive retains the static 64-file / 512 MiB total bounds.

## Native conventions and independent checks

CalculiX constant-alpha expansion is measured from the initial temperature.
`*EXPANSION, ZERO=...` alone does not establish the stress-free state. ANVIL
writes `*INITIAL CONDITIONS, TYPE=TEMPERATURE` for every node at the common
reference, then a `*TEMPERATURE` value for every original node in the static step.
This gives `epsilon_thermal = alpha (T - Tref) I`. Quadratic temperature
interpolation matches C3D10. The documented C3D10 thermal-gradient/checkerboard
limitation remains a mesh-sensitivity concern; no linear temperature projection
or switch to C3D10T is hidden in the adapter.

Native `E` is total strain. The reader preserves its tensor shear convention;
independent constitutive calculations and exported strain fields use engineering
shear. Checks independently recover displacement gradients, subtract thermal
strain, compare `sigma = C epsilon_elastic`, integrate native stress into nodal
forces, and check support reactions, body/global force and moment balance, and
nodal action/reaction at bonds. Nodal stress averaging is not used for review.

The energy identity includes thermal strain:

`2 U_elastic + integral(sigma : epsilon_thermal) dV = sum(f_applied · u)`.

A fully restrained heated solid has positive elastic energy and zero applied
force work, balanced by negative thermal-strain work. A mechanical-only energy
check would incorrectly reject this physical solution. Native energy density
is also compared with elastic strain/stress and integrated independently.

Physical error limits are explicit in `error_limits`, with errors and their
utilization (`error / limit`) retained. Each utilization must be ≤ 1:

| Quantity | Limit |
| --- | --- |
| Forces / bond transfer | `1e-7 N + 2e-4 × max(sum nodal load norms, sum reaction norms)` |
| Moments | Force limit × maximum mesh span |
| Kinematic strain | `1e-12 + 2e-4 × max(total, thermal strain magnitudes)` |
| Fixed displacement | `1e-12 m + 2e-4 × max(abs(u))` |
| Constitutive stress | `1e-4 Pa + 2e-4 × stress_scale + 2e-6 × DAT_strain_operand_scale` |
| Energy | `1e-10 J + 2e-4 × max(abs(2U)+abs(thermal work)+abs(external work), abs(2 native U))` |
| Energy density | `1e-8 J/m³ + 2e-4 × native density scale + 2e-6 × strain_scale × stress_scale` |

The DAT rounding term accounts for its six-decimal scientific-notation total
strain when subtracting thermal strain leaves near-zero elastic strain. This
term is derived from the native total strain and material stiffness.

Exact input/deck binding is retained across CPU libraries. Written nodal loads
are quantized to 12 digits of the explicit resultant scale, avoiding library
roundoff at mathematically zero quadratic surface weights. Physical checks use
the unquantized original loads. Thermal temperatures remain unchanged.
Recovered replay fields use absolute-operand Float64 roundoff bounds from the
verified case/native output (`256 eps × number of elements` accumulation factor).
Stored magnitudes cannot enlarge those bounds. Native fields retain the existing
scalar comparator; physical limits are unchanged, and review/export returns the
recomputed values. Checks in `run.json` must also match the saved result record.

## Use

Install `.[test,solidspy,gui,thermal,workbench3d,interchange]`. Elmer 26.2 and
CalculiX 2.23 remain separately installed native executables.

```powershell
python -m anvil schema thermoelastic-setup
python -m anvil prepare-thermoelastic-solid PATH_TO_CHECKED_THERMAL_RUN --settings examples/thermoelastic_composite.json --output thermoelastic-request.json
python -m anvil export-thermoelastic-input thermoelastic-request.json --thermal-source PATH_TO_CHECKED_THERMAL_RUN --output runs
python -m anvil solve-thermoelastic-solid thermoelastic-request.json --thermal-source PATH_TO_CHECKED_THERMAL_RUN --output runs
python -m anvil inspect-thermoelastic-run PATH_TO_CHECKED_THERMOELASTIC_RUN
python -m anvil export-thermoelastic-csv PATH_TO_CHECKED_THERMOELASTIC_RUN --output exports
python -m anvil export-thermoelastic-vtu PATH_TO_CHECKED_THERMOELASTIC_RUN --output exports/thermoelastic.vtu
python -m anvil.thermoelastic_review_ui PATH_TO_CHECKED_THERMOELASTIC_RUN
```

The settings file assigns materials by the thermal body's name and permits
named support regions plus explicit nodal supports and mechanical loads.
The example matches the `left`/`right` bodies of the 026 composite-bar example;
it uses a fixed left face and illustrative elastic/expansion data.

The 3D workbench File menu runs a prepared request with its checked thermal
source and the structural CalculiX selection. Jobs are cancellable; late
cancellation retains evidence without opening a result automatically. Closing
during a run follows the existing worker shutdown flow. The editable structural
model is preserved. Reopening a completed result needs only its own directory.
Temperature/body/displacement/IP-stress views and probes include thermal and
elastic strain. Display deformation scale cannot change physical field values.

Thermal and coupled temperature views use one color and one value label when
`Tmax - Tmin <= 1e-9 max(1 K, |Tmin|, |Tmax|)`. This is a display resolution only:
the notice says "Uniform at display precision" and reports the actual temperature
span. The native composite has a roughly `1.11e-8 K` span around 350 K, which must
not appear as a full rainbow. Larger spans retain their gradient with distinct
legend labels; all legend text is light against the dark viewport. Source fields,
probes, exports and physical acceptance tolerances are unchanged.

## Fresh native qualification

Nine structural references use four fresh Elmer thermal solves. Every thermal
and structural archive is replayed. Analytical references are separate formulas,
not an in-process FE solve or stored native expected values.

| Reference | Independent expectation |
| --- | --- |
| Uniform free expansion | `u = alpha ΔT x`, zero stress |
| Contraction | Same with negative alpha |
| Fully constrained heating | `u=0`, `sigma_xx=yy=zz=-E alpha ΔT/(1-2nu)` |
| Heating plus axial load | Add uniaxial elastic displacement/stress to free expansion |
| Zero expansion coefficient | Recover the mechanical axial solution |
| Isothermal reference | Zero thermal strain, displacement and stress |
| Two-material axially restrained bar | `sigma=-alpha ΔT L / sum(L_i/E_i)`; piecewise affine axial displacement and equal/opposite bond force |
| Compatible gradient, coarse/fine | Different conductivities/expansion coefficients with `alpha_i/k_i` equal and reference at interface temperature; global compatible quadratic displacement, zero stress; 194 → 326 elements |

Fresh Linux results: all nine passed. Maximum displacement error was `5.01e-12 m`,
maximum stress error `3.334 Pa` and maximum interface-force error `0.001334 N`.
Each reference uses its own explicit limit: displacement `1e-10 m + 2e-5 × expected
maximum`, stress `2 Pa + 2e-5 × expected maximum`, interface force `1e-4 N + 2e-5 ×
expected magnitude`. The composite stress is about -58.333 MPa, so its 3.334 Pa
native-output rounding error is far below its limit. These simple references do
not qualify arbitrary geometry or singular peak stress.

The pinned 026 thermal source revision remains
`ab1ecf1b846f5f4e577434e6195153e3581304ed`. This build used GCC/gfortran 13.3,
system BLAS/LAPACK and bundled UMFPACK, with MPI/GUI/Post disabled.
Elmer executable SHA-256: `efc30b371c1b1bc010e177d577ecc1eb9fd12f1efe8669c512e61bb013d3f5c0`.
Official Linux CalculiX 2.23 executable SHA-256:
`31be21fc2f0902bd9a05acc2651dbac6dc2a2573dabbf235e39a38cb6f458862`.
Runtime banners and hashes identify the binaries; the Elmer source pin is
adapter/build provenance, not an assertion about the user's installed binary.
All nine archives replayed under Haswell, Sandybridge, Prescott and Nehalem
OpenBLAS kernels (36 combinations). Physical limits were unchanged.

The checked composite fixture retains original native bytes and its embedded
thermal source. See [fixture provenance](../tests/fixtures/thermoelastic_native/README.md).
Final local validation on Python 3.12.14 / Linux:

- Full suite: **916 passed / 118 skipped / 1034 collected**.
- Focused coupled/assembly/thermal desktop and workspace suite: **88 passed /
  2 native-gated skips** with Qt/VTK routing enabled.
- Native short-workspace/pre-cancellation regression: **1 passed**.
- Nine fresh end-to-end analytical references and 36 CPU-kernel archive replays
  passed; the documented clamped composite example also passed a native solve.
- Python compile, PowerShell syntax parsing and source whitespace checks passed.
  Original fixed-width native FRD whitespace is intentionally retained.

John confirmed Windows execution and manual graphics acceptance on 2026-10-31
at head `3ce41d9dd55df354c1767efcd581efc717e86979`. He verified the uniform
350 K display, scale-independent probes, equal/opposite interface forces, all
18 physical checks, CSV/VTU exports and reopening with both native replays.
PR #272 merged at `88e87012a7bf2991bc83b96198f7107ebbd6665e`.

The subsequent temperature-display correction passed all nine real Qt/VTK
thermoelastic, thermal and assembly review/spatial/workbench checks. These include
the native nearly uniform field, exact zero temperature, a retained `1e-4 K`
gradient, readable legends and unchanged scalar data through display scaling.
Rendered uniform and 100 K gradient views were also inspected. The Windows
desktop gate now includes all three affected viewers.

## Windows gate

From `structures/anvil` at this PR's exact head:

```powershell
& .\scripts\Test-ThermoelasticSolids.ps1 -DesktopChecks -NativeChecks -Launch `
    -CalculiX 'C:\Users\YourName\AppData\Local\Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe' `
    -Elmer 'C:\Program Files\Elmer 26.2-11c118114\bin\ElmerSolver.exe'
```

The script creates a fresh Python 3.12 environment, runs focused/full/desktop
suites, compiles sources and runs the nine fresh native references. It records
JUnit, logs and `validation-summary.json`. Launch opens the fresh restrained
two-material composite. Without native checks, Launch opens the recorded fixture.

Manual checks:

1. Two bodies, transferred temperature 350 K, common reference 300 K, expansion
   coefficient `1e-5 /K`, moduli 70/210 GPa, nu=0 for this analytical benchmark.
2. Axial stress about **-58.333333 MPa**; interface force on left/right about
   **-23333.333333 / +23333.333333 N**. Axial displacement at the interface is
   **-13.333333 micrometres**, with axial displacement zero at both ends.
3. Rotate, switch temperature/body/displacement/IP-stress fields, inspect probes
   on both bodies, and change display scale while verifying temperatures/stresses
   remain unchanged. Export CSV/VTU outside the archive and reopen the result.

No GitHub Actions workflows are changed or dispatched. John handles merging.
Next: effective modal mass/participation and qualified mode/subspace tracking.
Different per-body stress-free states and remesh temperature interpolation remain
explicit thermal follow-ons rather than implied by this increment.

## Primary references

- [CalculiX 2.23 official manual](https://www.dhondt.de/ccx_2.23.pdf), sections
  6.2.7–6.2.8 (C3D10 thermal interpolation), 7.53 (`E`, `ME`, `ENER`),
  7.57 (expansion including initial temperature) and 7.77 (initial temperatures).
- [Official CalculiX downloads](https://www.dhondt.de/), Linux 2.23 executable.
- [026 thermal conventions](ANVIL_026_THERMAL_SOLIDS.md) and its pinned primary
  Elmer element, HeatSolve and native VTU writer references.
