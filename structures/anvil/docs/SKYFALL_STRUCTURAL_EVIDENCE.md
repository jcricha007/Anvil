# ANVIL / SKYFALL structural evidence boundary

## Practical end goal

A human should be able to select a structural design in SKYFALL, inspect its
geometry/material/load scope, explicitly execute an admitted ANVIL workflow,
recover or cancel it without affecting other applications, review native-checked
results, and retain/export evidence without confusing solver execution with
engineering qualification. An agent should use the same versioned capabilities
and admitted operations, not unrestricted shell access or arbitrary plugins.

## This increment

ANVIL supplies protocol 1 pure-byte structural-project and saved-run inspection.
SKYFALL supplies explicitly accepted file bindings and bounded read-only capture.
The native API performs no file access, solver discovery, subprocess invocation,
DAT/FRD replay, application launch or writes. The host reads through its existing
retained-handle resource boundary, pins source bytes to the accepted reference,
and checks the saved host/scope before capture and before UI delivery.

Supported sources are `structural_project` schema 1.0 JSON and explicitly selected
`structural_project_run` `run.json` archives. Inspection checks manifest hashes,
project identity, child request/case associations, recorded executable identity,
record order, numerical finiteness and recorded aggregate consistency. Completed,
failed and cancelled manifests are distinguished. All displayed stresses,
displacements, energies, strains and check values remain **recorded claims**.
Hashes establish captured consistency, not authenticity or physical correctness.
`native_replay=not_performed`, `physical_qualification=not_assessed` and
`engineering_qualified=false` are intentional, mandatory outputs.

First-host envelope: 16 MiB/file, 128 MiB captured members, 2,000 inventory entries,
five levels, 5,000 project nodes and 2,000 C3D10 elements, bounded JSON/report size.
Boolean structural scalars are conservatively rejected rather than coerced.
Larger valid native projects remain standalone-only until a separately reviewed
host envelope is available. Host/source binding checks perform additional bounded
reads outside the displayed captured-member byte count. A 120-second cooperative
deadline cannot forcibly interrupt a running Python validation call. Cancellation
and navigation retain ownership until the worker acknowledges completion; no
late success or failure can attach to a different selection.

## Remaining readiness gates, in order

1. Review and exact-head Windows acceptance of this read-only boundary and UI.
2. Inventory supported native workflows and expose an honest capability catalogue:
   structural projects first; other static, modal, contact, thermal, transient and
   study workflows require their own bounded schemas and acceptance coverage.
3. Add explicit owned structural execution, pinned solver identity, cancellation,
   timeout/recovery, native replay and retained evidence. Reuse shared process
   ownership rather than importing arbitrary executables into the host process.
4. Add result exploration/visualization and traceable exports with units, boundary
   conditions, assumptions and native checks visible. Keep recorded versus freshly
   replayed evidence separate.
5. Validate installed Windows distributions and missing/incompatible application
   behavior. ANVIL updates must disable only incompatible ANVIL capabilities, not
   SKYFALL or other applications. Preserve protocol compatibility contracts.
6. Add local-agent operations only through explicit typed, scoped, auditable
   authorizations and the same cancellation/retention machinery as human controls.
7. Establish engineering acceptance separately: solver/reference benchmarks,
   mesh/time/mode convergence where applicable, material/load suitability and
   human review. No passing software test establishes design qualification.

This increment does not mark ANVIL or the complete SKYFALL integration ready.
