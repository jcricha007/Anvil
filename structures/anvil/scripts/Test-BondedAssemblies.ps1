[CmdletBinding()]
param(
    [string]$OutputRoot,
    [switch]$DesktopChecks,
    [switch]$NativeChecks,
    [string]$CalculiX,
    [switch]$Launch
)

# Share fresh environment, checked process execution and evidence collection.
& (Join-Path $PSScriptRoot 'Test-NonlinearWorkflow.ps1') @PSBoundParameters -Suite Assemblies
