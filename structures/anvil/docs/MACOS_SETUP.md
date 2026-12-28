# ANVIL development on macOS

The Python core, CLI and Tk workbench are intended to run on macOS as well as
Windows. This release adds native Tk font selection, platform-neutral archive
reopening and setup instructions. Linux tests and headless plots have been
verified; **native macOS desktop acceptance is still required**. No Windows
emulator or SolidWorks installation is required by the current ANVIL features.

## Prerequisites

Use one Python distribution consistently. The reference development version is
Python 3.12; the package requires >=3.12. A fresh macOS installation may not
include that interpreter or its Tk module. Do not copy the Windows virtual
environment to the Mac.

A reproducible Homebrew route is below. If `brew --version` fails, install
[Homebrew](https://brew.sh/) using its official instructions and follow its
printed Next steps to add it to your shell. Homebrew's supported OS versions
and prebuilt packages vary by machine/OS; check its installer requirements.
The formulas provide [Python 3.12](https://formulae.brew.sh/formula/python@3.12)
and the separate matching [Tk module](https://formulae.brew.sh/formula/python-tk@3.12).

```bash
brew install git git-lfs gh python@3.12 python-tk@3.12

git --version
python3.12 --version
python3.12 -m tkinter
```

Close the Tk test window to return to Terminal. If `_tkinter` is missing, check
that `python3.12` belongs to the same installation as `python-tk@3.12`; install
the matching Tk package and recreate the virtual environment if needed. A
python.org installation with working Tk is also usable; do not mix its Python
with Homebrew's Tk module. Use a maintained Python patch release supplied by
your chosen distributor.

## Authenticate and clone the private repository

The following uses the [GitHub CLI browser login](https://cli.github.com/manual/gh_auth_login)
and its [Git credential setup](https://cli.github.com/manual/gh_auth_setup-git).
Select the GitHub account that has Project-Oxcart repository access.

```bash
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git --hostname github.com
git lfs install

mkdir -p "$HOME/Developer"
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/Project-Oxcart/Project-Oxcart.git "$HOME/Developer/Project-Oxcart"
cd "$HOME/Developer/Project-Oxcart"
```

Run clone only once. If the repository already exists, enter that clone instead.
Skipping LFS downloads avoids pulling the aircraft CAD binaries for an ANVIL-only
session; it does not affect the Python source or JSON/mesh examples. Fetch the
CAD assets separately with `git lfs pull` if another Oxcart task needs them.

## Verify the ANVIL 005 PR

Run this from the repo clone once Git, Python and Tk work:

```bash
(
    set -e
    cd "$HOME/Developer/Project-Oxcart"
    git fetch origin
    git switch agent/anvil-005-portable-results
    git pull --ff-only origin agent/anvil-005-portable-results
    cd structures/anvil

    if [ ! -x .venv-mac/bin/python ]; then
        python3.12 -m venv .venv-mac
    fi
    .venv-mac/bin/python -m pip install -e '.[test,solidspy,gui]'
    .venv-mac/bin/python -m pytest
    .venv-mac/bin/python -m anvil integrations
    .venv-mac/bin/python -m anvil converge-project examples/tension-project-study.json --output runs
    .venv-mac/bin/python -m anvil
)
```

The parentheses give this verification block a subshell; a failed command stops
the block without changing your Terminal's normal shell settings. No activation
script is necessary. `.venv-mac` is covered by the repo's existing environment
ignore rules. Default generated `runs/` archives are also ignored by Git.

On a normal Mac desktop, the Tk workflow tests should execute. A skip for a
headless Tk display is not macOS GUI acceptance. A symlink test may skip if the
OS/account forbids symlink creation. Capture any failure and the interpreter
version rather than treating platform-specific failures as expected.

## Desktop acceptance

1. Open `examples/tension-mesh-project.json` through **Import mesh / project**.
   Its two supports and 1,000 N total force must remain assigned. The source-units
   dropdown applies only to raw `.msh`, never SI JSON.
2. Build, then run the three-level **Region mean ux / right** study. Expect
   4 / 16 / 64 triangles, ux=0.014285714 mm, 2 MPa stress and tolerance_met.
   Flat histories should no longer magnify roundoff into apparent growth.
3. Load the finest result and export a run. Use **Open run** in the header to
   reopen that run folder. It must restore the 45-node / 64-triangle result,
   mesh project and recorded support-band distance without another solve.
4. Reopen a single run folder copied from Windows. The same analysis data should
   load; original application/backend version records remain unchanged. Text
   files must be transferred byte-for-byte for the manifest hashes to match.
5. Select signed displacement and stress views. Edit the case JSON and confirm
   the restored result is cleared. Confirm native file dialogs, fonts and window
   controls work on the Mac.

A full-study archive contains separate runs under `levels/`; **Open run** accepts
one of those child run folders. Full-study history reopening is not implemented
in 005. You can still generate and export studies as in 004.

## Future launches and merged updates

```bash
cd "$HOME/Developer/Project-Oxcart/structures/anvil"
.venv-mac/bin/python -m anvil
```

After the PR has been merged, update the source on main:

```bash
(
    set -e
    cd "$HOME/Developer/Project-Oxcart"
    git status --short
    git switch main
    git pull --ff-only origin main
    cd structures/anvil
    .venv-mac/bin/python -m pip install -e '.[test,solidspy,gui]'
    .venv-mac/bin/python -m pytest
    .venv-mac/bin/python -m anvil
)
```

Use Git to transfer source changes between machines. Copy entire run directories
separately to transfer results. Virtual environments remain local to each machine.

## Solver integration status

From the spreadsheet, **SolidsPy and MYSTRAN are registered backends**. SolidsPy
is the optional pinned 1.1.0.post1 plane stress backend. MYSTRAN requires a separately
installed native 19.0.0 executable and its own acceptance tests on macOS; Windows
acceptance does not establish Mac compatibility. NumPy/SciPy, Pydantic and Matplotlib are support
libraries. Tk is the desktop toolkit. ANVIL's Gmsh file reader, region compiler,
refinement, studies and run reader are original code; importing a Gmsh file does
not mean ANVIL has integrated or launched the Gmsh application.

Planned work includes broader MYSTRAN structural contracts, Elmer for
thermal/structural work, and preCICE plus its Python bindings for later coupling.
SU2/OpenFOAM/CalculiX adapters are conditional participant choices, not working
integrations. Future native backends require their own macOS installation and
acceptance checks. See [repository decisions](REPOSITORY_DECISIONS.md) for all
36 spreadsheet entries, licensing holds and deferred alternatives.

## 015 batch on macOS

The Python services and desktop remain cross-platform. New native engineering
workflows are documented in [ANVIL_015_BATCH.md](ANVIL_015_BATCH.md). Install the
Python extras with `python -m pip install -e '.[test,solidspy,gui,gmsh,thermal]'`.
Separately install/build compatible native MYSTRAN 19.0.0 and ElmerSolver 26.2 for
macOS; Windows `.exe` files are not Mac runtimes. Select their actual executable
paths via `ANVIL_MYSTRAN_EXECUTABLE` / `ANVIL_ELMER_EXECUTABLE` and run
`python -m anvil acceptance --require-native --output runs`. No macOS native
acceptance is inferred from Windows or source-format tests. The new Engineering
window and the ordinary membrane application can be developed/tested separately
from native runtime availability.
