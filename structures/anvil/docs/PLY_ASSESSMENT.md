# Installed laminate and life screens

For C3D4 and straight C3D10 sections select the COREWEAVE zone, frame and
stack revision. Supply positive magnitudes in MPa for each signed strength.
Leave f12_normalized blank everywhere for maximum stress. To request
plane-stress Tsai-Wu provide a sourced biaxial coefficient F12/sqrt(F11 F22)
strictly between -1 and 1 for every material. Zero is an explicit choice.
Report the source, revision, conditioning and stress factor. The reserve
factor is the positive multiplier to reach the envelope under proportional
loading. Utilization is its reciprocal. The failure index is separate.

For quadratic displacement, strain varies linearly across a straight parent
tetrahedron. Recovery samples each clipped ply vertex, including intersections
at ply boundaries, in the local ply frame. Both criteria are convex for the
permitted coefficients. The reported point identifies a maximum on the cut,
including either side of an interface. No delamination, progressive damage,
nonlinear failure, buckling or certification is inferred.

For an isotropic fully reversed history, optionally supply one lower life in
cycles per measured S-N amplitude. The lower curve must be positive,
decreasing and bounded by nominal life. The program interpolates each curve
in log space and reports the upper Miner sum separately. This is a supplied
bound, without an inferred confidence level, mean stress correction, or
extrapolation. Physical validation and resolved local peaks remain required.
