# Third-party notices

Original ANVIL application code follows the Project Oxcart root `LICENSE`.
Installing a dependency does not transfer ownership of its code to Oxcart.

## SolidsPy

- Source: https://github.com/AppliedMechanics-EAFIT/SolidsPy
- Installed release: `solidspy==1.1.0.post1`, optional `solidspy` extra.
- License: MIT. Copyright (c) 2015–2018 Juan Gomez and Nicolás Guarín-Zapata.
- Full upstream notice: [docs/SOLIDSPY_LICENSE.txt](docs/SOLIDSPY_LICENSE.txt).
- ANVIL calls the installed library; no upstream source is copied into the adapter.

SolidsPy installs NumPy, SciPy, Matplotlib, easygui, and meshio (currently pinned
by upstream to 3.0). ANVIL also uses Pydantic; pytest is development-only.
Their installed distributions carry their own license notices. A future bundled
EXE/installer must collect notices for its exact dependency set before release;
0.1 distributes source and installation instructions, not a bundled binary.

## MYSTRAN bridge

ANVIL 006 contains an original deck writer based on the upstream card format.
No MYSTRAN source, executable or libraries are bundled. ANVIL 007 can optionally
execute a separately installed binary selected by the user and read its nodal
outputs. 008 adds original fiber-table parsing, coordinate conversion and
validation; 009 registers that native runner as an optional plane-stress backend. Neither vendors a native element implementation. It records the binary hash and reported version in each check archive.
The target source commit and implementation references are recorded in
[docs/ANVIL_006.md](docs/ANVIL_006.md) and [docs/ANVIL_007.md](docs/ANVIL_007.md) and
[docs/ANVIL_008.md](docs/ANVIL_008.md) and [docs/ANVIL_009.md](docs/ANVIL_009.md).
Native packaging will require its own
version and notice review. pyNastran was used only as an isolated development
reader check; it is not an ANVIL dependency or an integrated solver.

The remaining planned/deferred repositories in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)
are references/candidates only. ANVIL does not distribute or load their software.

## Gmsh — optional geometry mesher

Pinned separately installed package: `gmsh==4.15.2`; upstream:
https://gitlab.onelab.info/gmsh/gmsh ; documentation: https://gmsh.info/ .
Gmsh is copyright its authors and distributed under GNU GPL version 2 or later,
with its stated linking exception. Read the upstream LICENSE/credits and package
notices for the complete terms. ANVIL does not vendor Gmsh source or native binaries;
the optional pip dependency provides the API/library. Calling a subprocess does
not remove license obligations. Reassess complete component/transitive notices
before distributing a bundled application. This addition does not select or copy
the external-grid-generators bundle.

013 extends the existing separately installed MYSTRAN integration using CBAR/PBAR
input and nodal output checks. No additional runtime solver is added. Original
closed-form benchmark and bridge code reference the upstream MIT-licensed
[PBAR reader](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_PBAR.f90),
[CBAR reader](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/LK1/L1A-BD/BD_CBAR.f90),
and [BAR1 formulation](https://github.com/MystranSolver/MYSTRANSolver/blob/3a5913a904ee1adbda9fbcaf9c0a6af8e10f0f9f/Source/EMG/EMG3/BAR1.f90).

## ElmerSolver — optional native thermal adapter (015)

Source/release: https://github.com/ElmerCSC/elmerfem/tree/ab1ecf1b846f5f4e577434e6195153e3581304ed
(tag release26.2). Original ANVIL mesh/SIF generation, subprocess control and VTU
recovery reference upstream public formats/keywords. Elmer source and native
binaries are not vendored or installed by pip. The `thermal` extra provides SciPy
for native node-order binding, not Elmer itself.

The pinned root LICENSE.md states GNU GPL version 2; fem/LICENSES records mixed
component and external-library terms (including separate METIS/AMD notices).
Do not describe the complete solver/GUI distribution as uniformly LGPL or assume
subprocess execution removes obligations. Preserve the exact installed solver's
notices and review its component/transitive terms before bundled distribution.
Upstream files: [LICENSE.md](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/LICENSE.md),
[fem/LICENSES](https://github.com/ElmerCSC/elmerfem/blob/ab1ecf1b846f5f4e577434e6195153e3581304ed/fem/LICENSES).

015 extends the existing MYSTRAN MIT-format bridge to BAR sections, planar frames
and flat MIN3 shells. No upstream element assembly/solver implementation is
vendored. Native versions/hashes and preserved input/output identify the user's
runtime. New native scope remains experimental pending batch acceptance.

## ANVIL 016 — 3D solids and visualization

- **PyCCX 0.2.0**, copyright 2025 Luke Parry and Luktug Ltd., BSD-2-Clause.
  Optional `solids` extra. ANVIL calls its node/element set and result-request
  writers and FRD/DAT reader. The upstream execution wrapper, TET10 identity
  mapping and 3D von Mises helper are not used. Full notice:
  [PYCCX_LICENSE.txt](docs/PYCCX_LICENSE.txt).
  Source: <https://github.com/drlukeparry/pyccx>.
- **CalculiX 2.23** (Guido Dhondt), GPL version 2. Independently installed native
  solver invoked by a bounded process; no executable or source is vendored.
  Upstream distribution/license: <https://www.dhondt.de/>,
  <https://www.dhondt.de/gpl.htm>; corresponding solver source:
  <https://www.dhondt.de/ccx_2.23.src.tar.bz2>.
  The Windows setup helper downloads the upstream archive and preserves its
  README and bundled files. Native redistributions must retain the applicable
  solver and bundled-component licenses/source obligations; subprocess use is
  not an exemption.
- **PyVista 0.49.1**, copyright 2017–2026 The PyVista Developers, MIT.
  Optional `viewer` extra; full notice: [PYVISTA_LICENSE.txt](docs/PYVISTA_LICENSE.txt).
  Source: <https://github.com/pyvista/pyvista>.
- **VTK 9.7.1**, Kitware/contributors, BSD-3-Clause (with component notices in the
  upstream distribution). Optional `viewer` extra; package notice:
  [VTK_LICENSE.txt](docs/VTK_LICENSE.txt). Source: <https://github.com/Kitware/VTK>.

Gmsh 4.15.2 is also used for volume meshing; its existing license notice applies.
These four additions are direct user-selected integrations outside the original
spreadsheet rows. Numerical checking, archive binding, load integration and the
GUI/CLI remain original ANVIL code. Any future packaged installer must preserve
transitive notices as well as the direct notices listed here.

## ANVIL 017 — embedded Qt desktop and experimental coupling foundation

- **PyVistaQt 0.13.1**, MIT; optional `workbench3d`. Source:
  <https://github.com/pyvista/pyvistaqt>. Full package notice:
  [PYVISTAQT_LICENSE.txt](docs/PYVISTAQT_LICENSE.txt).
- **PySide6-Essentials 6.10.2 / Qt for Python**, installed metadata declares
  `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`; optional `workbench3d`.
  ANVIL uses QtCore, QtGui and QtWidgets. Upstream licensing and distribution
  terms: <https://doc.qt.io/qtforpython-6/licenses.html>; source:
  <https://code.qt.io/pyside/pyside-setup.git>. Preserve the upstream Qt/Shiboken
  component notices and applicable source/relinking obligations in any installer.
- **QtPy 2.4.3**, MIT, optional Qt binding abstraction. Source:
  <https://github.com/spyder-ide/qtpy>. [QTPY_LICENSE.txt](docs/QTPY_LICENSE.txt).
- **preCICE core 3.4.0**, LGPL-3.0; source:
  <https://github.com/precice/precice/tree/v3.4.0>.
- **preCICE Python bindings 3.4.0 (pyprecice)**, LGPL-3.0; source/license:
  <https://github.com/precice/python-bindings>,
  <https://github.com/precice/python-bindings/blob/develop/LICENSE.txt>.
  The separately selected native runtime is not bundled or automatically installed.
  Runtime loading/configuration validation was exercised; full paired coupling
  acceptance is pending a host with permitted socket networking. These are
  experimental protocol hooks, not a production FE/CFD participant integration.

The pre-existing PyVista/VTK/Gmsh/PyCCX/CalculiX notices also apply to the new
workbench. Original UI, interface-selection mapping, job orchestration,
configuration and reference-checking code remains under the repository license.


## ANVIL 018 interchange dependencies

- [meshio 3.0.0](https://github.com/nschloe/meshio): MIT; used for qualified Gmsh
  MSH reading only. Its legacy writers are not exposed. No source is vendored.
- [Trimesh 5.1.1](https://github.com/mikedh/trimesh): MIT; surface readers and
  closure/winding/component inspection. Gmsh, rather than Trimesh, generates
  FE volume meshes from suitable closed shells.
- [NetworkX 3.5](https://github.com/networkx/networkx): BSD-3-Clause, and
  [lxml 6.0.2](https://github.com/lxml/lxml): BSD-3-Clause package license with
  separately licensed libxml2/libxslt dependencies; installed for 3MF handling.
- [pywin32 311](https://github.com/mhammond/pywin32): Python Software Foundation
  license per package metadata; preserve its bundled component notices when
  distributing it. Optional Windows package; not installed on other platforms.
- OpenCASCADE remains the CAD kernel supplied by the existing Gmsh runtime;
  018 does not add a separate OCCT/OCP/FreeCAD distribution.
- Surface meshing uses the existing Gmsh wheel's Netgen optimization routine;
  its installed bundled-component notices apply. A standalone Netgen runtime
  is not installed or vendored by this batch.

SolidWorks and nTop are proprietary, separately installed/licensed tools.
ANVIL's bridge/INP importer code is original. Mock COM and nTop command tests are
not runtime qualification. A separate selected licensed nTop Automate runs
prepared notebooks; native SolidWorks part/assembly and nTop acceptance remain
required. The three IGES fixture files are simple ANVIL-authored box CAD
exports generated with OCCT for tests; OCCT/OCP is not a runtime or test-install
requirement for consuming these fixtures. The example INP is synthetic and is
not a vendor nTop artifact. No binaries from either commercial tool are bundled.

### ANVIL 019 eigenanalysis

The existing CalculiX 2.23/PyCCX 0.2.0 stack now performs modal and linear buckling analysis, including documented MATRIXSTORAGE exports. ANVIL eigen readers/audits and beam-reference checks are original project code. No additional runtime dependency or upstream solver source is added.

## Optional FEniCSx conduction runtime (048)

- DOLFINx / FEniCSx 0.11.0: LGPL-3.0-or-later,
  <https://github.com/FEniCS/dolfinx/tree/v0.11.0>.
- FFCx/UFCx 0.11.0 and UFL 2026.1.0: LGPL-3.0-or-later;
  <https://github.com/FEniCS/ffcx>, <https://github.com/FEniCS/ufl>.
- Basix 0.11.0: MIT, <https://github.com/FEniCS/basix>.
- PETSc / petsc4py: BSD-2-Clause, <https://petsc.org/release/about/license/>.

These optional native packages are separately installed, not vendored or bundled.
Conda package metadata verified the FEniCS licenses above; the resolved runtime
package identities/hashes are in `docs/ANVIL_047_CONDA_LINUX64.txt`. Preserve each
upstream license and notices if redistributing a runtime. Integration scope and
qualification are documented in `docs/ANVIL_048_FENICS_CONDUCTION.md`.

## Optional Kratos 10.4.4 runtime (051)

This product includes Kratos Multi-Physics technology.
This product includes Kratos Structural Mechanics technology.

Core: Copyright (c) 2016, Pooyan Dadvand, Riccardo Rossi, CIMNE.
Structural Mechanics: Copyright (c) 2016, Riccardo Rossi, Roland Wuechner, CIMNE.
The verified core and StructuralMechanics licenses are BSD-4-Clause, including
advertising acknowledgment and non-endorsement clauses:
<https://github.com/KratosMultiphysics/Kratos/blob/master/kratos/license.txt>
<https://github.com/KratosMultiphysics/Kratos/blob/master/applications/StructuralMechanicsApplication/license.txt>

Core, StructuralMechanics and LinearSolvers are separately installed from pinned
PyPI 10.4.4 wheels; no upstream source or native binary is vendored here. Preserve
all respective upstream notices and license/disclaimer text if redistributing
the native runtime. The ANVIL adapter is original code, using the public Kratos
API and independently audited native fields.
