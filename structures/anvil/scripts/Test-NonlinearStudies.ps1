[CmdletBinding()]
param(
    [string]$OutputRoot,
    [switch]$DesktopChecks,
    [switch]$NativeChecks,
    [string]$CalculiX,
    [switch]$Launch
)

# Keep installation, evidence and environment restoration shared with 022/023.
& (Join-Path $PSScriptRoot 'Test-NonlinearWorkflow.ps1') @PSBoundParameters -Suite Studies
