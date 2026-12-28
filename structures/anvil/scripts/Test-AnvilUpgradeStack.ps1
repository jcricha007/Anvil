[CmdletBinding()]
param([string]$CalculiX, [string]$OutputRoot, [switch]$Launch)
$ErrorActionPreference = 'Stop'
$ToolRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $OutputRoot) { $OutputRoot = Join-Path $ToolRoot 'runs' }
$RunRoot = Join-Path $OutputRoot ('verify-stack-036-038-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $RunRoot | Out-Null
$RunRoot = (Resolve-Path $RunRoot).Path
$Steps = [System.Collections.Generic.List[object]]::new()
$Summary = [ordered]@{ status='running'; source_commit=$null; steps=$Steps; joint_pulse_criteria_met=$null; native_harmonic_executed=$false }
$Names = @('PYTHONPATH','ANVIL_QT_TEST','ANVIL_QT_TEST_DISPLAY','QT_QPA_PLATFORM','PYVISTA_OFF_SCREEN')
$Saved = @{}
foreach ($Name in $Names) { $Saved[$Name] = [Environment]::GetEnvironmentVariable($Name,'Process') }
function Invoke-StackStep {
    param([string]$Label,[string]$Program,[string[]]$Arguments)
    Get-Command $Program -ErrorAction Stop | Out-Null
    $Out = Join-Path $RunRoot ($Label + '.stdout.log')
    $Err = Join-Path $RunRoot ($Label + '.stderr.log')
    Write-Host ('Running ' + $Label + ' ...')
    $Prior = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $global:LASTEXITCODE = -1
        & $Program @Arguments 1> $Out 2> $Err
        $Code = $global:LASTEXITCODE
    } finally { $ErrorActionPreference = $Prior }
    $Steps.Add([pscustomobject]@{name=$Label;exit_code=$Code;stdout=$Out;stderr=$Err})
    if ($Code -ne 0) {
        Get-Content $Out -Tail 40 -ErrorAction SilentlyContinue | Write-Host
        Get-Content $Err -Tail 40 -ErrorAction SilentlyContinue | Write-Host
        throw "$Label failed (exit $Code). Evidence: $RunRoot"
    }
}
Push-Location $ToolRoot
try {
    $Head = (& git rev-parse HEAD).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot identify the source commit.' }
    $Dirty = & git status --porcelain -- .
    if ($LASTEXITCODE -ne 0 -or $Dirty) { throw 'Use a clean ANVIL worktree so qualification covers one fixed commit.' }
    $Summary.source_commit = $Head
    foreach ($Name in $Names) { [Environment]::SetEnvironmentVariable($Name,$null,'Process') }
    $env:PYTHONPATH = Join-Path $ToolRoot 'src'
    if (-not $CalculiX) { $CalculiX = [Environment]::GetEnvironmentVariable('ANVIL_CALCULIX_EXECUTABLE','Process') }
    if (-not $CalculiX) { $CalculiX = Join-Path $env:LOCALAPPDATA 'Programs\CalculiX-2.23\calculix_2.23_4win\ccx_static.exe' }
    if (-not (Test-Path -LiteralPath $CalculiX -PathType Leaf)) { throw 'Supply -CalculiX with the installed CalculiX 2.23 executable path.' }
    $CalculiX = (Resolve-Path -LiteralPath $CalculiX).Path
    Invoke-StackStep 'exit-code-regression' 'powershell.exe' @('-NoProfile','-File',(Join-Path $PSScriptRoot 'Test-StackExitCodes.ps1'))
    $TimeRoot = Join-Path $RunRoot 'time'
    Invoke-StackStep 'full-time-qualification' 'powershell.exe' @('-NoProfile','-File',(Join-Path $PSScriptRoot 'Test-ForcedTimeResolution.ps1'),'-OutputRoot',$TimeRoot,'-DesktopChecks','-NativeChecks','-CalculiX',$CalculiX)
    $TimeRuns = @(Get-ChildItem -LiteralPath $TimeRoot -Directory -Filter 'verify-036-*')
    if ($TimeRuns.Count -ne 1) { throw 'Expected one isolated time-qualification result.' }
    $TimeRun = $TimeRuns[0].FullName
    $Time = Get-Content (Join-Path $TimeRun 'validation-summary.json') -Raw | ConvertFrom-Json
    if ($Time.status -ne 'checks_passed' -or $Time.source_commit -ne $Head) { throw 'Time qualification did not pass on the expected source.' }
    $Summary.time_qualification = $TimeRun
    $Python = Join-Path $TimeRun 'venv\Scripts\python.exe'
    $env:ANVIL_QT_TEST = '1'
    Invoke-StackStep 'desktop-regression' $Python @('-m','pytest','tests/test_forced_dynamics_ui.py','-ra',('--junitxml=' + (Join-Path $RunRoot 'desktop-regression.xml')))
    [xml]$Desktop = Get-Content (Join-Path $RunRoot 'desktop-regression.xml') -Raw
    if (@($Desktop.SelectNodes('//testcase')).Count -ne 1 -or @($Desktop.SelectNodes('//testcase/skipped')).Count -gt 0) { throw 'Existing forced-response desktop regression did not execute.' }
    Remove-Item Env:ANVIL_QT_TEST -ErrorAction SilentlyContinue
    Invoke-StackStep 'time-evidence-report' $Python @('-m','anvil','export-forced-time-report',$Time.study_directory,'--output',(Join-Path $RunRoot 'time-evidence.md'))
    $Eigen = Get-Content (Join-Path $TimeRun 'eigen-native-regression.stdout.log') -Raw | ConvertFrom-Json
    if (-not $Eigen.passed -or -not $Eigen.levels[0].modal_directory) { throw 'No qualified native modal child is available.' }
    $Modal = Join-Path $Eigen.directory $Eigen.levels[0].modal_directory
    Invoke-StackStep 'harmonic-basis' $Python @((Join-Path $PSScriptRoot 'Test-HarmonicBasis.py'),$Modal,'--output',(Join-Path $RunRoot 'harmonic-basis.json'))
    $Harmonic = Get-Content (Join-Path $RunRoot 'harmonic-basis.json') -Raw | ConvertFrom-Json
    if (-not $Harmonic.passed -or -not ($Harmonic.native_harmonic_executed -is [bool]) -or $Harmonic.native_harmonic_executed) { throw 'Harmonic basis qualification failed or misstates its provenance.' }
    $Summary.harmonic_status = $Harmonic.status
    Invoke-StackStep 'joint-native' $Python @('-m','anvil','acceptance-forced-joint','--output',$RunRoot,'--executable',$CalculiX,'--require-native')
    $Joint = Get-Content (Join-Path $RunRoot 'joint-native.stdout.log') -Raw | ConvertFrom-Json
    if (-not $Joint.passed -or $Joint.status -ne 'execution_checks_passed' -or -not ($Joint.pulse_criteria_met -is [bool]) -or -not $Joint.qualification_scope) { throw 'Joint execution/replay qualification failed.' }
    $Summary.joint_qualification = $Joint.directory
    $Summary.joint_pulse_criteria_met = [bool]$Joint.pulse_criteria_met
    $Summary.joint_pulse_criteria_status = $Joint.pulse_criteria_status
    $Summary.joint_qualification_scope = $Joint.qualification_scope
    $JointStudy = Join-Path $Joint.directory $Joint.study_directory
    Invoke-StackStep 'joint-reopen' $Python @('-m','anvil','inspect-forced-joint-study',$JointStudy)
    Invoke-StackStep 'joint-export' $Python @('-m','anvil','export-forced-joint-csv',$JointStudy,'--output',(Join-Path $RunRoot 'joint-study.csv'))
    if (-not $Joint.pulse_criteria_met) { Write-Warning 'Native execution/replay passed, but pulse joint-sensitivity criteria did NOT pass. This is not a convergence pass.' }
    $EndHead = & git rev-parse HEAD
    if ($LASTEXITCODE -ne 0 -or $EndHead.Trim() -ne $Head) { throw 'Source commit changed or cannot be read after qualification.' }
    $EndDirty = & git status --porcelain -- .
    if ($LASTEXITCODE -ne 0 -or $EndDirty) { throw 'Source changed or its status cannot be read after qualification.' }
    $Summary.status = 'execution_and_regression_checks_passed'
    if ($Launch) { Invoke-StackStep 'launch-time-review' $Python @('-m','anvil.forced_dynamics_ui',$Time.study_directory) }
} catch {
    $Summary.status = 'failed'
    $Summary.error = $_.Exception.Message
    throw
} finally {
    $Summary.finished_at = (Get-Date).ToString('o')
    $Summary | ConvertTo-Json -Depth 16 | Set-Content (Join-Path $RunRoot 'stack-validation-summary.json') -Encoding UTF8
    foreach ($Name in $Names) { [Environment]::SetEnvironmentVariable($Name,$Saved[$Name],'Process') }
    Pop-Location
    Write-Host ('Stack validation evidence: ' + $RunRoot)
}
