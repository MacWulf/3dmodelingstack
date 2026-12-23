[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Root,
 [string]$Python = 'python',
 [switch]$SkipModels,
 [switch]$WithCGAL,
 [switch]$WithWTiVo
)
$ErrorActionPreference = 'Stop'
$Root=[IO.Path]::GetFullPath($Root)
if ($Root -eq [IO.Path]::GetPathRoot($Root)) { throw 'Use a dedicated non-root directory.' }
New-Item -ItemType Directory -Force $Root | Out-Null
$manifest = Get-Content "$PSScriptRoot\..\resources\sources.json" -Raw | ConvertFrom-Json
function Run([string]$exe,[string[]]$argv) {
 & $exe @argv
 if ($LASTEXITCODE -ne 0) { throw "$exe failed ($LASTEXITCODE): $($argv -join ' ')" }
}
function Checkout([string]$path,[string[]]$pin) {
 if (!(Test-Path -LiteralPath "$path\.git")) {
   if (Test-Path -LiteralPath $path) { throw "Non-checkout already exists: $path" }
   Run git @('init','--quiet',$path)
   Run git @('-C',$path,'remote','add','origin',("https://github.com/"+$pin[0]+'.git'))
   Run git @('-C',$path,'fetch','--depth','1','origin',$pin[1])
   Run git @('-C',$path,'checkout','--detach','FETCH_HEAD')
 }
 $actual = (& git -C $path rev-parse HEAD).Trim()
 if ($LASTEXITCODE -ne 0 -or $actual -ne $pin[1]) { throw "Wrong revision at ${path}: expected $($pin[1]); found $actual" }
}
Run $Python @('-c','import sys; assert sys.version_info[:2]==(3,12),sys.version')
Checkout "$Root\ComfyUI" $manifest.ComfyUI
Checkout "$Root\PixelArtistry-Split-Character" $manifest.'PixelArtistry-Split-Character'
Checkout "$Root\PixelArtistry-Animated-Characters" $manifest.'PixelArtistry-Animated-Characters'
foreach ($node in $manifest.nodes.PSObject.Properties) {
 Checkout "$Root\ComfyUI\custom_nodes\$($node.Name)" $node.Value
}
if ($WithWTiVo) {
 foreach ($node in $manifest.optional_nodes.wtivo.PSObject.Properties) {
  Checkout "$Root\ComfyUI\custom_nodes\$($node.Name)" $node.Value
 }
}
$py="$Root\venv\Scripts\python.exe"
if (!(Test-Path $py)) { Run $Python @('-m','venv',"$Root\venv") }
Run $py @('-m','pip','install','torch==2.8.0+cu128','torchvision==0.23.0+cu128','--index-url','https://download.pytorch.org/whl/cu128')
Run $py @('-m','pip','install','-r',"$PSScriptRoot\..\adapters\pixelartistry\windows-lock.txt")
$wheel=Split-Path -Leaf $manifest.CuMeshWheel[2]
$wheelUrl=('https://raw.githubusercontent.com/'+$manifest.CuMeshWheel[0]+'/'+$manifest.CuMeshWheel[1]+'/'+$manifest.CuMeshWheel[2])
if (!(Test-Path "$Root\$wheel")) { Run curl.exe @('--fail','--location','--retry','3','--output',"$Root\$wheel",$wheelUrl) }
if ((Get-FileHash -LiteralPath "$Root\$wheel" -Algorithm SHA256).Hash -ine $manifest.CuMeshSHA256) { throw 'CuMesh wheel checksum mismatch' }
Run $py @('-m','pip','install','--no-deps',"$Root\$wheel")
if ($WithCGAL) { Run $py @('-m','pip','install','--no-deps',$manifest.CGAL[0]) }
$cc = & $py -c 'import torch; assert torch.cuda.is_available(); print(torch.cuda.get_device_capability()[0])'
if ($LASTEXITCODE -ne 0 -or $cc -notmatch '^\d+$') { throw 'A working NVIDIA CUDA runtime is required.' }

if ($WithWTiVo -and ([int]$cc -lt 12)) {
 $node="$Root\ComfyUI\custom_nodes\WTiVo-WatertightVoxel-ComfyuiNode"
 $rar="$node\build\ForNonBlackwellgpu(rtx50 and below).rar"
 Run tar.exe @('-xf',$rar,'-C',$node)
}
if (!$SkipModels) { Run $py @("$PSScriptRoot\..\adapters\pixelartistry\models.py","$Root\ComfyUI\models",'--fetch') }
Write-Host "Install staged in $Root; run documented preflight before claiming success."
