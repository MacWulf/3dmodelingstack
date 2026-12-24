[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Install,
 [Parameter(Mandatory)][string]$RunDirectory,
 [Parameter(Mandatory)][string]$Blender,
 [ValidateSet('preflight','split','parts','assemble')][string]$Stage='preflight',
 [string]$Label='character',
 [string]$Image,
 [string]$SplitSpec,
 [string]$FitSpec,
 [ValidateSet("preview","standard","high","production")][string]$Quality,
 [ValidateRange(0,9999)][int]$Variation=0,
 [ValidateRange(100,500000)][int]$TriangleBudget,
 [ValidateRange(100,500000)][int]$MaxTriangleBudget,
 [string[]]$Parts = @('head','body'),
 [ValidateSet('author','body-1536','body-1024','body-1536-6m','body-1024-6m')][string]$Profile='body-1024',
 [ValidateSet('cumesh','cgal','wtivo')][string]$RemeshBackend='cumesh',
 [ValidateRange(1,64)][int]$WTiVoCPULimit=8
)
$ErrorActionPreference='Stop'
if ($Label -notmatch '^[A-Za-z0-9_-]+$'){throw 'Invalid character label'}
$Install=[IO.Path]::GetFullPath($Install)
$env:CHARACTER_RUN_DIR=[IO.Path]::GetFullPath($RunDirectory)
$env:CHARACTER_COMFY_DIR="$Install\ComfyUI"
$env:CHARACTER_SPLIT_DIR="$Install\PixelArtistry-Split-Character"
$env:CHARACTER_BLENDER=(Resolve-Path -LiteralPath $Blender).Path
$env:CHARACTER_LABEL=$Label
if ($Stage -eq 'split' -and (!$Image -or !$SplitSpec)){throw 'Split requires -Image and -SplitSpec.'}
if ($Stage -eq 'assemble' -and !$FitSpec){throw 'Assemble requires -FitSpec.'}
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
$profileFlags=@('--backend',$RemeshBackend,'--wtivo-cpu-limit',$WTiVoCPULimit)
if ($TriangleBudget) {$profileFlags+=@('--triangle-budget',$TriangleBudget)}
if ($MaxTriangleBudget) {$profileFlags+=@('--max-triangle-budget',$MaxTriangleBudget)}
if ($Quality) {$profileFlags+=@("--quality",$Quality,"--variation",$Variation)}
if ($Profile -in @('body-1024','body-1024-6m')) {$profileFlags+=@('--body-1024')}
switch($Stage) {
 'preflight' { & $py "$PSScriptRoot\..\adapters\pixelartistry\parts.py" --prepare --character $Label @profileFlags @Parts }
 'split' { & $py "$PSScriptRoot\..\adapters\pixelartistry\split.py" --image $Image --spec $SplitSpec --label $Label }
 'parts' { & $py "$PSScriptRoot\..\adapters\pixelartistry\parts.py" --character $Label @profileFlags @Parts }
 'assemble' { & $Blender --background --threads 4 --python-exit-code 2 --python "$PSScriptRoot\..\engines\blender\fit.py" -- $FitSpec }
}
if($LASTEXITCODE){throw "Stage $Stage failed: $LASTEXITCODE"}
