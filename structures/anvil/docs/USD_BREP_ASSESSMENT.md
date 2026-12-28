# USD BRep and ANVIL

Reviewed 2026-10-29 against NVIDIA-Omniverse/usd-brep main
`3fd5b9548d19aa8c12c29bc9637a96d42a06f8a5` (2026-10-22; VERSION 1.0.1).
Decision: **useful candidate for optional CAD exchange; defer adoption**.
This is a source/documentation assessment, not a completed round-trip benchmark.

## What it could contribute

USD BRep includes the SMLib solid-modeling kernel, NURBS/analytic geometry,
topology, boolean/fillet/sweep/offset operations, geometry validation/healing,
surface tessellation and OpenUSD BRep import/export. Its omniSolid schema stores
`BrepArray` geometry; the related UsdSolid schema remains a proposal. Thus it is
more than a USD file reader, but ANVIL has no present need for a second kernel.
See the [upstream README](https://github.com/NVIDIA-Omniverse/usd-brep/blob/3fd5b9548d19aa8c12c29bc9637a96d42a06f8a5/README.md).

The best ANVIL fit is exchanging exact boundary geometry with USD-based tools,
while retaining the current meshing/analysis path. A potential route is:
SolidWorks or another CAD producer → STEP → OpenCASCADE BREP → USD BRep;
inbound USD BRep → OpenCASCADE BREP → ANVIL/Gmsh. This route is a proposed
integration design, not an already validated ANVIL feature. The source converters
operate on `.brep`, not native SolidWorks or nTop documents.

[`occt_to_usd`](https://github.com/NVIDIA-Omniverse/usd-brep/blob/3fd5b9548d19aa8c12c29bc9637a96d42a06f8a5/tools/occt_to_usd/README.md)
reads ASCII/binary OpenCASCADE BREP, including solids/shells/faces/compounds.
[`usd_to_occt`](https://github.com/NVIDIA-Omniverse/usd-brep/blob/3fd5b9548d19aa8c12c29bc9637a96d42a06f8a5/tools/usd_to_occt/README.md)
writes ASCII BREP, one output per BrepArray prim. Both need the schema plugin
and a source build; they are not included in the release packages. Surface
tessellation does not supply the qualified C3D10 volume mesh or any FE solve.

Possible later benefits include a geometry handoff to Omniverse/USD ecosystems
and a shared exact-geometry scene. ANVIL would still need its own stable mapping
from CAD faces/bodies to material, support and load assignments. Neither those
assignments nor reliable assembly semantics should be assumed to survive a
round-trip. It does not add structural, thermal, modal or contact physics.

## Reasons not to make it a current dependency

Upstream's [known issues](https://github.com/NVIDIA-Omniverse/usd-brep/blob/3fd5b9548d19aa8c12c29bc9637a96d42a06f8a5/KNOWN_ISSUES.md)
include import/UV-trim problems, repairs that can report success without valid
geometry, closed-surface seam defects, tessellation limitations, and unsupported
OCCT circle/ellipse extrusion/revolution cases. It also reports a Windows
in-process conflict between its bundled OpenUSD and PyPI `usd-core` 26.8.
These directly affect ANVIL's Windows geometry workflow; a converter should be
isolated and independently validated before any shape becomes analysis input.

The main library uses Apache-2.0. The [third-party notices](https://github.com/NVIDIA-Omniverse/usd-brep/blob/3fd5b9548d19aa8c12c29bc9637a96d42a06f8a5/THIRD_PARTY_NOTICES.md)
also cover its bundled OpenUSD and other components. Preserve and review the
exact distribution's notices if it is eventually packaged; this review does
not treat the entire binary bundle as Apache-only.

## A bounded future experiment

Trigger it when a real USD producer/consumer is needed. Pin the converter and
runtime in a separate environment/process and keep current STEP/BREP import as
the baseline. Use box, cylindrical hole, fillet, curved NURBS and multi-body
fixtures. Archive original/intermediate/output bytes and converter diagnostics.
Check declared units, transforms, body/shell counts, closure, orientation,
volume, surface area, face mapping and geometric deviation at explicit tolerances.
Then remesh through the existing Gmsh path and compare reactions, displacements
and stress away from singularities with the direct STEP/BREP reference.

Reject partial conversion or invalid healed shapes. Require Windows packaging,
cancellation/failure containment and stable model assignments before exposing a
USD import option. Keep this experiment behind nonlinear sensitivity, assembly,
3D thermal and modal work unless a concrete USD exchange requirement changes
the priority.
