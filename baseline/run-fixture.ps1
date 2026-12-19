[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Install,
 [Parameter(Mandatory)][string]$RunDirectory,
 [Parameter(Mandatory)][string]$Blender,
 [Parameter(Mandatory)][string]$WslUniRigRoot,
 [string]$Distro='Ubuntu-24.04'
)
$ErrorActionPreference='Stop'
$root=[IO.Path]::GetFullPath($RunDirectory)
if (Test-Path -LiteralPath $root) { throw 'Fixture requires a fresh run directory. To resume, use the individual stages.' }
$runner="$PSScriptRoot\run-windows.ps1"
$argsCommon=@{Install=$Install;RunDirectory=$root;Blender=$Blender}
foreach($stage in @('preflight','split','parts','assemble')) {& $runner @argsCommon -Stage $stage}
function WslPath([string]$WinPath){
 $p=(& wsl.exe -d $Distro -- wslpath -a ($WinPath.Replace('\','/'))).Trim()
 if($LASTEXITCODE -ne 0 -or !($p.StartsWith('/'))){throw "WSL path mapping failed: $WinPath"}
 $p
}
$script=WslPath "$PSScriptRoot\runtime\unirig.sh"
$asset=WslPath "$root\assembly\penguin-fitted-v2.glb"
$rig=WslPath "$root\rig"
& wsl.exe -d $Distro -- bash $script $WslUniRigRoot $asset $rig
if($LASTEXITCODE){throw 'UniRig failed'}
$out="$root\Penguin-animated.glb"
& $Blender --background --threads 4 --python-exit-code 2 --python "$PSScriptRoot\runtime\retarget.py" -- "$root\rig\03-unirig-native.glb" "$PSScriptRoot\examples\quaternius-walk-in-place.json" "$PSScriptRoot\examples\penguin-walk-map.json" $out
if($LASTEXITCODE){throw 'Retarget failed'}
& "$Install\venv\Scripts\python.exe" "$PSScriptRoot\runtime\verify-glb.py" $out --animated
if($LASTEXITCODE){throw 'GLB did not pass fixture verification'}
Write-Host "Fixture complete: $out. Inspect the movement visually before accepting the asset."
