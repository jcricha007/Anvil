[CmdletBinding()]
param(
    [string]$OutputRoot,
    [switch]$DesktopChecks,
    [switch]$NativeChecks,
    [string]$CalculiX,
    [switch]$Launch
)

# Share the 022 installer, logging and gate restoration; add the 023 checks.
& (Join-Path $PSScriptRoot 'Test-NonlinearWorkflow.ps1') @PSBoundParameters -Suite Results
