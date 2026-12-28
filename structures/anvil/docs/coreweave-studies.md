# Saved analysis studies

Keep runs and packets under a common folder. In Review Anvil open a run,
then New study from run. Save a new .cwstudy file in that folder. Open
study shows the revision list. New case assigns a fresh ID. Add revision
keeps the chosen case ID. Choose explicitly changes the starred revision.
Open replays the stored evidence and the active set before displaying a
snapshot. Reopen the study to refresh it. If a file moved, relink the
affected revision to identical evidence. A missing active case blocks the
comparison. Renaming and choosing only change the index.

For explicit SKYFALL registration use the Coreweave and SKYFALL packages
and a configured Anvil runtime with the required readers installed.

```
python -m skyfall.analysis_registration project.json folder/run.cwstudy with-analysis.json --anvil-python PATH
```

Use a new manifest name in the same directory. The command creates separate
unqualified JSON review receipts for the selected section, coupon and
strength records. Retain the full evidence directories for future replay.
The receipt does not establish upstream freshness or carry the solver files.
Comparison ZIPs stay on their existing independent review path.
