# CalculiX 2.23 output-format fixture

Generated with the official Linux CalculiX 2.23 executable from the supplied
C3D10 input deck. One tetrahedron has a constant mixed six-component stress
field, applied through consistent face forces with six rigid-body restraints.
The fixture tests parsing, component ordering, checks and archive tamper handling.
It does not certify the executable installed on a user machine. The runtime
acceptance tests invoke the configured executable and solve fresh volume meshes.
