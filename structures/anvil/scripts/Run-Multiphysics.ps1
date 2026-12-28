param(
    [string]$Distribution = 'Ubuntu-24.04',
    [string]$LinuxRuntime = '',
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$AnvilArguments
)
$ErrorActionPreference = 'Stop'
$Root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$LinuxRoot = (& wsl.exe -d $Distribution --exec wslpath -a $Root).Trim()
if ($LASTEXITCODE -ne 0 -or -not $LinuxRoot.StartsWith('/')) { throw 'Could not map ANVIL checkout into WSL.' }
if (-not $LinuxRuntime) {
    $LinuxHome = (& wsl.exe -d $Distribution --exec printenv HOME).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $LinuxHome.StartsWith('/')) { throw 'Could not resolve WSL home.' }
    $LinuxRuntime = "$LinuxHome/anvil-multiphysics/runtime"
}
if (-not $AnvilArguments) { $AnvilArguments = @('--help') }
$WslArguments = @('-d', $Distribution, '--cd', $LinuxRoot, '--exec', 'env',
    "PYTHONPATH=$LinuxRoot/src", "PATH=$LinuxRuntime/bin:/usr/bin:/bin",
    "$LinuxRuntime/bin/python", '-m', 'anvil') + $AnvilArguments
& wsl.exe @WslArguments
exit $LASTEXITCODE
