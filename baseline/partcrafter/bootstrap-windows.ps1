[CmdletBinding()]
param([Parameter(Mandatory)][string]$Root)
$ErrorActionPreference='Stop'
$rootPath=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
if ($env:OS -ne 'Windows_NT' -or $rootPath -eq [IO.Path]::GetPathRoot($rootPath)) {throw 'Use a dedicated Windows installation directory.'}
$revision='3d773bf02fad51c7ab31a5615573fec93b287b30'
$repo=Join-Path $rootPath 'source'
$py=Join-Path $rootPath '.venv\Scripts\python.exe'
function Invoke-Checked([string]$Exe,[string[]]$Arguments){
 & $Exe @Arguments
 if($LASTEXITCODE){throw "$Exe failed ($LASTEXITCODE)."}
}
New-Item -ItemType Directory -Force -Path $rootPath | Out-Null
if(!(Test-Path -LiteralPath $repo)){
 Invoke-Checked git @('clone','--no-checkout','https://github.com/wgsxm/PartCrafter.git',$repo)
 Invoke-Checked git @('-C',$repo,'checkout','--detach',$revision)
}
$head=& git -C $repo rev-parse HEAD
if ($LASTEXITCODE -or $head -ne $revision) {throw 'Unexpected PartCrafter revision.'}
if (& git -C $repo status --porcelain --untracked-files=no) {throw 'Use a clean PartCrafter checkout.'}
if(!(Test-Path -LiteralPath $py -PathType Leaf)){
 Invoke-Checked uv @('venv','--python','3.11',(Join-Path $rootPath '.venv'))
}
$packages=@('pip','install','--python',$py)
Invoke-Checked uv ($packages+@('--index-url','https://download.pytorch.org/whl/cu128','torch==2.7.1+cu128','torchvision==0.22.1+cu128'))
Invoke-Checked uv ($packages+@('--no-deps','--only-binary=:all:','--find-links','https://data.pyg.org/whl/torch-2.7.0+cu128.html','torch_cluster==1.6.3+pt27cu128'))
Invoke-Checked uv ($packages+@('-r',(Join-Path $PSScriptRoot 'requirements.txt')))
Invoke-Checked $py @('-c','import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_name())')
$previous=[Environment]::GetEnvironmentVariable('HF_HUB_DISABLE_IMPLICIT_TOKEN')
try {
 $env:HF_HUB_DISABLE_IMPLICIT_TOKEN='1'
 Invoke-Checked $py @((Join-Path $PSScriptRoot 'weights.py'),(Join-Path $rootPath 'weights'),'--native-http')
} finally {[Environment]::SetEnvironmentVariable('HF_HUB_DISABLE_IMPLICIT_TOKEN',$previous)}
