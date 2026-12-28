# ANVIL 033 — Poisson response and contact sensitivity studies

033 extends the planar contact workflow with uniform lateral Poisson expansion
and a reproducible mesh/penalty study. Open **File → Contact mesh and penalty
studies**, inspect or edit the SI plan, choose CalculiX 2.23 and run. The job
executes five native solves, independently replays every accepted increment,
and presents separate mesh and penalty comparisons. Cancel retains incomplete
evidence; incomplete or physically failed studies cannot be reviewed as passed.

## Qualified material extension

The existing 032 zero-Poisson, two-material workflow remains supported. Nonzero
Poisson ratio is now accepted from 0 through 0.35 **only when both Young moduli
are equal**. The rectangular blocks retain equal width/height, planar interfaces,
normal rollers on each ymin/zmin plane, fixed left xmin in X and prescribed
right xmax approach. These constraints allow uniform free lateral expansion
under compression and remove rigid motion when contact opens.

For compressive pressure p, the additional analytical fields are:

- Axial strain: -p/E; lateral strains: νp/E.
- Transverse displacements: u_y = νpy/E and u_z = νpz/E.
- Transverse and shear stresses: zero.

The independent replay uses the full isotropic 3D elastic constitutive law,
reconstructed kinematic strain and native stress/energy fields. It additionally
checks lateral displacement and transverse stress. The axial finite-penalty
reference in [032](ANVIL_032_FRICTIONLESS_CONTACT.md) still applies.

The original zero-Poisson archive/deck/check contract is preserved exactly.
For nonzero Poisson ratio only, interface planarity and native/reconstructed/
reference gap checks allow **5 ppm of peak commanded displacement**, versus
2 ppm in 032. The adjustment bounds the measured small variation when lateral
expansion changes contact pairing; it does not remove gap or planarity checks.
Prescribed/lateral displacement checks retain 2 ppm, and individual native
contact pressure retains its 0.5% peak-pressure tolerance. Some exploratory meshes
failed local pressure or kinematic checks and remained rejected. Increasing
mesh density or penalty stiffness does not guarantee acceptance or accuracy.

The material extension does not qualify differing moduli with nonzero Poisson
ratio, curved or arbitrary CAD contact, nonuniform pressure, friction, large
sliding/rotation, plasticity, thermal contact or contact modes. A future extension
needs its own spatial pressure/gap benchmarks before removing these limits.

## Study plan and comparisons

The default uses two 40 mm long, 20 × 20 mm blocks with E = 70 GPa and ν = 0.3.
It closes a 10 µm gap to 15 µm approach and then releases to zero approach.

| Series | Levels | Held fixed |
| --- | --- | --- |
| Mesh | Bulk sizes multiplied by 1.2, 1, 0.75; optional interface size follows the same factors | Material, geometry, target history, penalty K = 1e15 Pa/m |
| Penalty | K multiplied by 0.1, 1, 10 | Exactly the finest mesh pair, material, geometry and target history |

The middle penalty shares the finest-mesh/base-penalty result, giving five
unique solves. The archive requires three distinct mesh pairs and one executable
identity. Mesh provenance must match each requested Gmsh 4.15.2 geometry/size.
Penalty cases must reuse identical mesh payloads, not merely similar element
counts. Every target uses the final accepted native increment at that target;
comparisons never match arbitrary peak frames from different histories.

Each level reports element counts, median interface facet areas, target force,
maximum contact-point pressure, physical signed gap and strain/penalty energy.
CSV contains all target samples and their study identity. The review table opens
any child in the checked contact-cycle viewer. That viewer now includes physical
Y/Z displacement fields so lateral expansion can be inspected separately from
axial approach. Display scale never changes physical results or gap readouts.

### Meaning of the criteria

- **Realized refinement:** each body gains elements between successive levels;
  total interface facet count increases; neither interface loses facets. Since each interface has fixed area, mean
  facet area cannot increase. Median areas are reported separately because
  triangle redistribution can change a median without reducing facet count.
  Gmsh's discrete triangulation can leave one face unchanged at one level.
- **Mesh criterion:** the last two levels' maximum changes across all requested
  targets must meet the requested relative limit (default 0.005). Force,
  pressure, gap and energies use fixed peak analytical scales over the whole
  history, so open/zero-response targets do not create divisions by zero. Gap
  uses peak commanded motion; spring energy uses peak total energy.
- **Penalty criterion:** the last two levels' force/pressure/gap/strain-energy
  changes, the finest level's penetration/overclosure fraction, and its force
  deficit relative to the analytical hard-contact limit must all meet the
  penalty limit (default 0.005). Spring-energy changes are reported separately;
  that energy intentionally vanishes as K grows.

For axial compliance C = L_left/E_left + L_right/E_right, the analytical penalty
compliance fraction is 1/(1 + KC). It is printed alongside the measured fraction.
The hard-contact force is A(d-g)/C for d > g. This is an analytical comparison,
not an additional solved case. All adjacent comparisons remain available; only
the last pair governs the configured sensitivity criterion.

**criteria_met** means these declared sensitivity criteria passed for this
uniform-pressure model. It is not a Richardson extrapolation, GCI estimate,
validation of arbitrary contact stress, or proof of mesh independence.
**criteria_not_met** remains a complete, reviewable/exportable result and returns
CLI exit code 1. Native/physical failure or cancellation is a distinct failed
archive that cannot masquerade as a completed study.

## Replay and evidence

The study inventory covers its request, mesh evidence and every child archive,
including native decks, DAT/STA, version/process logs and derived results. Opening,
exporting or reviewing a child replays the complete study and checks identities.
No solver or mesher is required for replay. Changed reports, unlisted files,
symlinks, recipe substitution, altered comparisons, incomplete series, mixed
solver identities and improper mesh reuse are refused. Checksums establish
consistency, not authenticated authorship. Replayed kinematic-strain **error**
comparisons allow an absolute 1e-17 floor to accommodate near-zero cancellation
in fully open rigid translation across BLAS kernels. Physical acceptance limits,
request/deck identities and stored physical fields are not loosened. A dedicated
opening fixture and mutation test bound this exception.
Aggregate byte/element/time budgets
remain enforced. Failed or cancelled work is retained for diagnosis.

## Native qualification

The default native study produced 235, 400 and 650 combined C3D10 elements.
At K = 1e15 Pa/m the peak compression force is approximately **1748.470 N**.
The last mesh pair changes maximum native point pressure by approximately
**0.104%** of peak reference pressure. At K = 1e16 Pa/m the force is approximately
**1749.847 N**, penetration is approximately **0.439 nm**, and the measured
penetration/overclosure fraction is approximately **0.0088%**. Release returns
to an open 10 µm gap with zero contact force.

Additional fresh native runs qualify ν = 0.15, initially touching ν = 0.35,
opening at ν = 0.3, and the zero-Poisson limit at equal modulus. All six 032
native benchmarks are rerun by the Windows wrapper as regressions. Local full-suite validation passed **1,139 tests, 135 skipped**. The focused
contact/study suite passed 65 tests before the additional opening-roundoff test;
that regression is included in the final full suite. Both separately enabled
Qt control tests passed. Final replay of the default study, compact fixture and
four additional material cases passed under Haswell, Sandybridge, Prescott and
SkylakeX BLAS kernels. Optional skips are not accepted solver/display gates.
Windows execution and live rendering remain pending. No GitHub Actions ran.

## Windows and CLI

From `structures/anvil`:

```powershell
& .\scripts\Test-ContactStudies.ps1 -CalculiX 'C:\Users\YourName\AppData\Local\Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe' -DesktopChecks -NativeChecks -Launch
```

The wrapper creates an isolated venv, records source and environment evidence,
runs focused/full/desktop checks, nine new native cases and six legacy contact
cases, then opens the fresh study. Without NativeChecks it opens the recorded
compact fixture described in its README. Windows execution and live rendering
remain the user acceptance gate.

CLI commands: `run-contact-study PLAN --output DIR --executable CCX`,
`inspect-contact-study ARCHIVE`, `export-contact-study-csv ARCHIVE --output CSV`,
`contact-study-schema`, and `acceptance-contact-studies --executable CCX`.
The [default study plan](../examples/contact-study.json) is directly editable.

No new external dependency is added. This deepens existing CalculiX/Gmsh
workflows; PrePoMax remains an external workflow/comparison reference. Next
contact work is nonuniform pressure and general surface selection; transient
thermal and forced dynamics remain independent roadmap milestones.
