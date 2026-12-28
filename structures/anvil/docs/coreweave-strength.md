# Reviewing zone strength

In Anvil, save a laminate section imported from a Coreweave project. Use
Strength assessment with that saved section, an explicit load factor and
sourced allowable cards at the same environment. Save the assessment.
In Coreweave choose Review Anvil analysis → Open run and select the **assessment**
directory. Retain its source subdirectory. The configured Anvil runtime must
include the strength dependencies. Portable .cwrun packets contain unassessed
sections only.

Anvil verifies the archive and regenerates the controlling maximum-stress mode
at each face. Demand includes the load factor. Zero demand has no finite
reserve or margin. The viewer sorts by utilization and marks values above 1.
Select a row for the card source, revision, factor and mapped station.
Selection on the model requires an unchanged project geometry and zone
schedule. A face describes one section at its stated load, with no spatial
interpolation or failure progression.

Envelope compares compatible assessments opened in the session (up to 24
entries). It retains one complete case per face with deterministic case-ID
tie breaking. Only the last opened load revision for each ID in that zone
is eligible. A case ID derived from the loads treats edited loads as a
separate case. Refresh replays from disk. The history cannot establish
freshness of an external loads database or qualify an allowable.
