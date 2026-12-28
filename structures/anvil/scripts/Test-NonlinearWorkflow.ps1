[CmdletBinding()]
param(
    [string]$OutputRoot,
    [switch]$DesktopChecks,
    [switch]$NativeChecks,
    [string]$CalculiX,
    [string]$Elmer,
    [switch]$Launch,
    [ValidateSet('Workflow', 'Results', 'Studies', 'Assemblies', 'ThermalSolids', 'ThermoelasticSolids', 'ModalStudies', 'PrestressedModal', 'StructuralProjects', 'MeshRefinement', 'Contact', 'ContactStudies')][string]$Suite = 'Workflow'
)

$ErrorActionPreference = 'Stop'
$ToolRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $OutputRoot) { $OutputRoot = Join-Path $ToolRoot 'runs' }
$Milestone = switch ($Suite) { 'ContactStudies' { '033' }; 'Contact' { '032' }; 'MeshRefinement' { '031' }; 'StructuralProjects' { '030' }; 'PrestressedModal' { '029' }; 'ModalStudies' { '028' }; 'ThermoelasticSolids' { '027' }; 'ThermalSolids' { '026' }; 'Assemblies' { '025' }; 'Studies' { '024' }; 'Results' { '023' }; default { '022' } }
$RunRoot = Join-Path $OutputRoot ('verify-' + $Milestone + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $RunRoot -ErrorAction Stop | Out-Null
$RunRoot = (Resolve-Path $RunRoot).Path
$Python = Join-Path $RunRoot 'venv\Scripts\python.exe'
$Steps = [System.Collections.Generic.List[object]]::new()
$Summary = [ordered]@{ milestone = $Milestone; source_commit = $null; started_at = (Get-Date).ToString('o'); status = 'running'; desktop_routing_requested = [bool]$DesktopChecks; native_requested = [bool]$NativeChecks; native_status = 'not_run'; native_study_status = 'not_run'; native_study_directory = $null; native_assembly_status = 'not_run'; native_assembly_directory = $null; native_thermal_status = 'not_run'; native_thermal_directory = $null; steps = $Steps; tests = @() }

function Invoke-Checked {
    param([string]$Label, [string]$Program, [string[]]$Arguments)
    Get-Command $Program -ErrorAction Stop | Out-Null
    $OutFile = Join-Path $RunRoot ($Label + '.stdout.log')
    $ErrFile = Join-Path $RunRoot ($Label + '.stderr.log')
    Write-Host ('Running ' + $Label + ' ...')
    $PreviousPreference = $ErrorActionPreference
    try {
        # Windows PowerShell maps native stderr to error records. Record it;
        # the actual process exit code, not stderr presence, decides success.
        $ErrorActionPreference = 'Continue'
        & $Program @Arguments 1> $OutFile 2> $ErrFile
        $ExitCode = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $PreviousPreference }
    $Steps.Add([pscustomobject]@{ name = $Label; exit_code = $ExitCode; stdout = $OutFile; stderr = $ErrFile })
    if ($ExitCode -ne 0) {
        Get-Content $OutFile -Tail 30 -ErrorAction SilentlyContinue | Write-Host
        Get-Content $ErrFile -Tail 30 -ErrorAction SilentlyContinue | Write-Host
        throw "$Label failed (exit $ExitCode). Logs: $RunRoot"
    }
}

# Native/display acceptance is explicit, not inherited accidentally from an
# earlier PowerShell session. Restore the caller's values even after failure.
$GateNames = @('ANVIL_QT_TEST', 'ANVIL_QT_TEST_DISPLAY', 'ANVIL_GMSH_TEST', 'ANVIL_VIEWER_TEST', 'ANVIL_CALCULIX_EXECUTABLE', 'ANVIL_MYSTRAN_EXECUTABLE', 'ANVIL_ELMER_EXECUTABLE', 'ANVIL_PRECICE_TEST', 'ANVIL_SW_IMPORT_TEST', 'ANVIL_NTOP_TEST')
$SavedEnvironment = @{}
foreach ($Name in $GateNames) {
    $SavedEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
}
$NativeBinary = $CalculiX
if (-not $NativeBinary) { $NativeBinary = $SavedEnvironment['ANVIL_CALCULIX_EXECUTABLE'] }
if ($Suite -in @('ThermalSolids', 'ThermoelasticSolids')) {
    $ElmerBinary = $Elmer
    if (-not $ElmerBinary) { $ElmerBinary = $SavedEnvironment['ANVIL_ELMER_EXECUTABLE'] }
    if ($NativeChecks -and -not $ElmerBinary) {
        $OnPath = Get-Command 'ElmerSolver.exe' -ErrorAction SilentlyContinue
        if ($OnPath) { $ElmerBinary = $OnPath.Source }
        elseif ($env:ProgramFiles) {
            $Candidates = @(Get-ChildItem (Join-Path $env:ProgramFiles 'Elmer 26.2*') -Directory -ErrorAction SilentlyContinue | ForEach-Object {
                $Candidate = Join-Path $_.FullName 'bin\ElmerSolver.exe'
                if (Test-Path -LiteralPath $Candidate -PathType Leaf) { $Candidate }
            })
            if ($Candidates.Count -eq 1) { $ElmerBinary = $Candidates[0] }
        }
    }
    if ($Suite -eq 'ThermalSolids') { $NativeBinary = $ElmerBinary }
}
$Completed = $false
Push-Location $ToolRoot
try {
    foreach ($Name in $GateNames) { [Environment]::SetEnvironmentVariable($Name, $null, 'Process') }
    if ($Suite -eq 'ThermoelasticSolids' -and $NativeChecks -and -not $ElmerBinary) {
        throw 'Thermoelastic NativeChecks requires -Elmer or ANVIL_ELMER_EXECUTABLE (ElmerSolver 26.2).'
    }
    if ($NativeChecks -and -not $NativeBinary) {
        if ($Suite -eq 'ThermalSolids') { throw 'NativeChecks requires -Elmer or ANVIL_ELMER_EXECUTABLE (ElmerSolver 26.2). No unique installation was found.' }
        throw 'NativeChecks requires -CalculiX or an existing ANVIL_CALCULIX_EXECUTABLE.'
    }
    Invoke-Checked 'source' 'git' @('rev-parse', 'HEAD')
    $Summary.source_commit = (Get-Content (Join-Path $RunRoot 'source.stdout.log') -Raw).Trim()
    Invoke-Checked 'source-status' 'git' @('status', '--short', '--', '.')
    Invoke-Checked 'venv' 'py' @('-3.12', '-m', 'venv', (Join-Path $RunRoot 'venv'))
    Invoke-Checked 'install' $Python @('-m', 'pip', 'install', '-e', '.[test,solidspy,gui,thermal,workbench3d,interchange]')
    Invoke-Checked 'versions' $Python @('-m', 'pip', 'freeze')
    $FocusedTests = @('tests/test_nonlinear_workflow.py', 'tests/test_nonlinear_workflow_ui.py', 'tests/test_nonlinear.py', 'tests/test_nonlinear_review.py', 'tests/test_nonlinear_review_ui.py')
    if ($Suite -in @('Results', 'Studies')) { $FocusedTests += @('tests/test_nonlinear_results_review.py', 'tests/test_nonlinear_results_ui.py') }
    if ($Suite -eq 'Studies') { $FocusedTests += @('tests/test_nonlinear_studies.py', 'tests/test_nonlinear_study_cli.py', 'tests/test_nonlinear_study_ui.py') }
    if ($Suite -eq 'Assemblies') { $FocusedTests = @('tests/test_assemblies.py', 'tests/test_assembly_archives.py', 'tests/test_assembly_cli.py', 'tests/test_assembly_ui.py', 'tests/test_solids.py') }
    if ($Suite -eq 'ThermalSolids') { $FocusedTests = @('tests/test_thermal_solids.py', 'tests/test_thermal_solid_archives.py', 'tests/test_thermal_solid_cli.py', 'tests/test_thermal_solid_ui.py', 'tests/test_thermal_solid_workspace.py', 'tests/test_calculix_workspace.py') }
    if ($Suite -eq 'ThermoelasticSolids') { $FocusedTests = @('tests/test_thermoelastic_solids.py', 'tests/test_thermoelastic_archives.py', 'tests/test_thermoelastic_cli.py', 'tests/test_thermoelastic_ui.py', 'tests/test_thermal_solid_workspace.py', 'tests/test_calculix_workspace.py') }
    if ($Suite -eq 'ModalStudies') { $FocusedTests = @('tests/test_modal_participation.py', 'tests/test_modal_tracking.py', 'tests/test_modal_studies.py', 'tests/test_modal_cli.py', 'tests/test_modal_ui.py', 'tests/test_modal_native.py', 'tests/test_eigen.py', 'tests/test_eigen_native.py') }
    if ($Suite -eq 'PrestressedModal') { $FocusedTests = @('tests/test_prestressed_modal.py', 'tests/test_prestressed_archives.py', 'tests/test_prestressed_cli.py', 'tests/test_prestressed_ui.py', 'tests/test_prestressed_native.py', 'tests/test_eigen.py', 'tests/test_modal_participation.py', 'tests/test_nonlinear.py') }
    if ($Suite -eq 'StructuralProjects') { $FocusedTests = @('tests/test_structural_projects.py', 'tests/test_structural_project_archives.py', 'tests/test_structural_project_cli.py', 'tests/test_structural_project_ui.py', 'tests/test_structural_project_native.py', 'tests/test_assemblies.py', 'tests/test_solids.py') }
    if ($Suite -eq 'ContactStudies') { $FocusedTests = @('tests/test_contact.py', 'tests/test_contact_archives.py', 'tests/test_contact_studies.py', 'tests/test_contact_study_lifecycle.py', 'tests/test_contact_study_ui.py') }
    if ($Suite -eq 'Contact') { $FocusedTests = @('tests/test_contact.py', 'tests/test_contact_archives.py', 'tests/test_contact_ui.py', 'tests/test_contact_native.py', 'tests/test_mesh_refinement.py') }
    if ($Suite -eq 'MeshRefinement') { $FocusedTests = @('tests/test_mesh_refinement.py', 'tests/test_mesh_refinement_native.py', 'tests/test_mesh_quality_ui.py', 'tests/test_solids.py', 'tests/test_structural_projects.py') }
    Invoke-Checked 'focused' $Python (@('-m', 'pytest') + $FocusedTests + @('-ra', ('--junitxml=' + (Join-Path $RunRoot 'focused.xml'))))
    Invoke-Checked 'full' $Python @('-m', 'pytest', '-ra', ('--junitxml=' + (Join-Path $RunRoot 'full.xml')))
    if ($DesktopChecks) {
        $env:ANVIL_QT_TEST = '1'
        $DesktopTests = @('tests/test_nonlinear_workflow_ui.py')
        if ($Suite -in @('Results', 'Studies')) { $DesktopTests += 'tests/test_nonlinear_results_ui.py' }
        if ($Suite -eq 'Studies') { $DesktopTests += 'tests/test_nonlinear_study_ui.py' }
        if ($Suite -eq 'Assemblies') { $DesktopTests = @('tests/test_assembly_ui.py') }
        if ($Suite -eq 'ThermalSolids') { $DesktopTests = @('tests/test_thermal_solid_ui.py') }
        if ($Suite -eq 'ThermoelasticSolids') { $DesktopTests = @('tests/test_thermoelastic_ui.py', 'tests/test_thermal_solid_ui.py', 'tests/test_assembly_ui.py') }
        if ($Suite -eq 'ModalStudies') { $DesktopTests = @('tests/test_modal_ui.py') }
        if ($Suite -eq 'ContactStudies') { $DesktopTests = @('tests/test_contact_ui.py', 'tests/test_contact_study_ui.py') }
        if ($Suite -eq 'Contact') { $DesktopTests = @('tests/test_contact_ui.py') }
        if ($Suite -eq 'MeshRefinement') { $DesktopTests = @('tests/test_mesh_quality_ui.py') }
        if ($Suite -eq 'StructuralProjects') { $DesktopTests = @('tests/test_structural_project_ui.py') }
        if ($Suite -eq 'PrestressedModal') { $DesktopTests = @('tests/test_prestressed_ui.py') }
        Invoke-Checked 'desktop-routing' $Python (@('-m', 'pytest') + $DesktopTests + @('-ra', ('--junitxml=' + (Join-Path $RunRoot 'desktop-routing.xml'))))
        [Environment]::SetEnvironmentVariable('ANVIL_QT_TEST', $null, 'Process')
    }
    Invoke-Checked 'compile' $Python @('-m', 'compileall', '-q', 'src', 'tests')
    if ($NativeChecks) {
        $Summary.native_status = 'running'
        if ($Suite -eq 'ContactStudies') {
            Invoke-Checked 'native-contact-studies' $Python @('-m', 'anvil', 'acceptance-contact-studies', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeContactStudyReport = Get-Content (Join-Path $RunRoot 'native-contact-studies.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeContactStudyReport.status -ne 'benchmarks_passed' -or -not $NativeContactStudyReport.passed) { throw 'Native contact study benchmarks failed.' }
            $Summary.native_status = $NativeContactStudyReport.status
            $Summary['native_contact_study_directory'] = $NativeContactStudyReport.launch_directory
            Invoke-Checked 'native-contact-regression' $Python @('-m', 'anvil', 'acceptance-contact', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $LegacyContactReport = Get-Content (Join-Path $RunRoot 'native-contact-regression.stdout.log') -Raw | ConvertFrom-Json
            if ($LegacyContactReport.status -ne 'benchmarks_passed' -or -not $LegacyContactReport.passed) { throw 'Native contact regressions failed.' }
        } elseif ($Suite -eq 'Contact') {
            Invoke-Checked 'native-contact' $Python @('-m', 'anvil', 'acceptance-contact', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeContactReport = Get-Content (Join-Path $RunRoot 'native-contact.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeContactReport.status -ne 'benchmarks_passed' -or -not $NativeContactReport.passed) { throw 'Native contact benchmarks failed.' }
            $Summary.native_status = $NativeContactReport.status
            $Summary['native_contact_directory'] = $NativeContactReport.launch_directory
        } elseif ($Suite -eq 'MeshRefinement') {
            $env:ANVIL_GMSH_TEST = '1'
            Invoke-Checked 'mesh-six-faces' $Python @('-m', 'pytest', 'tests/test_mesh_refinement_native.py', '-k', 'realized_refinement', '-ra')
            Invoke-Checked 'native-mesh-refinement' $Python @('-m', 'anvil', 'acceptance-mesh-refinement', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeRefinementReport = Get-Content (Join-Path $RunRoot 'native-mesh-refinement.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeRefinementReport.status -ne 'benchmarks_passed' -or -not $NativeRefinementReport.passed) { throw 'Native mesh refinement benchmarks failed.' }
            $Summary.native_status = $NativeRefinementReport.status
            $Summary['native_mesh_directory'] = $NativeRefinementReport.launch_mesh
        } elseif ($Suite -eq 'StructuralProjects') {
            Invoke-Checked 'native-structural-projects' $Python @('-m', 'anvil', 'acceptance-structural-projects', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeStructuralReport = Get-Content (Join-Path $RunRoot 'native-structural-projects.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeStructuralReport.status -ne 'benchmarks_passed' -or -not $NativeStructuralReport.passed) { throw 'Native structural qualification did not report benchmarks_passed.' }
            $Summary.native_status = $NativeStructuralReport.status
            $Summary['native_structural_directory'] = $NativeStructuralReport.directory
        } elseif ($Suite -eq 'PrestressedModal') {
            Invoke-Checked 'native-prestressed-modal' $Python @('-m', 'anvil', 'acceptance-prestressed-modal', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativePrestressedReport = Get-Content (Join-Path $RunRoot 'native-prestressed-modal.stdout.log') -Raw | ConvertFrom-Json
            if ($NativePrestressedReport.status -ne 'benchmarks_passed' -or -not $NativePrestressedReport.passed) { throw 'Native prestressed qualification did not report benchmarks_passed.' }
            $Summary.native_status = $NativePrestressedReport.status
            $Summary['native_prestressed_directory'] = $NativePrestressedReport.directory
        } elseif ($Suite -eq 'ModalStudies') {
            Invoke-Checked 'native-modal-studies' $Python @('-m', 'anvil', 'acceptance-modal-studies', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeModalReport = Get-Content (Join-Path $RunRoot 'native-modal-studies.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeModalReport.status -ne 'benchmarks_passed' -or -not $NativeModalReport.passed) { throw 'Native modal qualification did not report benchmarks_passed.' }
            $Summary.native_status = $NativeModalReport.status
            $Summary['native_modal_directory'] = $NativeModalReport.directory
        } elseif ($Suite -eq 'ThermoelasticSolids') {
            Invoke-Checked 'native-thermoelastic' $Python @('-m', 'anvil', 'acceptance-thermoelastic-solids', '--require-native', '--executable', $NativeBinary, '--elmer', $ElmerBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeThermoelasticReport = Get-Content (Join-Path $RunRoot 'native-thermoelastic.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeThermoelasticReport.status -ne 'benchmarks_passed' -or -not $NativeThermoelasticReport.passed) { throw 'Native thermoelastic qualification did not report benchmarks_passed.' }
            $Summary.native_status = $NativeThermoelasticReport.status
            $Summary['native_thermoelastic_status'] = $NativeThermoelasticReport.status
            $Summary['native_thermoelastic_directory'] = $NativeThermoelasticReport.directory
        } elseif ($Suite -eq 'ThermalSolids') {
            $Summary.native_thermal_status = 'running'
            Invoke-Checked 'native-thermal' $Python @('-m', 'anvil', 'acceptance-thermal-solids', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeThermalReport = Get-Content (Join-Path $RunRoot 'native-thermal.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeThermalReport.status -ne 'benchmarks_passed' -or -not $NativeThermalReport.passed) { throw 'Native thermal qualification did not report benchmarks_passed.' }
            $Summary.native_thermal_status = $NativeThermalReport.status
            $Summary.native_status = $NativeThermalReport.status
            $Summary.native_thermal_directory = $NativeThermalReport.directory
        } elseif ($Suite -eq 'Assemblies') {
            $Summary.native_assembly_status = 'running'
            Invoke-Checked 'native-assemblies' $Python @('-m', 'anvil', 'acceptance-assemblies', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeAssemblyReport = Get-Content (Join-Path $RunRoot 'native-assemblies.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeAssemblyReport.status -ne 'benchmarks_passed' -or -not $NativeAssemblyReport.passed) { throw 'Native assembly qualification did not report benchmarks_passed.' }
            $Summary.native_assembly_status = $NativeAssemblyReport.status
            $Summary.native_status = $NativeAssemblyReport.status
            $Summary.native_assembly_directory = $NativeAssemblyReport.directory
        } else {
            Invoke-Checked 'native-nonlinear' $Python @('-m', 'anvil', 'acceptance-nonlinear', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeReport = Get-Content (Join-Path $RunRoot 'native-nonlinear.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeReport.status -ne 'benchmarks_passed' -or -not $NativeReport.passed) { throw 'Native qualification did not report benchmarks_passed.' }
            $Summary.native_status = $NativeReport.status
        }
        if ($Suite -eq 'Studies') {
            $Summary.native_study_status = 'running'
            Invoke-Checked 'native-studies' $Python @('-m', 'anvil', 'acceptance-nonlinear-studies', '--require-native', '--executable', $NativeBinary, '--output', (Join-Path $RunRoot 'native'))
            $NativeStudyReport = Get-Content (Join-Path $RunRoot 'native-studies.stdout.log') -Raw | ConvertFrom-Json
            if ($NativeStudyReport.status -ne 'benchmarks_passed' -or -not $NativeStudyReport.passed) { throw 'Native study qualification did not report benchmarks_passed.' }
            $Summary.native_study_status = $NativeStudyReport.status
            $Summary.native_study_directory = $NativeStudyReport.directory
        }
    }
    $Summary.status = 'software_checks_passed'
    $Completed = $true
}
catch {
    $Summary.status = 'failed'
    if ($Summary.native_status -eq 'running') { $Summary.native_status = 'failed' }
    if ($Summary.native_study_status -eq 'running') { $Summary.native_study_status = 'failed' }
    if ($Summary.native_assembly_status -eq 'running') { $Summary.native_assembly_status = 'failed' }
    if ($Summary.native_thermal_status -eq 'running') { $Summary.native_thermal_status = 'failed' }
    $Summary.error = $_.Exception.Message
    throw
}
finally {
    foreach ($Name in $GateNames) { [Environment]::SetEnvironmentVariable($Name, $SavedEnvironment[$Name], 'Process') }
    $Summary.tests = @(Get-ChildItem $RunRoot -Filter '*.xml' | ForEach-Object {
        [xml]$JUnit = Get-Content $_.FullName -Raw
        $Cases = @($JUnit.SelectNodes('//testcase'))
        $Failed = @($Cases | Where-Object { $_.SelectSingleNode('failure') -or $_.SelectSingleNode('error') }).Count
        $Skipped = @($Cases | Where-Object { $_.SelectSingleNode('skipped') }).Count
        [pscustomobject]@{ file = $_.Name; total = $Cases.Count; passed = $Cases.Count - $Failed - $Skipped; failed = $Failed; skipped = $Skipped }
    })
    $Summary.finished_at = (Get-Date).ToString('o')
    $Summary | ConvertTo-Json -Depth 8 | Set-Content (Join-Path $RunRoot 'validation-summary.json') -Encoding UTF8
    Pop-Location
    Write-Host ('Evidence: ' + $RunRoot)
}
if ($Completed -and $Launch) {
    $PriorCalculiX = $env:ANVIL_CALCULIX_EXECUTABLE
    try {
        if ($CalculiX) { $env:ANVIL_CALCULIX_EXECUTABLE = $CalculiX }
        $LaunchDirectory = $ToolRoot
        $LaunchArguments = if ($Suite -eq 'ContactStudies') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativeContactStudyReport.launch_directory
            } else {
                $LaunchDirectory = Join-Path $RunRoot 'recorded-contact-study'
                Expand-Archive -LiteralPath (Join-Path $ToolRoot 'tests\fixtures\contact_study_native\poisson.zip') -DestinationPath $LaunchDirectory
            }
            @('-m', 'anvil.contact_study_ui', '.')
        } elseif ($Suite -eq 'Contact') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativeContactReport.launch_directory
            } else {
                $LaunchDirectory = Join-Path $RunRoot 'recorded-contact'
                Expand-Archive -LiteralPath (Join-Path $ToolRoot 'tests\fixtures\contact_native\closure_release.zip') -DestinationPath $LaunchDirectory
            }
            @('-m', 'anvil.contact_ui', '.')
        } elseif ($Suite -eq 'MeshRefinement') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativeRefinementReport.launch_mesh
            } else {
                $LaunchDirectory = Join-Path $RunRoot 'recorded-refined-mesh'
                Expand-Archive -LiteralPath (Join-Path $ToolRoot 'tests\fixtures\mesh_refinement_native\xmin.zip') -DestinationPath $LaunchDirectory
            }
            @('-m', 'anvil.mesh_quality_ui', '.')
        } elseif ($Suite -eq 'StructuralProjects') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativeStructuralReport.directory
                @('-m', 'anvil.structural_project_ui', $NativeStructuralReport.launch_directory)
            } else {
                $RecordedProject = Join-Path $RunRoot 'recorded-structural-project'
                Expand-Archive -LiteralPath (Join-Path $ToolRoot 'tests\fixtures\structural_project_native\composite.zip') -DestinationPath $RecordedProject
                @('-m', 'anvil.structural_project_ui', $RecordedProject)
            }
        } elseif ($Suite -eq 'PrestressedModal') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativePrestressedReport.directory
                @('-m', 'anvil.prestressed_ui', $NativePrestressedReport.launch_directory)
            } else {
                $RecordedPreload = Join-Path $RunRoot 'recorded-prestressed'
                Expand-Archive -LiteralPath (Join-Path $ToolRoot 'tests\fixtures\prestressed_native\elastic.zip') -DestinationPath $RecordedPreload
                @('-m', 'anvil.prestressed_ui', $RecordedPreload)
            }
        } elseif ($Suite -eq 'ModalStudies') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativeModalReport.directory
                @('-m', 'anvil.modal_ui', '--study', $NativeModalReport.studies[0].directory)
            } else { @('-m', 'anvil.modal_ui', 'tests/fixtures/eigen_native/modal') }
        } elseif ($Suite -eq 'ThermoelasticSolids') {
            if ($Summary.native_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $NativeThermoelasticReport.directory
                @('-m', 'anvil.thermoelastic_review_ui', $NativeThermoelasticReport.benchmarks[6].directory)
            } else { @('-m', 'anvil.thermoelastic_review_ui', 'tests/fixtures/thermoelastic_native/composite') }
        } elseif ($Suite -eq 'ThermalSolids') {
            if ($Summary.native_thermal_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $Summary.native_thermal_directory
                @('-m', 'anvil.thermal_solid_review_ui', $NativeThermalReport.benchmarks[0].directory)
            } else { @('-m', 'anvil.thermal_solid_review_ui', 'tests/fixtures/thermal_solid_native/composite') }
        } elseif ($Suite -eq 'Assemblies') {
            if ($Summary.native_assembly_status -eq 'benchmarks_passed') {
                $LaunchDirectory = $Summary.native_assembly_directory
                @('-m', 'anvil.assembly_review_ui', $NativeAssemblyReport.benchmarks[0].directory)
            } else { @('-m', 'anvil.assembly_review_ui', 'tests/fixtures/assembly_native/two_material') }
        } elseif ($Suite -eq 'Studies' -and $Summary.native_study_status -eq 'benchmarks_passed') {
            # A generated relative child path has no spaces; working-directory
            # handling also supports OutputRoot paths containing spaces.
            $LaunchDirectory = $Summary.native_study_directory
            @('-m', 'anvil.nonlinear_study_ui', $NativeStudyReport.studies[0].directory)
        } elseif ($Suite -eq 'Results') {
            @('-m', 'anvil.nonlinear_review_ui', 'tests/fixtures/nonlinear_native/plastic')
        } else { @('-m', 'anvil.solid_qt_ui') }
        Start-Process -FilePath $Python -ArgumentList $LaunchArguments -WorkingDirectory $LaunchDirectory
    }
    finally { $env:ANVIL_CALCULIX_EXECUTABLE = $PriorCalculiX }
}
