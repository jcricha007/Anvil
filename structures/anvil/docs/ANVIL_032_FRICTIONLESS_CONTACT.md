# ANVIL 032 — checked planar frictionless contact

032 adds a complete first contact workflow: define two blocks, mesh them separately,
close an initial gap, unload and inspect the native contact force, pressure and
physical gap. Contact permits separation. It does not merge the two meshes or
create a conforming bond.

Open **File → Planar frictionless contact** in the 3D workbench. The setup editor
accepts geometry, material moduli, separate mesh sizes, optional interface
refinement, initial gap, approach targets and penalty stiffness. A background job
meshes, solves and independently replays the result. Cancellation retains native
evidence. Existing workbench models remain separate from this contact setup.

## Supported envelope

- Two coaxial rectangular blocks with equal width/height, straight-sided C3D10
  meshes and different elastic moduli. Poisson ratio is explicitly zero.
- Axial prescribed motion. Left xmin is fixed in X; right xmax moves in -X by
  the positive prescribed approach. Each body's ymin and zmin planes use normal
  rollers. Both bodies remain restrained when the interface is open.
- One planar frictionless face-to-face pair: left xmax master, right xmin slave.
  Native CalculiX 2.23 surface-to-surface penalty contact uses an explicit linear
  pressure–overclosure stiffness **K in Pa/m**. No automatic initial adjustment.
- Initial gap at most 0.1% and approach magnitude at most 0.2% of the smallest
  block dimension. Up to four targets, 2,000 combined tetrahedra, bounded mesh
  preparation, native timeout and archive byte budgets.
- Optional 031 interface refinement on both opposing faces, with independent
  bulk mesh sizes. Every accepted native increment must pass all checks.

Friction, general Poisson response, arbitrary CAD contact, curved interfaces,
large sliding/rotation, force-driven free bodies, plasticity, contact modes and
thermal contact remain outside 032. This is the qualified first contact layer,
not a general assembly contact solver or a stress-accuracy certification.

## Explicit displacement stages

Each target is reached through ten explicit native static steps. Default native
intermediate displacement ramps produced a discrepancy between CDIS penetration
and the gap reconstructed from U in development tests. Explicit displacement
stages passed both checks, including the initially touching and softer-penalty
cases. Do not replace this schedule with one interpolated boundary ramp without
repeating that qualification. Each stage may retain native cutback evidence.

Target, stage, native step and increment identities remain in the archive and
CSV. Pseudo-time records load progression; it is not physical time. A terminal
native increment can share a rounded printed time with the previous increment
only at the minimum step size; its increment identity remains distinct.

## Independent checks and analytical reference

Every native DAT nodal and element table must have the exact expected identities,
finite values and matching accepted STA history. DAT uses four integration points
per tetrahedron. ANVIL recomputes infinitesimal strain from U, verifies linear
stress/strain and native energy density, integrates element forces, and checks
support reactions, global/body force and moment balance, interface force transfer,
planarity, absence of shear/tension, the penalty law, contact point area/resultant
from spring energy, and a 1% strain envelope.

For this axial, zero-Poisson envelope, let A be the section area and
`C = L_left/E_left + L_right/E_right`. For approach d and initial gap g:

```text
pressure = max(d - g, 0) / (C + 1/K)
force = A * pressure
signed gap = max(g - d, 0) - pressure/K
strain energy = A * pressure^2 * C / 2
penalty energy = A * pressure^2 / (2*K)
```

Finite penalty compliance changes the answer. Increasing K is a sensitivity
study, not a guaranteed improvement. A converged native run that fails any check
is retained as failed evidence and cannot be opened as a checked result.

The review shows each error, limit and utilization. Main consistency checks use
2e-4 times the corresponding response scale. Reference force/stress/energy use
2e-3; individual contact pressure points use 5e-3. Displacement, interface
planarity and gap use 2e-6 times the maximum commanded motion. Scales use the
peak analytical response over all requested targets, with explicit small floors
for entirely open cases. These are absolute engineering tolerances within this
envelope; they do not imply relative accuracy of vanishing quantities.

Native face-to-face DAT CDIS is negative for penetration in the qualified 2.23
fixtures. Positive physical opening is independently reconstructed from the two
interface positions because inactive contact points are absent from DAT. The
open-patch native centroid/normal is undefined; CalculiX prints NaN there. The
reader accepts that unused metadata only for an empty, zero-force/zero-area
patch; all recovered physical fields must be finite.

## Review and export

- History table and approach–reaction plot, with separate loading/unloading
  target curves. Both contact force and actuator force use forces **on the model**.
- Select a frame to see physical checks and strain/penalty energies.
- Spatial review of physical displacement, maximum unaveraged IP von Mises per
  element, or maximum native contact-point pressure per slave face. The latter
  is a face maximum, not an averaged nodal traction. Inactive faces display zero.
- Deformation scale affects display only. The signed-gap readout always uses
  physical displacement. Positive gap is separation; negative gap is penetration.
- Checked history CSV and selected-frame VTU with physical displacement, body IDs,
  reference coordinates, unaveraged element stress maxima and request identity.
  Exports replay the archive first and refuse stale evidence or overwrite of an
  existing output. Archive contents are immutable through the review.

The archive embeds both meshes, exact deck, native DAT/STA, process/version logs,
derived fields and a hashed inventory. Review does not require Gmsh or CalculiX.
Checksums establish consistency, not cryptographic authorship.

## Qualification

Six fresh Gmsh/CalculiX 2.23 benchmarks passed on Linux:

| Case | Combined C3D10 elements | Peak compression force [N] | Final signed gap [m] |
|---|---:|---:|---:|
| Close 10 µm gap to 15 µm approach, release | 400 | 2621.559 | 1e-5 |
| Move apart by 5 µm | 400 | 0 | 1.5e-5 |
| Initially touching, compress 5 µm, release | 400 | 2621.559 | approximately 0 |
| Softer penalty, K = 1e14 Pa/m | 400 | 2590.993 | 1e-5 |
| Swap the two mesh densities | 400 | 2621.559 | 1e-5 |
| Refine both contact interfaces | 508 | 2621.559 | 1e-5 |

Default geometry uses two 40 mm blocks, a 20 × 20 mm section, moduli of 70 and
210 GPa, K = 1e15 Pa/m, and 12/9 mm bulk mesh sizes. A separate recorded native
fixture uses a deterministic 6/48-element pair for fast offline replay tests.
Mutation tests exercise changed pressure, topology identities, incomplete output,
deck changes, derived fields, symlinks, unlisted files and stale exports.

Windows validation remains the PR acceptance gate. From `structures/anvil`:

Local release checks: **1,104 passed, 134 skipped** in the full ANVIL suite;
**33 focused tests passed** and the separately enabled Qt control test passed.
All six fresh native benchmark archives and the recorded fixture passed final
independent replay. Skipped optional solver/display gates are not claimed as
accepted. Live Windows rendering remains unverified. No GitHub Actions ran.

```powershell
& .\scripts\Test-Contact.ps1 -CalculiX 'C:\Users\YourName\AppData\Local\Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe' -DesktopChecks -NativeChecks -Launch
```

The script creates an isolated validation venv, records source/install/focused/full/
desktop/compile evidence, runs all six fresh native benchmarks and opens the
closure/release result. Without NativeChecks, Launch opens the recorded fixture.

CLI routes: `run-contact`, `export-contact-input`, `inspect-contact-run`,
`export-contact-csv`, `export-contact-vtu`, `contact-schema`, `acceptance-contact`.
Start with [the recipe](../examples/planar-contact.json).

## Sources and next work

The adapter follows the official [CalculiX 2.23 manual](https://www.dhondt.de/ccx_2.23.pdf),
sections 6.7.7, 6.10.2, 7.22–7.24 and 7.130. Existing Gmsh 4.15.2 handles the
separate volume meshes and local size fields. No new solver dependency is added.

Next contact work should qualify nonzero Poisson response, general surface
selection and curved/nonuniform pressure benchmarks before exposing arbitrary
assembly contact. Transient thermal and forced dynamics remain separate roadmap
milestones; neither is implied by this contact release.
