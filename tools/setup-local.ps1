[CmdletBinding()]
param(
    [switch] $SkipWeb, [switch] $TestDependencies, [switch] $NativeWeb,
    [ValidateSet('alas','apas','none')] [string[]] $Games = @('alas','apas')
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Workspace = Split-Path -Parent $Root
$Alas = Join-Path $Workspace 'AzurLaneAutoScript-Headless'
$Apas = Join-Path $Workspace 'AzurPromiliaAutoScript'
$EnvRoot = Join-Path $Workspace '.venv'
$Python = Join-Path $EnvRoot 'Scripts\python.exe'
$Dist = Join-Path $Root 'dist'
$Wheel = Join-Path $Dist 'autoscript_core-0.1.0-py3-none-any.whl'
$AlasPython = Join-Path $Alas 'python'

$Clients = @()
$Sources = @($Root)
if ($Games -contains 'alas') { $Clients += $Alas; $Sources += $AlasPython }
if ($Games -contains 'apas') { $Clients += $Apas; $Sources += $Apas }
if ($Clients.Count -and $Games -contains 'none') { throw 'Use none alone.' }

function Invoke-LocalBuildStep {
    param([string] $Program, [string[]] $Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Failed build step ($Program), code $LASTEXITCODE" }
}

foreach ($client in $Clients) {
    if (-not (Test-Path -LiteralPath (Join-Path $client 'requirements-core.txt'))) {
        throw "Please use the integrated client checkouts. Missing core requirements in $client"
    }
}
if (-not (Test-Path -LiteralPath $Wheel)) {
    Invoke-LocalBuildStep uv @('build', '--wheel', '--no-index', '--out-dir', $Dist, $Root)
}
$hash = (Get-FileHash -LiteralPath $Wheel -Algorithm SHA256).Hash.ToLowerInvariant()
foreach ($client in $Clients) {
    $pins = Get-Content -Raw -LiteralPath (Join-Path $client 'requirements-core.txt')
    if (-not $pins.Contains("autoscript-core==0.1.0 --hash=sha256:$hash")) { throw 'Unexpected core wheel hash' }
}
if (-not (Test-Path -LiteralPath $Python)) {
    Invoke-LocalBuildStep uv @('venv', '--no-project', '--python', '3.11', $EnvRoot)
}
$site = Join-Path $EnvRoot 'Lib\site-packages'
if (-not (Test-Path -LiteralPath $site)) { throw 'Expected a Windows Python environment.' }
$deps = @('pip','install','--python',$Python,'-r',(Join-Path $Root 'requirements-host.txt'))
foreach ($client in $Clients) {
    $Web = if ($client -eq $Alas) { 'requirements-webui.txt' } else { 'requirements-console.txt' }
    $deps += @('-r', (Join-Path $client $Web), '-r', (Join-Path $client 'requirements-tui.txt'))
}
if ($TestDependencies) { $deps += @('pytest==7.4.4', 'setuptools==75.1.0', 'httpx==0.29.0') }
Invoke-LocalBuildStep uv $deps
$offline = @('pip','install','--python',$Python,'--no-index','--no-deps','--offline','--link-mode','copy')
Invoke-LocalBuildStep uv ($offline + @($Wheel))
# ALAS intentionally removes PYTHONPATH. Only stage the verified pure Python wheel
# where its original runner already imports the selected checkout's Python modules.
if ($Clients -contains $Alas) {
    Invoke-LocalBuildStep uv ($offline + @('--target', $AlasPython, $Wheel))
}
[IO.File]::WriteAllLines((Join-Path $site 'autoscript_local.pth'), $Sources,
    [Text.UTF8Encoding]::new($false))
Invoke-LocalBuildStep $Python (@('-I','-B','-c',
    'import sys; from autoscript_host.plugins import Registry; r=Registry(); assert all(r.available(k) for k in sys.argv[1:] if k != "none")'
    ) + $Games)
if ($Clients -contains $Alas) {
    Invoke-LocalBuildStep $Python @('-I','-B','-c',
        'from alas_headless.agent.node import LocalAgent as A; from autoscript_core import LocalAgent as C; assert A is C')
}
if ($Clients -contains $Apas) {
    Invoke-LocalBuildStep $Python @('-I','-B','-c',
        'from apas.core_plugin import plugin as v1; from apas.core_plugin_v2 import plugin as v2; assert v1.id == v2.id == "apas"')
}
if ($NativeWeb -and -not $SkipWeb) {
    foreach ($client in $Clients) {
        $web = Join-Path $client 'webui'
        Invoke-LocalBuildStep npm.cmd @('ci','--ignore-scripts','--prefix',$web)
        Invoke-LocalBuildStep npm.cmd @('run','build','--prefix',$web)
    }
}
Write-Output 'Ready. Run AutoScript.cmd for the local demo.'
