[CmdletBinding()]
param(
    [string]$OutputRoot,
    [switch]$DesktopChecks,
    [switch]$NativeChecks,
    [string]$CalculiX,
    [switch]$Launch
)

& (Join-Path $PSScriptRoot 'Test-NonlinearWorkflow.ps1') @PSBoundParameters -Suite StructuralProjects
