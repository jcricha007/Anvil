# Matched WHISPER / ANVIL pressure-transfer review

Keep the two routes distinct:

- **One-way:** retained, reviewed WHISPER pressure → conservative planar load
  transfer → linear static CalculiX response. No fluid feedback.
- **Two-way:** experimental preCICE serial implicit equilibrium on a clamped
  patch. Structural displacement moves the CFD boundary, and pressure forces
  return to ANVIL. One equilibrium window is not a physical time history.

To generate and replay both routes against the **same** pressure packet,
unloaded solid and region, add `--review-both` to the existing
`scripts/validate_two_way_coupling.py` invocation in the reviewed Linux/WSL
environment. This adds a native one-way solve and a `dual_path_review` section in
the existing acceptance report; the normal two-way-only invocation is unchanged.
Use a new output directory. Do not reuse or overwrite the old benchmark output.

The same read-only comparison can be run independently of the solver binaries:

```console
python -m anvil.coupling_review PATH_TO_ONE_WAY_ARCHIVE PATH_TO_TWO_WAY_ARCHIVE
```

Both original archive readers recompute their acceptance checks. Matching
hashes or a stored “passed” flag alone do not suffice. The review rejects a
different baseline pressure record, unloaded structural case, interface region,
unsupported one-way mapping, or failed replay. It reports the one-way force
and moment balances separately from the two-way force/displacement equilibrium
checks. It never starts a solver or registers a result in SKYFALL.

## Remaining qualification

1. Run the matched benchmark on exact reviewed source with pinned native
   executables. Preserve both archives and prove relocation/replay, nonzero
   pressure feedback, and explicit failure for cancellation/nonconvergence.
2. Independently compare a tractable reference response and refine both meshes
   plus coupling tolerances. Declare permitted result variation and record
   force, moment, and displacement convergence. A single successful window is
   software/native integration evidence, not a mesh-converged result.
3. Bind any future SKYFALL publication to exact source and archive revisions,
   and keep stale results visible but ineligible as new inputs. Require explicit
   selection before run or publication. Qualify wider interface geometry or
   transient/thermal physics separately; none are supported by this review.

Design references: [existing one-way route](WHISPER_ONE_WAY_COUPLING.md),
[experimental two-way route](WHISPER_TWO_WAY_COUPLING.md),
[preCICE implicit checkpoint semantics](https://precice.org/couple-your-code-implicit-coupling),
and [preCICE mapping constraints](https://precice.org/configuration-mapping).
