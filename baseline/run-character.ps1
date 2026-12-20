[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Install,
 [Parameter(Mandatory)][string]$RunDirectory,
 [Parameter(Mandatory)][string]$Blender,
 [Parameter(Mandatory)][string]$Label,
 [ValidateSet('generate','assemble','rig','skin-alternative','cpu-draft','normal-detail','contacts','animate','coherent-split','joint-check','secondary-physics','verify')][string]$Stage='generate',
 [ValidateSet('coherent','separate')][string]$Assembly='coherent',
 [ValidateSet('author','body-1536-6m','body-1024-6m')][string]$Profile='body-1024-6m',
 [ValidateSet("preview","standard","high","production")][string]$Quality,
 [ValidateRange(0,9999)][int]$Variation=0,
 [string]$OnlyPart,
 [string]$Image, [string]$SplitSpec, [string]$FitSpec,
 [string]$Candidate, [string]$PreserveFrom, [string]$Godot='godot',
 [string]$ReviewEvidence, [switch]$NewClip, [switch]$ApprovedSplit,
 [string]$Source, [string]$Motion, [string]$BoneMap, [string]$PlaneSpec,
 [string]$WslDistro="Ubuntu-24.04", [string]$UniRigHome, [string]$UniRigLibraryDir, [string]$EditedSkeleton, [switch]$ReviewSkeleton, [string]$OutputDirectory,
 [string]$SkinTokensHome, [string]$DraftPython, [string]$DraftRepo, [string]$DraftWeights, [string]$DenseSource, [double]$RayDistance, [string]$ContactSpec,
 [string]$JointSpec, [string]$CorrectionOutput,
 [string]$PhysicsProject, [string]$PhysicsScene, [ValidateSet(60,120)][int]$PhysicsHz=60
)
$ErrorActionPreference='Stop'
$runner=Join-Path $PSScriptRoot 'run-windows.ps1'
if ($Label -notmatch '^[A-Za-z0-9_-]+$') { throw 'Invalid character label' }
$common=@{Install=$Install;RunDirectory=$RunDirectory;Blender=$Blender;Label=$Label;Profile=$Profile}
if ($Quality) { $common.Quality=$Quality; $common.Variation=$Variation }
 function To-Wsl([string]$WinPath){
  $absolute=[IO.Path]::GetFullPath($WinPath).Replace('\','/')
  $mapped=(& wsl.exe -d $WslDistro -- wslpath -a $absolute | Out-String).Trim().Replace([string][char]0,'')
  if($LASTEXITCODE -ne 0 -or !$mapped.StartsWith('/')){throw "Cannot translate $WinPath to WSL"}
  return $mapped
 }
if($Stage -eq 'generate'){
 if (!$Image -or !$SplitSpec) { throw 'Generate requires -Image and -SplitSpec.' }
 New-Item -ItemType Directory -Force -Path $RunDirectory | Out-Null
 $provenance=Join-Path $RunDirectory "$Label-generation-request.json"
 $request=[ordered]@{
  image_sha256=(Get-FileHash -LiteralPath $Image -Algorithm SHA256).Hash
  split_spec_sha256=(Get-FileHash -LiteralPath $SplitSpec -Algorithm SHA256).Hash
  assembly=$Assembly
  quality=$Quality
  variation=$Variation
  part=$OnlyPart
  profile=$Profile
 }
 $requestJson=$request | ConvertTo-Json -Compress
 if(Test-Path -LiteralPath $provenance) {
  $old=[IO.File]::ReadAllText($provenance).Trim()
  if($old -cne $requestJson){throw 'Inputs or generation settings changed. Start a fresh run.'}
 } else {
  [IO.File]::WriteAllText($provenance,$requestJson)
 }
 $imgDir=Join-Path $RunDirectory "$Label-qwen\output\split_parts"
 $needed=@('body')
 if ($Assembly -eq 'separate') { $needed+=@('head') }
 if ($OnlyPart) {
  if ($OnlyPart -cnotmatch '^[a-z]{2,20}$') {throw 'Invalid part'}
  $needed=@($OnlyPart)
 }
 $outputs=@($needed | ForEach-Object { @(Get-ChildItem -LiteralPath $imgDir -Filter ('{0}_*.png' -f $_) -ErrorAction SilentlyContinue).Count })
 if (($outputs -contains 1) -and @($outputs | Where-Object { $_ -ne 1 }).Count) { throw 'Partial or ambiguous split; inspect it in a fresh run.' }
 if (!($outputs -contains 1)) {
  & $runner @common -Stage split -Image $Image -SplitSpec $SplitSpec
 }
 foreach($p in $needed) { if (@(Get-ChildItem -LiteralPath $imgDir -Filter ('{0}_*.png' -f $p)).Count -ne 1) {throw "Invalid split for $p"} }
 if (!$ApprovedSplit) {
  Write-Output "REVIEW: inspect the split reference in $imgDir and rerun with -ApprovedSplit."
  return
 }
 $meshDir=Join-Path $RunDirectory "$Label-08\output\3d"
 $pending=@()
 foreach($p in $needed) {
  $count=@(Get-ChildItem -LiteralPath $meshDir -Filter ('{0}_{1}_final_*.glb' -f $Label,$p) -ErrorAction SilentlyContinue).Count
  if ($count -gt 1) {throw "Ambiguous GLB output for $p"}
  if (!$count) {$pending+=@($p)}
 }
 if($pending.Count){ & $runner @common -Stage parts -Parts $pending }
 Write-Output "REVIEW: inspect reconstructed GLB parts in $meshDir before fitting or rigging."
} elseif($Stage -eq 'assemble'){
 if($Assembly -ne 'separate'){throw 'Coherent mode rigs the whole body source first. Use the reviewed neck plane to separate the head after rigging.'}
 if(!$FitSpec){throw 'Separate assembly requires approved -FitSpec.'}
 & $runner @common -Stage assemble -FitSpec $FitSpec
} elseif($Stage -eq 'rig'){
 if(!$Source -or !$UniRigHome){throw 'Rig requires -Source and -UniRigHome (absolute WSL path).'}
 $rigDir=Join-Path $RunDirectory 'unirig'
 $signature=Join-Path $rigDir 'source.sha256'
 $digest=(Get-FileHash -LiteralPath $Source -Algorithm SHA256).Hash
 if(Test-Path -LiteralPath $signature){
  if([IO.File]::ReadAllText($signature).Trim() -cne $digest){throw 'Rig directory belongs to another source GLB. Start a fresh run.'}
 } else {
  if(Test-Path -LiteralPath (Join-Path $rigDir '01-predicted-skeleton.fbx')){throw 'Untracked existing rig checkpoint. Use a fresh run.'}
  New-Item -ItemType Directory -Force -Path $rigDir | Out-Null
  [IO.File]::WriteAllText($signature,$digest)
 }
 if(Test-Path -LiteralPath (Join-Path $rigDir '03-unirig-native.glb')){throw 'A finished rig is already available. Use a separate run for rerigging.'}
 $wslScript=To-Wsl (Join-Path $PSScriptRoot 'runtime\unirig.sh')
 $sourcePath=To-Wsl $Source
 $outputPath=To-Wsl (Join-Path $RunDirectory 'unirig')
 $wslArgs=@('-d',$WslDistro,'--','env')
 if($ReviewSkeleton){$wslArgs+=@('UNIRIG_PAUSE_FOR_SKELETON_REVIEW=1')}
 if($UniRigLibraryDir){$wslArgs+=@("UNIRIG_SYSTEM_LIB_DIR=$UniRigLibraryDir")}
 $wslArgs+=@('bash',$wslScript,$UniRigHome,$sourcePath,$outputPath)
 if($EditedSkeleton){$wslArgs+=@(To-Wsl $EditedSkeleton)}
 & wsl.exe @wslArgs
 if($LASTEXITCODE){throw "UniRig failed: $LASTEXITCODE"}
} elseif($Stage -eq 'skin-alternative'){
 if(!$Source -or !$Candidate -or !$SkinTokensHome){throw 'SkinTokens requires an already skeletonized -Source, -Candidate and installed -SkinTokensHome.'}
 if(Test-Path -LiteralPath $Candidate){throw 'SkinTokens candidate already exists. Keep the prior result for A/B review.'}
 & wsl.exe -d $WslDistro -- bash (To-Wsl (Join-Path $PSScriptRoot 'runtime\skin-tokens.sh')) $SkinTokensHome (To-Wsl $Source) (To-Wsl $Candidate)
 if($LASTEXITCODE -or !(Test-Path -LiteralPath $Candidate -PathType Leaf)){throw "SkinTokens failed: $LASTEXITCODE"}
 Write-Output 'REVIEW: compare matching motion on UniRig and SkinTokens before choosing a skin.'
} elseif($Stage -eq 'cpu-draft'){
 if(!$Image -or !$DraftPython -or !$DraftRepo -or !$DraftWeights){throw 'CPU draft requires -Image, -DraftPython, -DraftRepo and -DraftWeights.'}
 New-Item -ItemType Directory -Force -Path $RunDirectory | Out-Null
 $draft=Join-Path $RunDirectory "$Label-cpu-draft.glb"
 if(Test-Path -LiteralPath $draft){throw 'Existing CPU draft retained. Use a new run to regenerate.'}
 $brief=Join-Path $RunDirectory "$Label-cpu-brief.json"
 [IO.File]::WriteAllText($brief,(@{references=@([IO.Path]::GetFullPath($Image))} | ConvertTo-Json -Compress))
 & $DraftPython (Join-Path $PSScriptRoot '..\stack3d\adapters\triposr.py') --repo $DraftRepo --weights $DraftWeights --brief $brief --output $draft --device cpu
 if($LASTEXITCODE -or !(Test-Path -LiteralPath $draft -PathType Leaf)){throw "CPU draft failed: $LASTEXITCODE"}
 Write-Output "DRAFT ONLY: $draft"
} elseif($Stage -eq 'normal-detail'){
 if(!$Source -or !$DenseSource -or !$Candidate -or $RayDistance -le 0){throw 'Normal-detail requires a UV-mapped -Source, aligned -DenseSource, new -Candidate and positive -RayDistance.'}
 $ray=$RayDistance.ToString([Globalization.CultureInfo]::InvariantCulture)
 & $Blender --background --threads 4 --python-exit-code 2 --python (Join-Path $PSScriptRoot 'runtime\bake-normal-detail.py') -- $DenseSource $Source $Candidate --ray-distance $ray
 if($LASTEXITCODE){throw "Normal detail bake failed: $LASTEXITCODE"}
 Write-Output 'REVIEW: compare the candidate under identical illumination before keeping it.'
} elseif($Stage -eq 'contacts'){
 if(!$Source -or !$ContactSpec -or !$ReviewEvidence){throw 'Contacts requires -Source, -ContactSpec and output -ReviewEvidence.'}
 & $Blender --background --threads 4 --python-exit-code 2 --python (Join-Path $PSScriptRoot 'runtime\capture-contacts.py') -- $Source $ContactSpec $ReviewEvidence
 if($LASTEXITCODE){throw "Contact capture failed: $LASTEXITCODE"}
} elseif($Stage -eq 'joint-check'){
 if(!$Source -or !$JointSpec -or !$ReviewEvidence){throw 'Joint-check requires -Source, -JointSpec and new -ReviewEvidence.'}
 if($CorrectionOutput -and (Test-Path -LiteralPath $CorrectionOutput)){throw 'Auto-correction requires a new output path.'}
 $jointArgs=@($Source,$JointSpec,$ReviewEvidence)
 if($Candidate){$jointArgs+=@('--candidate',$Candidate)}
 elseif($CorrectionOutput){
  $Candidate=$CorrectionOutput+'.trial.glb'
  $jointArgs+=@('--auto-candidate',$Candidate)
 }
 & $Blender --background --threads 4 --python-exit-code 2 --python (Join-Path $PSScriptRoot 'runtime\joint-check.py') -- @jointArgs
 if($LASTEXITCODE){throw "Joint check failed: $LASTEXITCODE"}
 if($CorrectionOutput){
  $py=Join-Path $Install 'venv\Scripts\python.exe'
  & $py (Join-Path $PSScriptRoot 'runtime\promote-joint.py') $Source $Candidate $ReviewEvidence $CorrectionOutput --godot $Godot
  if($LASTEXITCODE){throw "Joint candidate verification failed: $LASTEXITCODE"}
 }
} elseif($Stage -eq 'secondary-physics'){
 if(!$PhysicsProject -or !$PhysicsScene -or !$ReviewEvidence){throw 'Secondary physics requires -PhysicsProject, -PhysicsScene and a new -ReviewEvidence.'}
 if(!(Test-Path -LiteralPath (Join-Path $PhysicsProject 'project.godot') -PathType Leaf)){throw 'PhysicsProject must contain project.godot.'}
 if(Test-Path -LiteralPath $ReviewEvidence){throw 'Existing physics evidence retained; choose a new report path.'}
 $projectPath=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PhysicsProject)
 $evidencePath=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ReviewEvidence)
 $physicsRate=[string]$PhysicsHz
 $checkScript=Join-Path $PSScriptRoot 'runtime/godot/check_secondary_motion.gd'
 & $Godot --headless --fixed-fps $physicsRate --path $projectPath --script $checkScript -- $PhysicsScene $evidencePath $physicsRate
 if($LASTEXITCODE -or !(Test-Path -LiteralPath $evidencePath -PathType Leaf)){throw "Secondary physics check failed: $LASTEXITCODE"}
 Write-Output 'REVIEW ONLY: inspect synchronized off/on playback; the GLB and main pipeline are unchanged.'
} elseif($Stage -eq 'animate'){
 if(!$Source -or !$Motion -or !$BoneMap -or !$Candidate){throw 'Animate requires -Source, -Motion, -BoneMap and -Candidate.'}
 if(Test-Path -LiteralPath $Candidate){throw 'Animation candidate already exists. Choose a new path.'}
 & $Blender --background --threads 4 --python-exit-code 2 --python (Join-Path $PSScriptRoot 'runtime\retarget.py') -- $Source $Motion $BoneMap $Candidate
 if($LASTEXITCODE){throw "Animation export failed: $LASTEXITCODE"}
} elseif($Stage -eq 'coherent-split'){
 if(!$Source -or !$PlaneSpec){throw 'Coherent split requires -Source and a reviewed -PlaneSpec.'}
 $coherent=if($OutputDirectory){$OutputDirectory}else{Join-Path $RunDirectory 'coherent'}
 if((Test-Path -LiteralPath (Join-Path $coherent 'character.glb')) -or (Test-Path -LiteralPath (Join-Path $coherent 'head.glb'))){throw 'Split outputs already exist. Choose a new -OutputDirectory.'}
 & $Blender --background --threads 4 --python-exit-code 2 --python (Join-Path $PSScriptRoot 'runtime\split_coherent.py') -- $Source $PlaneSpec $coherent
 if($LASTEXITCODE){throw "Coherent split failed: $LASTEXITCODE"}
} else {
 if(!$Candidate -or (([bool]$PreserveFrom) -eq ([bool]$NewClip))){throw 'Provide -Candidate and exactly one of -PreserveFrom or -NewClip.'}
 $py=Join-Path $Install 'venv\Scripts\python.exe'
 $flags=@('--animated','--report',(Join-Path $RunDirectory "$Label-export-quality.json"),'--godot',$Godot)
 if($PreserveFrom){$flags+=@('--preserve-from',$PreserveFrom)}else{$flags+=@('--new-clip')}
 if($ReviewEvidence){$flags+=@('--review-evidence',$ReviewEvidence)}
 & $py (Join-Path $PSScriptRoot 'runtime\verify-glb.py') $Candidate @flags
 if($LASTEXITCODE){throw "Export verification failed: $LASTEXITCODE"}
}
