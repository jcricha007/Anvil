param(
    [string]$Python = (Join-Path $env:USERPROFILE 'anvil-runtimes\kratos-10.4.4\Scripts\python.exe'),
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$AnvilArguments
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Qualified Kratos Python not found: $Python. Install the documented isolated runtime or pass -Python."
}
$Source = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\src'))
$OldPythonPath = $env:PYTHONPATH
$OldKratosPython = $env:ANVIL_KRATOS_PYTHON
try {
    $env:PYTHONPATH = $Source
    $env:ANVIL_KRATOS_PYTHON = $Python
    if (-not $AnvilArguments) { $AnvilArguments = @('--help') }
    & $Python -m anvil @AnvilArguments
    $Code = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $OldPythonPath
    $env:ANVIL_KRATOS_PYTHON = $OldKratosPython
}
exit $Code
