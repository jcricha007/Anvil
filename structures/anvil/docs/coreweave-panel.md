# Experimental flat laminate panel

Use a conforming rectangular grid with a common right-handed frame,
continuous midsurface and equal-thickness, thin, perfectly bonded regions.
The interpolation uses bilinear u,v and the conforming bicubic Bogner–Fox–
Schmit plate with w, w,x, w,y and w,xy at each corner. Physical derivatives
are shared. The strain vector uses engineering shear and curvatures
(−w,xx, −w,yy, −2w,xy). Four-point Gauss integration in each direction
retains all A, B and D components. Kirchhoff–Love kinematics omit transverse
shear deformation. No shear properties are inferred. Use a separate model
for a thick, shear-sensitive or sandwich panel. No buckling or joints.

Check the six rigid modes, constant generalized strain, reversal of B and
conforming ownership before solving. Subsequent numerical targets are
1e-4 relative force, moment and work errors, less than 1% change on the
last two meshes and 2% against matching reference responses.
