# Send an Anvil result back to Coreweave

Use **Save analysis** on a section imported from a saved Coreweave zone.
In the Anvil runtime, run the following command with the saved run directory.

```
python -m anvil.coreweave_review RUN --case-id cruise --publish cruise.cwrun
python -m anvil.coreweave_review cruise.cwrun
```

The new file holds the three original archive members and a case label. Choose
a stable case ID for successive load revisions. Without one, the manual case
key depends on zone ID and loads. Load revision includes axes and signed
resultants. A changed name alone leaves the revision unchanged.

Replay checks the archive and recalculates the section. The JSON response uses
local ply stresses in Pa and engineering strains. An edited stack or material
is a variant and loses the source ply associations. A successful replay cannot
establish whether the design, source geometry or loads are current. The files
are portable integrity records and do not authenticate the publisher.
