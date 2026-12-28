# Recorded Poisson contact sensitivity fixture

`poisson.zip` contains five actual CalculiX 2.23 runs with Gmsh 4.15.2 meshes,
including exact decks, native DAT/STA and logs, requests, derived results and
hashed parent/child inventories. The fixture is a compact single-target study:
E = 70 GPa in both blocks, ν = 0.3, bulk sizes 25/16.7 mm, mesh factors 1.6/1/0.6,
penalty factors 0.1/1/10, 10 µm initial gap and 15 µm closing approach.

It is not the default full closure/release benchmark: that nine-case native
qualification is generated fresh by `acceptance-contact-studies`. The compact
fixture supports fast solver-free archive, mutation, comparison, export and
desktop tests. It ends closed and has 78/132/234 elements across its three mesh
levels. Every native child and the complete study replay independently. Only
parent comparisons were regenerated after refining the discrete-mesh criterion;
no native fields, deck or physical-check limits were altered in this fixture.

`opening.zip` records the separate ν = 0.3, equal-modulus Gmsh benchmark with
-5 µm approach. Its entirely open, rigid-translation history exercises the
near-zero kinematic-strain replay rounding case across CPU math kernels.
