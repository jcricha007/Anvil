# Install the pinned upstream Windows runtime; no administrator rights required.
[CmdletBinding()]
param([string]$RuntimeRoot = (Join-Path $env:LOCALAPPDATA 'Oxcart\runtimes\calculix\2.23'))
$ErrorActionPreference = 'Stop'
$archiveSha = '87fc4e1721df37370ec67d0a244bb14f9bf804b0a95df49e2ae7369d30ec72e8'
$executableSha = 'e18360eb32a5cd48f91a212c57069212cd8e27d2f798a599a78106bd0b3ecc1f'
$runtimeExecutable = Join-Path $RuntimeRoot 'ccx_static.exe'
if (-not (Test-Path $runtimeExecutable -PathType Leaf)) {
    if (Test-Path $RuntimeRoot) { throw "Runtime folder already exists without the expected executable: $RuntimeRoot" }
    $stagingRoot = Join-Path $env:TEMP ('anvil-calculix-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stagingRoot | Out-Null
    try {
        $archivePath = Join-Path $stagingRoot 'calculix_2.23_4win.zip'
        Write-Host 'Downloading CalculiX 2.23 from the upstream distribution...'
        Invoke-WebRequest -Uri 'https://www.dhondt.de/calculix_2.23_4win.zip' -OutFile $archivePath
        if ((Get-FileHash $archivePath -Algorithm SHA256).Hash.ToLowerInvariant() -ne $archiveSha) { throw 'CalculiX download checksum mismatch.' }
        Expand-Archive -Path $archivePath -DestinationPath (Join-Path $stagingRoot 'unpacked')
        $sourceRoot = Join-Path $stagingRoot 'unpacked\calculix_2.23_4win'
        if ((Get-FileHash (Join-Path $sourceRoot 'ccx_static.exe') -Algorithm SHA256).Hash.ToLowerInvariant() -ne $executableSha) { throw 'CalculiX executable checksum mismatch.' }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $RuntimeRoot) | Out-Null
        Move-Item -Path $sourceRoot -Destination $RuntimeRoot
    } finally {
        Remove-Item -LiteralPath $stagingRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
if ((Get-FileHash $runtimeExecutable -Algorithm SHA256).Hash.ToLowerInvariant() -ne $executableSha) { throw 'Installed CalculiX executable differs from the pinned upstream Windows build.' }
$env:ANVIL_CALCULIX_EXECUTABLE = $runtimeExecutable
$env:Path = "$RuntimeRoot;$env:Path"
$probe = & $runtimeExecutable -v 2>&1
$probeCode = $LASTEXITCODE
$probe | Write-Host
# The official Linux build returns 201 for -v; accept it only for this exact version probe.
if (($probeCode -notin @(0, 201)) -or (($probe -join "`n") -notmatch '\bVersion\s+2\.23\b')) { throw 'CalculiX 2.23 version probe failed.' }
Write-Host "CalculiX ready in this terminal: $env:ANVIL_CALCULIX_EXECUTABLE"
$global:LASTEXITCODE = 0
