# Run from the target client checkout with pwsh -File ... -Game alas|apas.
[CmdletBinding()]
param(
    [ValidateSet('alas','apas','orchard2')] [string] $Game = 'orchard2',
    [string] $ClientRoot = (Get-Location).Path,
    [string] $Python
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Launcher = Join-Path $HOME '.codex\run-pytest.py'
if (-not $Python) {
    $Local = Join-Path $Root 'AutoScript.python.local'
    $Python = if (Test-Path -LiteralPath $Local -PathType Leaf) {
        (Get-Content -LiteralPath $Local -Raw).Trim()
    } else {
        Join-Path (Split-Path -Parent $Root) '.venv\Scripts\python.exe'
    }
}
if (-not (Test-Path -LiteralPath $Launcher -PathType Leaf)) {
    throw 'Use the pytest launcher from the Windows Codex environment or follow SDK_V2.zh-CN.md.'
}
$Source = (Resolve-Path -LiteralPath $ClientRoot).Path
if ($Game -eq 'alas') { $Source = Join-Path $Source 'python' }
if ($Game -eq 'orchard2') { $Source = $Root }
$Entry = @{alas='alas_headless\core_plugin_v2.py'; apas='apas\core_plugin_v2.py'}[$Game]
if ($Entry -and -not (Test-Path -LiteralPath (Join-Path $Source $Entry) -PathType Leaf)) {
    throw "Missing SDK v2 entry under $Source -> $Entry"
}
$Python = (Resolve-Path -LiteralPath $Python).Path
$Vars = @{
    PYTHONPATH = "$Root;$Source"
    PYTHONDONTWRITEBYTECODE = '1'
    PYTHONUTF8 = '1'
    PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
    PYTEST_ADDOPTS = ''
    ASC_V2_GAME = $Game
    ASC_V2_SOURCE = $Source
}
$Saved = @{}
Push-Location -LiteralPath $Root
try {
    foreach ($Key in $Vars.Keys) {
        $Saved[$Key] = [Environment]::GetEnvironmentVariable($Key)
        [Environment]::SetEnvironmentVariable($Key, $Vars[$Key])
    }
    & $Python $Launcher -q -p no:cacheprovider --tb=short (Join-Path $Root 'integration\test_plugin_v2_contract.py')
    $Result = $LASTEXITCODE
} finally {
    foreach ($Key in $Saved.Keys) {
        [Environment]::SetEnvironmentVariable($Key, $Saved[$Key])
    }
    Pop-Location
}
exit $Result
