[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Install,
 [Parameter(Mandatory)][string]$RunDirectory,
 [Parameter(Mandatory)][string]$Blender,
 [ValidateSet('preflight','split','parts','assemble')][string]$Stage='preflight',
 [string]$Label='penguin',
 [string]$Image = "$PSScriptRoot\examples\penguin-reference.png",
 [string]$SplitSpec = "$PSScriptRoot\examples\penguin-split.json",
 [string]$FitSpec = "$PSScriptRoot\examples\placement-v2.json",
 [string[]]$Parts = @('head','body'),
 [ValidateSet('author','cyclops-12gb','penguin-12gb')][string]$Profile='penguin-12gb'
)
$ErrorActionPreference='Stop'
if ($Label -notmatch '^[A-Za-z0-9_-]+$'){throw 'Invalid character label'}
$Install=[IO.Path]::GetFullPath($Install)
$env:CHARACTER_RUN_DIR=[IO.Path]::GetFullPath($RunDirectory)
$env:CHARACTER_COMFY_DIR="$Install\ComfyUI"
$env:CHARACTER_SPLIT_DIR="$Install\PixelArtistry-Split-Character"
$env:CHARACTER_BLENDER=(Resolve-Path -LiteralPath $Blender).Path
$env:CHARACTER_LABEL=$Label
$env:CHARACTER_ASSEMBLY_DIR="$env:CHARACTER_RUN_DIR\assembly"
$env:PYTHONIOENCODING='utf8'
$py="$Install\venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $py)){throw "Bootstrap first: missing $py"}
if ($Stage -in @('split','parts')) {
 if (!(Get-Command cl.exe -ErrorAction SilentlyContinue)) {
  $vswhere="${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
  $vs=& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
  if (!$vs) { throw 'MSVC Build Tools 2022 and Desktop development with C++ are required.' }
  & "$vs\Common7\Tools\Launch-VsDevShell.ps1" -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
 }
 $env:CC=(Get-Command cl.exe).Source
 $env:LIB="$Install\venv\Lib\site-packages\triton\backends\nvidia\lib\x64;$env:LIB"
}
$profileFlags=@()
if ($Profile -ne 'author') {$profileFlags+=@('--reduced')}
if ($Profile -eq 'penguin-12gb') {$profileFlags+=@('--body-1024')}
switch($Stage) {
 'preflight' { & $py "$PSScriptRoot\runtime\parts.py" --prepare --character $Label @profileFlags @Parts }
 'split' { & $py "$PSScriptRoot\runtime\split.py" --image $Image --spec $SplitSpec --label $Label }
 'parts' { & $py "$PSScriptRoot\runtime\parts.py" --character $Label @profileFlags @Parts }
 'assemble' { & $Blender --background --threads 4 --python-exit-code 2 --python "$PSScriptRoot\runtime\fit.py" -- $FitSpec }
}
if($LASTEXITCODE){throw "Stage $Stage failed: $LASTEXITCODE"}
