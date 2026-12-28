[CmdletBinding()]
param(
    [string]$Distribution = 'Ubuntu-24.04',
    [string]$HostPython = '',
    [string]$Executable = '',
    [string]$Output = '',
    [string]$Request = '',
    [int]$Timeout = 120
)
$ErrorActionPreference = 'Stop'
if (-not $HostPython -or -not $Executable -or -not $Output) {
    $linuxHome = & wsl.exe -d $Distribution -- printenv HOME
    if ($LASTEXITCODE -ne 0 -or -not $linuxHome) { throw 'Cannot resolve the WSL home directory.' }
    $linuxHome = $linuxHome.Trim()
    if (-not $HostPython) { $HostPython = "$linuxHome/anvil-multiphysics/runtime/bin/python" }
    if (-not $Executable) { $Executable = "$linuxHome/anvil-multiphysics/moose-runtime/bin/moose-opt" }
    if (-not $Output) { $Output = "$linuxHome/anvil-multiphysics/acceptance-053-windows" }
}
$root = Split-Path $PSScriptRoot -Parent
if (-not $Request) { $Request = Join-Path $root 'examples\moose-mesh-study.json' }
$linuxRoot = (& wsl.exe -d $Distribution -- wslpath -a ($root -replace '\\','/')).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Cannot map checkout into WSL.' }
$linuxRequest = (& wsl.exe -d $Distribution -- wslpath -a ((Resolve-Path -LiteralPath $Request).Path -replace '\\','/')).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Cannot map request into WSL.' }
& wsl.exe -d $Distribution -- env "PYTHONPATH=$linuxRoot/src" $HostPython -m anvil.cli solve-moose-mesh-study $linuxRequest --executable $Executable --output $Output --timeout $Timeout
if ($LASTEXITCODE -ne 0) { throw "MOOSE mesh study failed with exit code $LASTEXITCODE." }

