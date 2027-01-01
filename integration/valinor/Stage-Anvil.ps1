[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ValinorRoot,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$Output,
    [string]$Dotnet = "dotnet"
)
# Local development package. Keep the output private and outside the checkout.
$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath "$PSScriptRoot\..\..").Path
$valinor = (Resolve-Path -LiteralPath $ValinorRoot).Path
$exe = (Resolve-Path -LiteralPath $Python).Path
if ($exe.StartsWith('\\') -or [IO.Path]::GetFileName($exe) -ne "python.exe") {
    throw "Select a trusted local python.exe with the workbench3d dependencies."
}
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if ((Test-Path -LiteralPath $target) -or $target.StartsWith('\\') -or
    $target.StartsWith("$root\", [StringComparison]::OrdinalIgnoreCase) -or
    $target.StartsWith("$valinor\", [StringComparison]::OrdinalIgnoreCase)) {
    throw "Use a new local staging folder outside both repositories."
}
$files = & git -C $root -c core.quotepath=false ls-files -- run_anvil.py LICENSE structures/anvil/src structures/anvil/THIRD_PARTY_NOTICES.md 'structures/anvil/docs/*LICENSE.txt'
if ($LASTEXITCODE -or !$files) { throw "Cannot enumerate tracked ANVIL files." }
[void](New-Item -ItemType Directory -Path $target)
& $Dotnet publish "$PSScriptRoot\AnvilBridge.csproj" -c Release --no-restore --no-self-contained -m:1 -o $target `
    "-p:ValinorRoot=$valinor" "-p:UseSharedCompilation=false" "-p:DebugType=None" "-p:DebugSymbols=false" `
    "-p:AllowedReferenceRelatedFileExtensions=.xml"
if ($LASTEXITCODE) { throw "Build the ANVIL bridge first." }
foreach ($file in $files) {
    $path = Join-Path $root $file
    if ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Unexpected link in the tracked inputs."
    }
    $copy = Join-Path $target $file
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy))
    [IO.File]::Copy($path, $copy, $false)
}
$identity = Join-Path $target "structures/anvil/src/anvil/release.py"
& $exe -I -B $identity $target --seal
if ($LASTEXITCODE) { throw "Cannot fingerprint staged ANVIL sources." }
$pin = @{ Path = $exe; Sha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() }
[IO.File]::WriteAllText((Join-Path $target 'python.json'), ($pin | ConvertTo-Json -Compress))
& (Join-Path $target 'AnvilBridge.exe') --probe
if ($LASTEXITCODE) { throw "ANVIL failed its staged desktop and numerical checks." }
& $exe -I -B $identity $target
if ($LASTEXITCODE) { throw "ANVIL changed during the staged probe." }
