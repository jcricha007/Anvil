[CmdletBinding()]
param(
    [string]$OutputRoot,
    [switch]$DesktopChecks,
    [switch]$NativeChecks,
    [string]$CalculiX,
    [switch]$Launch
)

$ErrorActionPreference = 'Stop'
$ToolRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $OutputRoot) { $OutputRoot = Join-Path $ToolRoot 'runs' }
$RunRoot = Join-Path $OutputRoot ('verify-035-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $RunRoot -ErrorAction Stop | Out-Null
$RunRoot = (Resolve-Path $RunRoot).Path
$Python = Join-Path $RunRoot 'venv\Scripts\python.exe'
$Steps = [System.Collections.Generic.List[object]]::new()
$Summary = [ordered]@{
    milestone = '035'; source_commit = $null; status = 'running'
    native_status = 'not_run'; native_directory = $null
    study_directory = $null; demo_directory = $null
    desktop_requested = [bool]$DesktopChecks; steps = $Steps
}

function Invoke-Checked {
    param([string]$Label, [string]$Program, [string[]]$Arguments)
    Get-Command $Program -ErrorAction Stop | Out-Null
    $OutFile = Join-Path $RunRoot ($Label + '.stdout.log')
    $ErrFile = Join-Path $RunRoot ($Label + '.stderr.log')
    Write-Host ('Running ' + $Label + ' ...')
    $PreviousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $Program @Arguments 1> $OutFile 2> $ErrFile
        $ExitCode = $LASTEXITCODE
    } finally { $ErrorActionPreference = $PreviousPreference }
    $Steps.Add([pscustomobject]@{ name = $Label; exit_code = $ExitCode; stdout = $OutFile; stderr = $ErrFile })
    if ($ExitCode -ne 0) {
        if ($Label -eq 'desktop') {
            # Keep the inner Qt-process assertion, which can precede a long
            # pytest summary or graphics-driver diagnostic block.
            Get-Content $OutFile -ErrorAction SilentlyContinue | Write-Host
            Get-Content $ErrFile -ErrorAction SilentlyContinue | Write-Host
        } else {
            Get-Content $OutFile -Tail 30 -ErrorAction SilentlyContinue | Write-Host
            Get-Content $ErrFile -Tail 30 -ErrorAction SilentlyContinue | Write-Host
        }
        throw "$Label failed (exit $ExitCode). Evidence: $RunRoot"
    }
}

$GateNames = @('ANVIL_QT_TEST', 'ANVIL_QT_TEST_DISPLAY', 'ANVIL_GMSH_TEST', 'ANVIL_VIEWER_TEST', 'ANVIL_CALCULIX_EXECUTABLE', 'ANVIL_MYSTRAN_EXECUTABLE', 'ANVIL_ELMER_EXECUTABLE', 'ANVIL_FORCED_TEST', 'ANVIL_PRECICE_TEST', 'ANVIL_SW_IMPORT_TEST', 'ANVIL_NTOP_TEST', 'PYTHONPATH', 'PYVISTA_OFF_SCREEN', 'QT_QPA_PLATFORM')
$SavedEnvironment = @{}
foreach ($Name in $GateNames) { $SavedEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process') }
$NativeBinary = $CalculiX
if (-not $NativeBinary) { $NativeBinary = $SavedEnvironment['ANVIL_CALCULIX_EXECUTABLE'] }
if ($NativeChecks -and -not $NativeBinary) {
    $Candidates = @()
    foreach ($Command in @('ccx.exe', 'ccx_static.exe', 'ccx_2.23.exe')) {
        $Found = Get-Command $Command -ErrorAction SilentlyContinue
        if ($Found) { $Candidates += $Found.Source }
    }
    $Known = Join-Path $env:LOCALAPPDATA 'Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe'
    if (Test-Path -LiteralPath $Known -PathType Leaf) { $Candidates += $Known }
    $Candidates = @($Candidates | Select-Object -Unique)
    if ($Candidates.Count -eq 1) { $NativeBinary = $Candidates[0] }
}
Push-Location $ToolRoot
try {
    foreach ($Name in $GateNames) { [Environment]::SetEnvironmentVariable($Name, $null, 'Process') }
    $env:PYTHONPATH = Join-Path $ToolRoot 'src'
    if ($NativeChecks -and (-not $NativeBinary -or -not (Test-Path -LiteralPath $NativeBinary -PathType Leaf))) {
        throw 'NativeChecks requires -CalculiX or ANVIL_CALCULIX_EXECUTABLE pointing to CalculiX 2.23. No unique installation was found.'
    }
    Invoke-Checked 'source' 'git' @('rev-parse', 'HEAD')
    $Summary.source_commit = (Get-Content (Join-Path $RunRoot 'source.stdout.log') -Raw).Trim()
    Invoke-Checked 'source-status' 'git' @('status', '--short', '--', '.')
    Invoke-Checked 'venv' 'py' @('-3.12', '-m', 'venv', (Join-Path $RunRoot 'venv'))
    Invoke-Checked 'install' $Python @('-m', 'pip', 'install', '-e', '.[test,solidspy,gui,thermal,workbench3d,interchange]')
    Invoke-Checked 'versions' $Python @('-m', 'pip', 'freeze')
    Invoke-Checked 'full-suite' $Python @('-m', 'pytest', '-ra', ('--junitxml=' + (Join-Path $RunRoot 'full-suite.xml')))
    if ($DesktopChecks) {
        $env:ANVIL_QT_TEST = '1'
        Invoke-Checked 'desktop' $Python @('-m', 'pytest', 'tests/test_forced_dynamics_ui.py', '-ra', ('--junitxml=' + (Join-Path $RunRoot 'desktop.xml')))
        [xml]$DesktopResult = Get-Content (Join-Path $RunRoot 'desktop.xml') -Raw
        $DesktopCases = @($DesktopResult.SelectNodes('//testcase'))
        if ($DesktopCases.Count -ne 1 -or @($DesktopResult.SelectNodes('//testcase/skipped')).Count -gt 0) {
            throw 'The forced-response desktop check did not execute; a skip cannot pass this gate.'
        }
        Remove-Item Env:ANVIL_QT_TEST -ErrorAction SilentlyContinue
    }
    if ($NativeChecks) {
        Invoke-Checked 'eigen-native-regression' $Python @('-m', 'anvil', 'acceptance-eigen', '--output', $RunRoot, '--executable', $NativeBinary, '--require-native')
        Invoke-Checked 'forced-native' $Python @('-m', 'anvil', 'acceptance-forced-dynamics', '--output', $RunRoot, '--executable', $NativeBinary, '--require-native')
        $Native = Get-Content (Join-Path $RunRoot 'forced-native.stdout.log') -Raw | ConvertFrom-Json
        if (-not $Native.passed -or $Native.status -ne 'benchmarks_passed') { throw 'Native forced-response qualification did not pass.' }
        $Summary.native_status = $Native.status
        $Summary.native_directory = $Native.directory
        $Summary.demo_directory = Join-Path $Native.directory $Native.demo_directory
        $Summary.study_directory = Join-Path $Native.directory $Native.study_directory
        Invoke-Checked 'reopen-native' $Python @('-m', 'anvil', 'inspect-forced-response', $Summary.demo_directory)
        Invoke-Checked 'reopen-study' $Python @('-m', 'anvil', 'inspect-forced-mode-study', $Summary.study_directory)
        Invoke-Checked 'export-history' $Python @('-m', 'anvil', 'export-forced-csv', $Summary.demo_directory, '--output', (Join-Path $RunRoot 'forced-history.csv'))
        Invoke-Checked 'export-study' $Python @('-m', 'anvil', 'export-forced-mode-csv', $Summary.study_directory, '--output', (Join-Path $RunRoot 'mode-study.csv'))
        Invoke-Checked 'export-time-vtu' $Python @('-m', 'anvil', 'export-forced-vtu', $Summary.demo_directory, '--step', '20', '--output', (Join-Path $RunRoot 'forced-time-4ms.vtu'))
    }
    $Summary.status = 'checks_passed'
    if ($Launch) {
        $Archive = $Summary.demo_directory
        if (-not $Archive) {
            $Archive = Join-Path $RunRoot 'recorded-study'
            $Code = 'import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])'
            Invoke-Checked 'unpack-recorded' $Python @('-c', $Code, (Join-Path $ToolRoot 'tests\fixtures\forced_dynamics_native\compact-study.zip'), $Archive)
            Write-Host 'Opening the compact recorded study (2/4/6 modes), not a fresh native solve.'
        }
        Write-Host ('Study archive: ' + $Summary.study_directory)
        Write-Host 'Review displacement/energy histories and native stress at selected times. Open the printed mode-count study path to compare 6/12/20 modes.'
        Invoke-Checked 'launch-review' $Python @('-m', 'anvil.forced_dynamics_ui', $Archive)
    }
} catch {
    $Summary.status = 'failed'
    $Summary.error = $_.Exception.Message
    throw
} finally {
    $Summary.finished_at = (Get-Date).ToString('o')
    $Summary | ConvertTo-Json -Depth 12 | Set-Content (Join-Path $RunRoot 'validation-summary.json') -Encoding UTF8
    foreach ($Name in $GateNames) { [Environment]::SetEnvironmentVariable($Name, $SavedEnvironment[$Name], 'Process') }
    Pop-Location
    Write-Host ('Validation evidence: ' + $RunRoot)
}
