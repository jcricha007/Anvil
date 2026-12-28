# Exercise the actual consolidated helper with real native process exit codes.
$ErrorActionPreference = 'Stop'
$Tokens = $null; $Errors = $null
$Ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot 'Test-AnvilUpgradeStack.ps1'),[ref]$Tokens,[ref]$Errors)
if ($Errors) { throw 'Stack script does not parse.' }
$Helper = $Ast.Find({param($Node) $Node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $Node.Name -eq 'Invoke-StackStep'},$true)
if (-not $Helper) { throw 'Stack helper missing.' }
. ([scriptblock]::Create($Helper.Extent.Text))
$RunRoot = Join-Path (Join-Path $PSScriptRoot '..\runs') ('stack-exit-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $RunRoot | Out-Null
$Steps = [System.Collections.Generic.List[object]]::new()
Invoke-StackStep 'success' 'powershell.exe' @('-NoProfile','-Command','exit 0')
$Failed = $false
try { Invoke-StackStep 'failure' 'powershell.exe' @('-NoProfile','-Command','exit 7') } catch { $Failed = $true }
if (-not $Failed -or $Steps.Count -ne 2 -or $Steps[0].exit_code -ne 0 -or $Steps[1].exit_code -ne 7) { throw 'Native exit status was not preserved.' }
$Missing = $false
try { Invoke-StackStep 'missing' ('anvil-missing-' + [guid]::NewGuid().ToString('N') + '.exe') @() } catch { $Missing = $true }
if (-not $Missing -or $Steps.Count -ne 2) { throw 'Missing executable was not rejected before recording success.' }
Write-Host 'Stack exit-code tests passed: success, nonzero, missing executable.'
exit 0
