param(
    [string]$PulsarDir = "$env:APPDATA\Pulsar"
)

$ErrorActionPreference = "Stop"
$projRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$dllPath = Join-Path $projRoot "bridge_plugin\bin\Release\SpaceEngineersMcpBridge.dll"
$cfgPath = Join-Path $projRoot "config.json"

if (-not (Test-Path $dllPath)) {
    & (Join-Path $projRoot "build_plugin.ps1")
}

$candidates = @(
    $PulsarDir,
    "$env:LOCALAPPDATA\Pulsar",
    "$env:APPDATA\PluginLoader"
)

$targetRoot = $null
foreach ($c in $candidates) {
    if (Test-Path $c) {
        $targetRoot = $c
        break
    }
}

if (-not $targetRoot) {
    $targetRoot = $PulsarDir
    Write-Host "Pulsar directory not detected yet; creating local plugin directory at $targetRoot\Plugins\Local\SpaceEngineersMcpBridge ..."
}

$destDir = Join-Path $targetRoot "Plugins\Local\SpaceEngineersMcpBridge"
New-Item -ItemType Directory -Force -Path $destDir | Out-Null
Copy-Item -Force $dllPath (Join-Path $destDir "SpaceEngineersMcpBridge.dll")
Copy-Item -Force $cfgPath (Join-Path $destDir "config.json")
Write-Host "Deployed SpaceEngineersMcpBridge.dll and config.json to: $destDir"
