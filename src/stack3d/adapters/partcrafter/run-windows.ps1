[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Install,
 [Parameter(Mandatory)][string]$Image,
 [Parameter(Mandatory)][string]$Output,
 [Parameter(Mandatory)][ValidateRange(2,16)][int]$Parts,
 [ValidateSet(512,768,1024)][int]$Tokens=1024
)
$ErrorActionPreference='Stop'
$rootPath=(Resolve-Path -LiteralPath $Install).ProviderPath
$repo=Join-Path $rootPath 'source'
$py=Join-Path $rootPath '.venv\Scripts\python.exe'
$weights=Join-Path $rootPath 'weights'
$head=& git -C $repo rev-parse HEAD
if($LASTEXITCODE -or $head -ne '3d773bf02fad51c7ab31a5615573fec93b287b30'){throw 'Unexpected PartCrafter revision.'}
if(& git -C $repo status --porcelain --untracked-files=no){throw 'Use a clean PartCrafter checkout.'}
if(!(Test-Path -LiteralPath $py -PathType Leaf) -or !(Test-Path -LiteralPath (Join-Path $weights '.verified-partcrafter-v1') -PathType Leaf)){
 throw 'Provision native PartCrafter first.'
}
$keys=@('PYTHONPATH','HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_HUB_DISABLE_IMPLICIT_TOKEN')
$prior=@{}
foreach($key in $keys){$prior[$key]=[Environment]::GetEnvironmentVariable($key)}
try {
 $env:PYTHONPATH=$repo
 $env:HF_HUB_OFFLINE='1'
 $env:TRANSFORMERS_OFFLINE='1'
 $env:HF_HUB_DISABLE_IMPLICIT_TOKEN='1'
 & $py -u (Join-Path $PSScriptRoot 'run.py') --weights $weights --image $Image --output $Output --parts $Parts --tokens $Tokens
 if($LASTEXITCODE){throw "Native PartCrafter failed ($LASTEXITCODE)."}
} finally {
 foreach($key in $keys){[Environment]::SetEnvironmentVariable($key,$prior[$key])}
}
