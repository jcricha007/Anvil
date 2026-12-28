# Experimental cylindrical bending

**Coreweave** · Select one zone and use Curved fibers. Supply the global
zero-degree reference projected at the first triangle and a ply angle.
Purple arrows are a temporary orientation preview transported around
shared edges. Coincident edges must match exactly. Flipped winding,
folds of 90 degrees or more, gaps splitting the zone, nonmanifold edges
and conflicting paths (>1e-6 unit vector difference) stop the preview.
The saved planar frame and schedule remain unchanged.

**Anvil** · Run this benchmark with an independently replayable imported
section directory. It uses the analyzed stack and the source frame at
the clamp. A user-specified circular geometry replaces the flat midsurface.
Preview arrows do not supply a structural mesh. Supply new global tip force
in N and end moment about +y in N m. For the synthetic Skin archive use

```
python -m anvil.coreweave_cylinder RUN --radius-m .08 --arc-m .12566370614359174 --width-m .04 --force-n 0 0 .1 --moment-nm 0
```

The clamped circular sector starts along x and bends toward negative z.
Thin Kirchhoff–Love cylindrical bending constrains transverse strains,
in-plane shear, transverse curvature and twist. Use only a uniform strip
with these restraints. The circumferential constitutive block is width
times [[A11,B11],[B11,D11]]. At each midpoint use equilibrium to project
the end load into tangential force and bending moment. Integrate virtual
work against each unit end action. The JSON retains every station at 16,
64 and 256 panels. Compare displacement in m, rotation in rad and energy
in J. No general shell, transverse shear, local instability or strength.

## Acceptance bounds

For the symmetric synthetic 1 mm stack, R = 80 mm, width = 40 mm,
Fz = 0.1 N, compare the quarter-circle response against the integral
of sin²θ/EA + R²(1−sinθ)²/EI over arc length, giving
Fz [πR/(4EA) + (3π/4−2)R³/EI]. Require decreasing error at 8, 32 and
256 panels and <2e-5 relative at 256. The straight limit must agree with
Fz L³/(3EI) within 1e-5. Check rigid rotation to 1e-14 m and reversal
of extension for reversed asymmetric stacks under pure end moment.
Restrict use to benchmark studies. The radius and arc length must each
be at least 20 thicknesses, arc at most π, deflection below 5% of arc,
end rotation below 0.05 rad and sampled extreme strain below 1%.
