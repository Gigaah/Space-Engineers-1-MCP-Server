<#
.SYNOPSIS
    One-click Windows 11/10 developer installer for Space Engineers 1 MCP Server.
.DESCRIPTION
    1. Verifies Python 3.10+ on Windows (rejecting Microsoft Store alias stubs)
    2. Creates an isolated .venv and installs space-engineers-mcp
    3. Compiles SpaceEngineersMcpBridge.dll against your local Space Engineers Bin64 assemblies
    4. Runs se-mcp-verify & se-mcp-doctor
    5. Optionally merges Antigravity ~/.gemini/config/mcp_config.json (UTF-8 no BOM) under 'space-engineers'
#>
param(
    [string]$SeInstallDir = "",
    [int]$BridgePort = 18765,
    [switch]$ConfigureAntigravity
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "=== Space Engineers 1 MCP Server - Windows Developer Installer ===" -ForegroundColor Cyan

$PythonExe = $null
foreach ($cand in @("py.exe", "python.exe", "python3.exe")) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    try {
        if ($cand -eq "py.exe") {
            $resolved = & $cmd.Source -3 -c "import sys; print(sys.executable)" 2>$null
        } else {
            $resolved = $cmd.Source
        }
        if ($resolved -and ($resolved.ToLower() -notlike "*\microsoft\windowsapps\*")) {
            $ver = & $resolved -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($ver -match "^3\.(\d+)" -and [int]$Matches[1] -ge 10) {
                $PythonExe = $resolved.Trim()
                Write-Host "[OK] Found Python $ver ($PythonExe)" -ForegroundColor Green
                break
            }
        }
    } catch {}
}
if (-not $PythonExe) {
    throw "Python 3.10+ not found. Double-click Space-Engineers-1-MCP-InstallerV1.2.cmd to auto-install Python 3.12."
}

$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "[*] Creating virtual environment at $VenvDir ..." -ForegroundColor Yellow
    & $PythonExe -m venv $VenvDir
}

Write-Host "[*] Upgrading pip and installing space-engineers-mcp..." -ForegroundColor Yellow
& $VenvPython -m pip install --upgrade pip hatchling
& $VenvPython -m pip install --no-build-isolation -e "."

$Bin64Candidate = if ($SeInstallDir -ne "") { Join-Path $SeInstallDir "Bin64" } else { "C:\Program Files (x86)\Steam\steamapps\common\SpaceEngineers\Bin64" }
if (Test-Path (Join-Path $Bin64Candidate "VRage.dll")) {
    Write-Host "[*] Compiling SpaceEngineersMcpBridge.dll against $Bin64Candidate ..." -ForegroundColor Yellow
    & (Join-Path $RepoRoot "build_plugin.ps1") -SEBin64 $Bin64Candidate
}

Write-Host "`n[*] Running se-mcp-verify & se-mcp-doctor..." -ForegroundColor Cyan
& $VenvPython -m se_mcp.installer_verify
& $VenvPython -m se_mcp.doctor

if ($ConfigureAntigravity) {
    $AgyCfgPath = Join-Path $env:USERPROFILE ".gemini\config\mcp_config.json"
    $CfgFile = Join-Path $RepoRoot "config.json"
    $MergeArgs = @(
        "-m", "se_mcp.installer_verify",
        "--merge-client-config", $AgyCfgPath,
        "--server-name", "space-engineers",
        "--python-exe", $VenvPython,
        "--config-file", $CfgFile,
        "--bridge-port", "$BridgePort"
    )
    if ($SeInstallDir -ne "") { $MergeArgs += @("--se-install-dir", $SeInstallDir) }
    & $VenvPython @MergeArgs | Out-Null
    Write-Host "`n[OK] Updated Antigravity MCP config at: $AgyCfgPath (server='space-engineers')" -ForegroundColor Green
}

Write-Host "`n=== Installation Complete ===" -ForegroundColor Green
