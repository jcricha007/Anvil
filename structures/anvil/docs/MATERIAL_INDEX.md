# ANVIL material index: inspect before assigning

For a saved ANVIL structural project, run this with the normal ANVIL Python
environment:

```powershell
python -B -m anvil.material_index ".\project.json"
```

It reports the material label, Young's modulus in pascals, and dimensionless
Poisson ratio for every body. The legacy static material record does not
store source citations or density. Modal and thermal requests can have their
own density fields; this command does not inventory those request types.
No material is looked up by label, and no project file or solver input changes.

To compare an explicit body with a reference, prepare a local JSON file
with `schema_version: 1` and a `cards` array. Each card has a unique lowercase
`id`, a `label`, a `condition`, a `source` object (`reference`, `revision`,
`locator`), and a `properties` object (`young_modulus_pa`, `poisson_ratio`,
and optional `density_kg_m3`). Include the grade, condition and temperature
range where applicable. Use a source and values you have actually reviewed.

```powershell
python -B -m anvil.material_index ".\project.json" --catalog ".\materials.json" --map "BodyA=reviewed-card-id"
```

An exact number match is not proof that a body was modeled with that grade
or that the values apply to its service conditions. A card's citation is
declared by its author; the checker does not fetch or authenticate it.
No material property values are bundled by this draft.

Exit 0 means the report ran and any requested numeric comparisons matched;
exit 1 means a numeric discrepancy; exit 2 means unreadable or invalid input.
