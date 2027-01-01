# Shared installed studies

## Material and case identity

Run from a reviewed solution under **HELIX installed assembly → Studies**. Each exported record includes the solved preview and report identifiers plus the member properties, evidence and separate mesh, mass, stiffness, load, static, modal and buckling identities. Local cards use a property digest as a revision. A FOUNDRY card keeps its original ID, revision and evidence digest. Elastic modulus is in GPa, density in kg/m³, Poisson ratio dimensionless and isotropic member axes are installed XYZ.

**FOUNDRY and COREWEAVE substitutions** offers a static trial and a separate **Rebuild baseline with these cards** operation for isotropic FOUNDRY documents. The standalone FOUNDRY repository supplies the `skyfall.foundry` reader. Keep that matching reader available when reopening a baseline with embedded cards. The original HELIX revision pin is enforced. Use a new HELIX export for a deliberately revised upstream assignment. A rebuild keeps node and cell identities fixed, regenerates mass loads and stiffness, solves the new case and leaves the old solution intact. Recompute studies from the new solution. Earlier results remain historical.

```powershell
python -m anvil.fitted_identity .\installed-case .\new-studies .\member-cards.json
```

The input maps each affected member name to a complete card document. Use the same load case and the newly solved baseline for all comparisons. Member or equipment changes affect the appropriate mass and stiffness inputs. Changing only the applied forces preserves the undamped modal identity and invalidates the static and buckling comparison. Each saved receipt still requires its own reviewed baseline.

## Quadratic limits

Straight C3D10 substitutions integrate the degree-two stiffness and consistent mass loads across planar ply cuts using second barycentric moments. The tests cover the isotropic limit, a two-modulus laminate under prescribed quadratic displacement, consistent force and a FOUNDRY rebuild with a density change. Flat laminate substitutions remain static trials with zero transverse Poisson coupling. Use C3D4 for ply failure recovery. The signed ply limits must match the source revision. Use the exact pinned material revision for an S–N curve on a FOUNDRY member. Extrapolation remains disabled.

## Sizing and traceability

In Strength, select a member rebuilt from an embedded FOUNDRY card and choose
**FOUNDRY yield**. Only a yield strength recorded in Pa with basis design_allowable
is accepted by that control. A manual yield value stays available as a screening
input. Imported criteria must match the original card, revision and evidence.
Reports retain calculated margins and mesh trends alongside blocking reasons.
Physical correlation remains a separate decision. No numerical check grants
sizing approval. Near-zero fixed-probe comparisons use absolute numerical floors
of 1e-12 m and 1e-6 Pa. Review those floors for the scale of a new benchmark.

## Case envelopes

For each combination, compare the mechanical contribution, optional fixed pressure contribution, summed external wrench, inertia relief when selected, final applied wrench, reactions and six-component closure at the same origin. Forces are in N, moments in N m. The governing case and cell stay with the member quantity. Neither a combination nor an envelope predicts trim. A mechanical-only baseline can run without a WHISPER installation.
