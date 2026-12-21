[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('node','master')][string]$Role,
    [Parameter(Mandatory)][string]$State,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [ValidatePattern('^AutoScript[A-Za-z0-9_-]+$')][string]$Name='AutoScriptNode',
    [switch]$AllowRun,
    [switch]$Install
)
$ErrorActionPreference='Stop'
$Project=(Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
$State=(Resolve-Path -LiteralPath $State).Path
$Python=(Resolve-Path -LiteralPath $Python).Path
$OutputDirectory=(Resolve-Path -LiteralPath $OutputDirectory).Path
$Executable=Join-Path $OutputDirectory "$Name.exe"
if (Test-Path -LiteralPath $Executable) { throw "Output already exists. Choose an empty output directory." }
if ($Role -eq 'node' -and (Get-Content -Raw -LiteralPath (Join-Path $State 'node.json') | ConvertFrom-Json).config -and !$AllowRun) {
    throw "A managed node requires -AllowRun"
}
$Compiler=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $Compiler /nologo /target:exe /reference:System.ServiceProcess.dll "/out:$Executable" (Join-Path $PSScriptRoot 'AutoScriptService.cs')
if ($LASTEXITCODE) { throw "Service build failed" }
& $Executable $Name $Python $Project $State $Role --check
if ($LASTEXITCODE) {throw "Invalid service configuration"}
if (!$Install) {Write-Output "Build and configuration check passed. No service registered.";return}
$Command='"' + $Executable + '" ' + $Name + ' "' + $Python + '" "' + $Project + '" "' + $State + '" ' + $Role
if ($AllowRun) { $Command += ' --allow-run' }
# Dedicated service identity. Grant access only to its state, never to other user profiles.
& sc.exe create $Name binPath= $Command start= delayed-auto obj= "NT SERVICE\$Name"
if ($LASTEXITCODE) {throw "Service creation failed"}
& sc.exe failure $Name reset= 86400 actions= restart/10000/restart/30000/restart/60000
if ($LASTEXITCODE) {throw "Failed to set service recovery"}
& icacls.exe $State /grant "NT SERVICE\${Name}:(OI)(CI)M"
if ($LASTEXITCODE) {throw "Service state permissions failed"}
Write-Output "Service registered. Verify read access to the project and Python before using Start-Service -Name $Name."
