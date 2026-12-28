# Native contact fixture

`closure_release.zip` is a CalculiX 2.23 native run of the default planar contact
recipe using the deterministic 6/48-C3D10 meshes in `contact_test_support.box_mesh`.
Both blocks have separate node IDs. It closes a 10 µm gap to 15 µm approach and
releases to zero approach through explicit native static stages.

The archive contains exact input, DAT/STA, logs, checksummed inventory and derived
fields. Replay recomputes every check; no solver is executed during fixture tests.
Fresh Gmsh nonmatching/refined-mesh qualification is separate in `acceptance-contact`.
