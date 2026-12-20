[CmdletBinding()]
param(
 [ValidateSet('install','update','rollback','uninstall')][string]$Action='install',
 [string]$InstallDir=(Join-Path $HOME '.stack3d'),
 [switch]$Codex, [switch]$Native
)
$ErrorActionPreference='Stop'
$flags=@()
if ($Codex) { $flags+='--codex' }
if ($Native) { $flags+='--native' }
$installer=Join-Path $PSScriptRoot 'install.py'
if (Get-Command uv -ErrorAction SilentlyContinue) {
 & uv run --no-project --python 3.12 -- "$installer" $Action --home "$InstallDir" @flags
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
 & py -3 "$installer" $Action --home "$InstallDir" @flags
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
 & python "$installer" $Action --home "$InstallDir" @flags
} else { throw 'Install Python 3.12 or uv, then repeat setup.' }
if ($LASTEXITCODE) {throw "Stack3D setup failed ($LASTEXITCODE)"}
