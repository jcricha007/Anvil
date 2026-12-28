param(
    [string]$Python,
    [string]$Step,
    [string]$Output,
    [string]$SU2,
    [string]$Calculix,
    [string]$Study,
    [string]$CfdRun,
    [switch]$NoView,
    [switch]$PreflightOnly
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
function Find-Program {
    param([string]$Explicit, [string[]]$Candidates, [string]$Name)
    if ($Explicit) { $Candidates = @($Explicit) }
    foreach ($candidate in $Candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return (Resolve-Path -LiteralPath $candidate).Path }
    }
    $command = Get-Command $Name -ErrorAction SilentlyContinue
    if (!$Explicit -and $command) { return $command.Source }
    throw "Cannot find $Name. Supply its executable path as a script parameter."
}
$Python = Find-Program $Python @(
    (Join-Path $repo 'structures\anvil\.venv\Scripts\python.exe'),
    (Join-Path $repo 'aero\whisper\.venv\Scripts\python.exe')
) 'python'
$SU2 = Find-Program $SU2 @(
    (Join-Path $env:LOCALAPPDATA 'Programs\SU2\v8.5.0\runtime\bin\SU2_CFD.exe')
) 'SU2_CFD'
$Calculix = Find-Program $Calculix @(
    (Join-Path $env:LOCALAPPDATA 'Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe')
) 'ccx'
if (!$Step) { $Step = Join-Path $repo 'aero\Dumb_Bodies_CFD\Vulcan\Rev_001\aircraft_cfd.step' }
$Step = (Resolve-Path -LiteralPath $Step).Path
if (!$Output) { $Output = Join-Path $env:TEMP ('anvil-vulcan-' + [guid]::NewGuid().ToString('N')) }
$Output = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $Output) { throw 'Choose a new output folder; existing results are preserved.' }
$savedPythonPath = $env:PYTHONPATH
$savedEncoding = $env:PYTHONIOENCODING
try {
    $env:PYTHONPATH = @(
        (Join-Path $repo 'structures\anvil\src'),
        (Join-Path $repo 'aero\whisper\src'),
        (Join-Path $repo 'software\owned-process\src'),
        $savedPythonPath
    ) -join [IO.Path]::PathSeparator
    $env:PYTHONIOENCODING = 'utf-8'
    $preflight = "import gmsh, pyccx, oxcart_owned_process; from importlib.metadata import version; assert version('gmsh') == '4.15.2', 'Gmsh 4.15.2 is required'"
    if (!$NoView) {
        $preflight = "import gmsh, PySide6, pyvista, pyccx, oxcart_owned_process; from importlib.metadata import version; assert version('gmsh') == '4.15.2', 'Gmsh 4.15.2 is required'"
    }
    & $Python -c $preflight
    if ($global:LASTEXITCODE -ne 0) { throw 'Python dependency preflight failed. Use the ANVIL/WHISPER environment.' }
    if ($PreflightOnly) {
        Write-Host ('PASS: ' + $(if ($NoView) { 'non-view native' } else { 'native and viewer' }) + ' dependency preflight.')
        return
    }
    $arguments = @('-m', 'anvil.vulcan_pipeline', '--step', $Step, '--output', $Output, '--su2', $SU2, '--calculix', $Calculix)
    if ($Study) { $arguments += @('--study', (Resolve-Path -LiteralPath $Study).Path) }
    if ($CfdRun) { $arguments += @('--cfd-run', (Resolve-Path -LiteralPath $CfdRun).Path) }
    if (!$NoView) { $arguments += '--view' }
    Write-Host 'Running the Vulcan Euler screening fixture. This is a homogeneous solid demonstration, not an aircraft strength qualification.'
    & $Python @arguments
    if ($global:LASTEXITCODE -ne 0) { throw 'Vulcan acceptance failed; inspect acceptance.json and the retained stage logs.' }
    Write-Host "PASS: native CFD, pressure transfer, CalculiX checks and archive replay. Results: $Output"
} finally {
    $env:PYTHONPATH = $savedPythonPath
    $env:PYTHONIOENCODING = $savedEncoding
    Write-Host "KEEP RESULTS: $Output"
}
