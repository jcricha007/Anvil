# Explicit structural model preparation in SKYFALL

This increment prepares a **new copy** of an accepted ANVIL `structural_project`
JSON. It never executes CalculiX, imports PyCCX, renders a deck, remeshes, changes
an existing source, or qualifies a design.

## Human workflow

1. Save the SKYFALL project and select its accepted ANVIL structural-project
   reference. Load editable settings explicitly.
2. Use the quick controls to change a selected body’s E [Pa] and Poisson ratio,
   edit a named case’s increasing factors, or duplicate it under a unique name.
   These edits update the advanced settings and invalidate any prior preparation
   authority. Review the SI settings JSON. It contains project name, timeout, exactly one
   material for every existing named body, and the complete load-case list.
   Existing selections are listed for reference. Change only these fields.
3. Prepare a new copy. Native ANVIL validation checks materials, named regions,
   constraint assignments, load semantics and factor ordering. Every independent
   compiled case must have nonzero excitation. Mesh identity, element/body
   membership, bonds and named selections remain unchanged.
4. Register the copy separately. SKYFALL saves a native reference plus an
   **unvalidated** source-linked artifact. Select that new reference to inspect
   it; registration does not run an analysis.

The quick controls and JSON editor are explicit authoring surfaces, not an automatic material,
load or boundary-condition recommendation. Factors scale forces and prescribed
translations proportionally from zero in independent linear-static solves. They
are not time-history steps. Pressure is inward on native face selections; a
resultant force on node selections is distributed by native ANVIL semantics.

## Publication and recovery

Each operation uses a new `.skyfall-anvil-models/am_<uuid>` directory with immutable
`intent.json`, `project.json` and `result.json` records. Publication never overwrites
an existing operation. Original accepted bytes and host metadata are checked
before publication and before delivery. Registering is a separate owner-thread
save guarded by the existing SKYFALL journal.

Cancellation/deadlines are cooperative. Wait for the worker to acknowledge before
navigation. Editing or changing selection invalidates delivery; completed output
may still exist and is preserved. Find preserved operations and explicitly inspect
one before registration. Recovery validates the exact stored intent and reproduces
pure in-memory preparation to compare bytes. It does not resume incomplete writes,
rerun a solver, or silently alter the host. An incomplete or modified operation
remains untouched and unregistered.

Receipt `project_bytes_sha256` identifies exact serialized output bytes; the
inspection summary `project_sha256` remains the native canonical model digest.
They serve different purposes and are not interchangeable.

Source/project budget: 16 MiB, the inspection envelope of 5,000 nodes / 2,000
C3D10 elements; editable settings: 64 KiB; at most 16 cases / 32 independent solves.
Local path admission is optimistic, not a sandbox against a concurrent hostile
local process. Boundaries/materials/loads remain the user's engineering choices.

## Execution remains separate

Preparation requires only normal ANVIL core dependencies. Native solving/export
requires optional PyCCX 0.2.0 and explicit supported CalculiX 2.23 availability.
Missing dependencies must disable only the relevant capability, not SKYFALL.

The next execution gate must preserve `run_structural_project` and its native
child validation, but place the entire descendant tree inside creation-time
Windows Job ownership. It needs private runtime/work roots, explicit pinned binary
identity, project-wide time/resource budgets, cancellation with verified cleanup,
and durable interrupted/incomplete receipts outside native archive finalizers.
Recovery must never relaunch or kill a reused PID. No passing preparation or
software-smoke result establishes physical or engineering qualification.
