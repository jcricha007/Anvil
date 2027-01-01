# Weighed print selection

Use the HELIX printed CAD reader merged in Anvil PR #28. The comparison module
can be tested separately. It never launches a slicer.

1. Run `python -m anvil.printed_evidence KIT JOB` and save the UTF-8 JSON
   output. KIT contains printed.json and tagged STEP files. JOB is the exact
   sliced job file. Keep the profile, STEP and job hashes unchanged.
2. Set the mass, radial CG and coupon error limits before collecting data.
   Record the printer, material, FOUNDRY revision and snapshot SHA-256, and
   the aircraft-to-build orientation in degrees (extrinsic XYZ). Weigh every
   part and the selected assembly independently. Record the balance and jig
   source. Use aircraft XYZ millimetres and grams. State absolute uncertainty
   for mass and radial CG. Set provenance to measured only for physical tests.
3. Run `python -m anvil.printed_evidence KIT JOB FORM.json`. Examine signed
   prediction errors and uncertainty-inclusive bounds, including per-part
   discrepancies that could cancel in the assembly. A missed limit exits 1.
4. For each optional coupon set, use that part's build_sha256 in the report
   to bind its records. Under parts.NAME.coupons supply build_sha256, source,
   three distinct specimens, young_mpa and tension_mpa in print axes 1/2/3,
   uncertainty_pct, and card_sha256. Add --cards CARDS.json keyed by part.
   Use the exact JSON supplied to --cards with printed_evidence.digest. This
   compares only the pinned tensile moduli and strengths.

Printer, material identity, orientation and test provenance are declarations.
The job digest identifies the bytes supplied. It cannot verify machine execution
or FOUNDRY qualification. Validate print axes and deposition against the job.
No compression, shear, fatigue or structural qualification follows from a pass.
