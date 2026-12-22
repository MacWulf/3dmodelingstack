[CmdletBinding()]
param([Parameter(Mandatory)][string]$Root)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT' -or ![Environment]::Is64BitOperatingSystem) {
    throw 'Native UniRig requires Windows x64.'
}
$rootPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Root)
if ($rootPath -eq [IO.Path]::GetPathRoot($rootPath) -or $rootPath.Contains(',')) {
    throw 'Use a dedicated user-writable UniRig directory without commas.'
}
$pin = '6793c6640ff01c8fb389f3993434124bb43d2933'
$repo = Join-Path $rootPath 'code'
$py = Join-Path $rootPath '.venv\Scripts\python.exe'
$runner = Join-Path $PSScriptRoot '..\adapters\unirig\unirig-windows.py'
$stamp = Join-Path $rootPath 'native-ready'
function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed ($LASTEXITCODE)." }
}
if (!(Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install Astral uv before provisioning UniRig.' }
if (!(Get-Command nvidia-smi -ErrorAction SilentlyContinue)) { throw 'An NVIDIA driver is required for native UniRig.' }
New-Item -ItemType Directory -Force -Path $repo | Out-Null
if (Test-Path -LiteralPath $stamp) { Remove-Item -LiteralPath $stamp }
if (!(Test-Path -LiteralPath (Join-Path $repo '.git'))) {
    Invoke-Checked git @('-C',$repo,'init')
    Invoke-Checked git @('-C',$repo,'remote','add','origin','https://github.com/VAST-AI-Research/UniRig.git')
}
$head = & git -C $repo rev-parse --verify --quiet HEAD
if ($LASTEXITCODE -ne 0) {
    Invoke-Checked git @('-C',$repo,'fetch','--depth','1','origin',$pin)
    Invoke-Checked git @('-C',$repo,'checkout','--detach','FETCH_HEAD')
} elseif ($head -ne $pin) { throw 'Unexpected UniRig revision. Use a dedicated install directory.' }
if (!(Test-Path -LiteralPath $py -PathType Leaf)) {
    Invoke-Checked uv @('venv','--python','3.11',(Join-Path $rootPath '.venv'))
}
Invoke-Checked $py @('-c','import struct,sys; assert sys.platform==''win32'' and struct.calcsize(''P'')==8 and sys.version_info[:2]==(3,11)')
$install = @('pip','install','--python',$py,'--only-binary=:all:')
Invoke-Checked uv ($install + @('--index-url','https://download.pytorch.org/whl/cu128','torch==2.7.1+cu128','torchvision==0.22.1+cu128'))
Invoke-Checked uv ($install + @('-r',(Join-Path $PSScriptRoot '..\adapters\unirig\unirig-windows-lock.txt')))
Invoke-Checked uv ($install + @('--no-deps','--find-links','https://data.pyg.org/whl/torch-2.7.0+cu128.html','torch_scatter==2.1.2+pt27cu128','torch_cluster==1.6.3+pt27cu128'))
Invoke-Checked $py @($runner,'prepare',$repo)
Push-Location -LiteralPath $repo
try {
    Invoke-Checked $py @($runner,'preflight')
    Invoke-Checked $py @($runner,'models',$repo)
    $savedHub = [Environment]::GetEnvironmentVariable('HF_HOME')
    try {
        $env:HF_HOME = Join-Path $rootPath 'hf-cache'
        Invoke-Checked $py @('-c','from transformers import AutoConfig; AutoConfig.from_pretrained(''facebook/opt-350m'',revision=''08ab08cc4b72ff5593870b5d527cf4230323703c'')')
    } finally { [Environment]::SetEnvironmentVariable('HF_HOME',$savedHub) }
} finally { Pop-Location }
[IO.File]::WriteAllText($stamp,$pin)
Write-Output 'Native Windows UniRig is ready for skeleton and skin tests.'
