<#
.SYNOPSIS
    Windows 11/10 Guided Smart Installer for Space Engineers 1 MCP Server & C# In-Game Bridge.
.DESCRIPTION
    6-stage interactive installer modeled on Do-more Designer MCP & C-more EA9 MCP installers,
    compatible with stock Windows PowerShell 5.1 and PowerShell 7+.
    - Checks OS, connectivity / offline wheel cache, Space Engineers 1 installation & Steam DLCs,
      .NET Framework 4.8 runtime & compiler (csc.exe), Visual C++ Runtime, Python 3.10+, and
      optional Pulsar Plugin Loader.
    - Offers automatic download & installation of any missing prerequisites with user permission.
    - Detects existing installations (both in %LOCALAPPDATA%\Space-Engineers-MCP and previously
      registered AI client MCP configs), safely stops active MCP server processes, and performs
      either an in-place Upgrade/Repair (preserving config.json auth token) or Clean Reinstall.
    - Compiles SpaceEngineersMcpBridge.dll directly against the local Space Engineers Bin64 DLLs.
    - Safely merges Antigravity, Claude Desktop, and Cursor MCP JSON configs (UTF-8 without BOM)
      with timestamped backups while preserving all coexisting MCP servers.
    - Runs a live end-to-end MCP stdio handshake self-test (54 tools) & readiness scorecard.
#>
[CmdletBinding()]
param(
    [string]$SourceRoot = "",
    [string]$InstallDir = "",
    [string]$SeInstallDir = "",
    [int]$BridgePort = 18765,
    [switch]$CleanReinstall,
    [switch]$Unattended
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {}

if (-not $SourceRoot -or -not (Test-Path $SourceRoot)) {
    $SourceRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
}

$SteamStoreUrl       = "https://store.steampowered.com/app/244850/Space_Engineers/"
$PythonFallbackUrl   = "https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe"
$VcRedistFallbackUrl = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
$Net48FallbackUrl    = "https://go.microsoft.com/fwlink/?linkid=2088631"
$PulsarReleasesApi   = "https://api.github.com/repos/SpaceGT/Pulsar/releases/latest"
$PulsarReleasesPage  = "https://github.com/SpaceGT/Pulsar/releases"

$TempLogPath = Join-Path $env:TEMP ("SpaceEngineersMCP_Install_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".log")
try { Start-Transcript -Path $TempLogPath -Force | Out-Null } catch {}

# ---------------------------------------------------------------------------
# Console UI Helpers
# ---------------------------------------------------------------------------

function Write-Banner {
    param([string]$Title)
    Write-Host ""
    Write-Host "========================================================================" -ForegroundColor Cyan
    Write-Host "  $Title" -ForegroundColor Cyan
    Write-Host "========================================================================" -ForegroundColor Cyan
}

function Write-Stage {
    param([int]$Number, [int]$Total, [string]$Name)
    Write-Host ""
    Write-Host "------------------------------------------------------------------------" -ForegroundColor DarkCyan
    Write-Host ("  STAGE {0}/{1}: {2}" -f $Number, $Total, $Name) -ForegroundColor White
    Write-Host "------------------------------------------------------------------------" -ForegroundColor DarkCyan
}

function Write-Ok   { param([string]$Msg) Write-Host "  [OK]   $Msg" -ForegroundColor Green }
function Write-Warn { param([string]$Msg) Write-Host "  [WARN] $Msg" -ForegroundColor Yellow }
function Write-Fail { param([string]$Msg) Write-Host "  [FAIL] $Msg" -ForegroundColor Red }
function Write-Info { param([string]$Msg) Write-Host "  [*]    $Msg" -ForegroundColor Gray }

function Ask-YesNo {
    param(
        [string]$Prompt,
        [bool]$DefaultYes = $true
    )
    if ($Unattended) { return $DefaultYes }
    while ($true) {
        Write-Host "  $Prompt [" -NoNewline
        if ($DefaultYes) {
            Write-Host "Y" -ForegroundColor Green -NoNewline
            Write-Host "/n]: " -NoNewline
        } else {
            Write-Host "y/" -NoNewline
            Write-Host "N" -ForegroundColor Green -NoNewline
            Write-Host "]: " -NoNewline
        }
        $ans = Read-Host
        if ([string]::IsNullOrWhiteSpace($ans)) { return $DefaultYes }
        $norm = $ans.Trim().ToLower()
        if ($norm -in @("y", "yes")) { return $true }
        if ($norm -in @("n", "no"))  { return $false }
        Write-Host "  Please enter Y or N." -ForegroundColor Yellow
    }
}

function Ask-Value {
    param(
        [string]$Prompt,
        [string]$Default = "",
        [string]$Suffix = ""
    )
    if ($Unattended) { return $Default }
    if ($Default -ne "") {
        Write-Host "  $Prompt [" -NoNewline
        Write-Host $Default -ForegroundColor Green -NoNewline
        if ($Suffix -ne "") {
            Write-Host "] $Suffix`: " -NoNewline
        } else {
            Write-Host "]: " -NoNewline
        }
    } else {
        if ($Suffix -ne "") {
            Write-Host "  $Prompt $Suffix`: " -NoNewline
        } else {
            Write-Host "  $Prompt`: " -NoNewline
        }
    }
    $ans = Read-Host
    if ([string]::IsNullOrWhiteSpace($ans)) { return $Default }
    return $ans.Trim()
}

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath    = [Environment]::GetEnvironmentVariable("Path", "User")
    $combined = @()
    if ($machinePath) { $combined += $machinePath }
    if ($userPath)    { $combined += $userPath }
    $env:Path = ($combined -join ";")
}

function Get-WindowsInfo {
    $regPath = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    $props = Get-ItemProperty -Path $regPath -ErrorAction SilentlyContinue
    $buildNum = [Environment]::OSVersion.Version.Build
    if ($props -and $props.CurrentBuildNumber) {
        try { $buildNum = [int]$props.CurrentBuildNumber } catch {}
    }
    $displayVer = if ($props -and $props.DisplayVersion) { $props.DisplayVersion } else { "" }
    $ubr = if ($props -and $null -ne $props.UBR) { $props.UBR } else { 0 }
    $isWin11 = ($buildNum -ge 22000)
    $label = if ($isWin11) {
        "Windows 11 $displayVer (Build $buildNum.$ubr)"
    } elseif ($buildNum -ge 10240) {
        "Windows 10 $displayVer (Build $buildNum.$ubr)"
    } else {
        "Windows (Build $buildNum)"
    }
    return @{
        IsWindows11 = $isWin11
        IsSupported = ($buildNum -ge 10240 -and [Environment]::Is64BitOperatingSystem)
        Build       = $buildNum
        Label       = $label.Trim()
        Is64Bit     = [Environment]::Is64BitOperatingSystem
        Arch        = $env:PROCESSOR_ARCHITECTURE
        PSVersion   = $PSVersionTable.PSVersion.ToString()
    }
}

function Get-Net48Status {
    $cscPath = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    $hasCsc = Test-Path $cscPath
    $release = 0
    try {
        $ndp = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full" -ErrorAction SilentlyContinue
        if ($ndp -and $ndp.Release) { $release = [int]$ndp.Release }
    } catch {}
    # 528040 is .NET Framework 4.8 minimum release key
    $isNet48 = ($release -ge 528040)
    return @{
        IsNet48 = $isNet48
        Release = $release
        HasCsc  = $hasCsc
        CscPath = if ($hasCsc) { $cscPath } else { $null }
    }
}

function Find-SpaceEngineersInstall {
    param([string]$CustomPath = "")
    $roots = New-Object System.Collections.Generic.List[string]

    if ($CustomPath) {
        if ($CustomPath.ToLower().EndsWith("spaceengineers.exe")) {
            $roots.Add((Split-Path -Parent (Split-Path -Parent $CustomPath)))
        } elseif ($CustomPath.ToLower().EndsWith("\bin64")) {
            $roots.Add((Split-Path -Parent $CustomPath))
        } else {
            $roots.Add($CustomPath)
        }
    }

    if ($env:SE_INSTALL_DIR) { $roots.Add($env:SE_INSTALL_DIR) }

    # Discover Steam root & additional Steam libraryfolders.vdf paths
    $steamBases = New-Object System.Collections.Generic.List[string]
    try {
        $stReg = Get-ItemProperty "HKCU:\Software\Valve\Steam" -ErrorAction SilentlyContinue
        if ($stReg -and $stReg.SteamPath) {
            $sp = ($stReg.SteamPath -replace "/", "\")
            if (Test-Path $sp) { $steamBases.Add($sp) }
        }
    } catch {}
    foreach ($d in @("C:\Program Files (x86)\Steam", "C:\Program Files\Steam", "D:\SteamLibrary", "E:\SteamLibrary", "F:\SteamLibrary")) {
        if ((Test-Path $d) -and (-not $steamBases.Contains($d))) { $steamBases.Add($d) }
    }

    foreach ($sb in @($steamBases)) {
        $vdf = Join-Path $sb "steamapps\libraryfolders.vdf"
        if (Test-Path $vdf) {
            try {
                Select-String -Path $vdf -Pattern '"path"\s+"([^"]+)"' | ForEach-Object {
                    $libPath = ($_.Matches[0].Groups[1].Value -replace "\\\\", "\")
                    if ((Test-Path $libPath) -and (-not $steamBases.Contains($libPath))) {
                        $steamBases.Add($libPath)
                    }
                }
            } catch {}
        }
    }

    foreach ($sb in $steamBases) {
        foreach ($cand in @(
            (Join-Path $sb "steamapps\common\SpaceEngineers"),
            (Join-Path $sb "common\SpaceEngineers")
        )) {
            if ((Test-Path $cand) -and (-not $roots.Contains($cand))) { $roots.Add($cand) }
        }
    }

    foreach ($r in $roots) {
        $exe = Join-Path $r "Bin64\SpaceEngineers.exe"
        $vrage = Join-Path $r "Bin64\VRage.dll"
        $sbcDir = Join-Path $r "Content\Data\CubeBlocks"
        if ((Test-Path $exe) -and (Test-Path $vrage)) {
            $sbcCount = if (Test-Path $sbcDir) { (Get-ChildItem "$sbcDir\*.sbc" -ErrorAction SilentlyContinue).Count } else { 0 }
            $buildId = $null
            $manifest = Join-Path (Split-Path -Parent (Split-Path -Parent $r)) "appmanifest_244850.acf"
            if (Test-Path $manifest) {
                $m = Select-String -Path $manifest -Pattern '"buildid"\s+"(\d+)"' | Select-Object -First 1
                if ($m) { $buildId = $m.Matches[0].Groups[1].Value }
            }
            return @{
                Found      = $true
                RootDir    = (Resolve-Path $r).Path
                ExePath    = $exe
                Bin64Dir   = (Join-Path $r "Bin64")
                SbcCount   = $sbcCount
                BuildId    = $buildId
                AppDataDir = (Join-Path $env:APPDATA "SpaceEngineers")
            }
        }
    }

    return @{
        Found      = $false
        RootDir    = $null
        ExePath    = $null
        Bin64Dir   = $null
        SbcCount   = 0
        BuildId    = $null
        AppDataDir = (Join-Path $env:APPDATA "SpaceEngineers")
    }
}

function Find-RealPython {
    $candidates = New-Object System.Collections.Generic.List[string]
    $pyLauncher = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            foreach ($verTag in @("-3.12", "-3.11", "-3.13", "-3.10", "-3")) {
                $out = & $pyLauncher.Source $verTag -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path $out.Trim())) { $candidates.Add($out.Trim()) }
            }
        } catch {} finally { $ErrorActionPreference = $prevEap }
    }
    foreach ($cmdName in @("python.exe", "python3.exe")) {
        Get-Command $cmdName -All -ErrorAction SilentlyContinue | ForEach-Object {
            if ($_.Source) { $candidates.Add($_.Source) }
        }
    }
    foreach ($g in @("$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "C:\Python3*\python.exe", "C:\Program Files\Python3*\python.exe")) {
        Get-Item -Path $g -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object { $candidates.Add($_.FullName) }
    }

    $seen = @{}
    foreach ($exe in $candidates) {
        $norm = $exe.ToLower()
        if ($seen.ContainsKey($norm)) { continue }
        $seen[$norm] = $true
        if ($norm -like "*\microsoft\windowsapps\*") { continue }
        if (-not (Test-Path $exe)) { continue }
        try {
            $probe = & $exe -c "import sys, venv; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $probe -match "^(\d+)\.(\d+)\.(\d+)") {
                if ([int]$Matches[1] -eq 3 -and [int]$Matches[2] -ge 10) {
                    return @{ Found = $true; ExePath = $exe; Version = $probe.Trim() }
                }
            }
        } catch {}
    }
    return @{ Found = $false; ExePath = $null; Version = $null }
}

function Find-PulsarInstall {
    foreach ($cand in @("$env:APPDATA\Pulsar", "$env:LOCALAPPDATA\Pulsar", "$env:APPDATA\PluginLoader")) {
        if (Test-Path $cand) {
            $exe = Get-ChildItem -Path $cand -Filter "*.exe" -Recurse -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match "Pulsar|Legacy|PluginLoader" } | Select-Object -First 1
            return @{
                Found   = $true
                RootDir = $cand
                ExePath = if ($exe) { $exe.FullName } else { $null }
            }
        }
    }
    return @{ Found = $false; RootDir = $null; ExePath = $null }
}

function Get-ExistingMcpRegistrations {
    param([string]$TargetInstallDir)
    $found = New-Object System.Collections.Generic.List[string]
    if (Test-Path (Join-Path $TargetInstallDir ".venv\Scripts\python.exe")) {
        $ver = "unknown"
        $py = Join-Path $TargetInstallDir ".venv\Scripts\python.exe"
        try {
            $vOut = & $py -c "import importlib.metadata as m; print(m.version('space-engineers-mcp'))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $vOut) { $ver = $vOut.Trim() }
        } catch {}
        $found.Add("Installed folder at $TargetInstallDir (v$ver)")
    }
    foreach ($cfgPath in @(
        (Join-Path $env:USERPROFILE ".gemini\config\mcp_config.json"),
        (Join-Path $env:APPDATA "Claude\claude_desktop_config.json"),
        (Join-Path $env:USERPROFILE ".cursor\mcp.json")
    )) {
        if (Test-Path $cfgPath) {
            try {
                $raw = Get-Content $cfgPath -Raw -Encoding UTF8
                if ($raw -match '"space-engineers"') {
                    $found.Add("Registered 'space-engineers' entry in $cfgPath")
                }
            } catch {}
        }
    }
    return $found
}

function Install-VcRedistAuto {
    Write-Info "Acquiring Microsoft Visual C++ 2015-2022 Redistributable (x64)..."
    $winget = Get-Command "winget.exe" -ErrorAction SilentlyContinue
    if ($winget) {
        & $winget.Source install --id Microsoft.VCRedist.2015+.x64 -e --source winget --silent --accept-package-agreements --accept-source-agreements
        if (Test-Path "$env:SystemRoot\System32\vcruntime140.dll") {
            Write-Ok "Visual C++ Redistributable installed via winget."
            return $true
        }
    }
    $tmpExe = Join-Path $env:TEMP "vc_redist.x64.exe"
    Invoke-WebRequest -Uri $VcRedistFallbackUrl -OutFile $tmpExe -UseBasicParsing
    Start-Process -FilePath $tmpExe -ArgumentList "/install", "/passive", "/norestart" -Wait | Out-Null
    Remove-Item $tmpExe -Force -ErrorAction SilentlyContinue
    return (Test-Path "$env:SystemRoot\System32\vcruntime140.dll")
}

function Install-Net48Auto {
    Write-Info "Acquiring Microsoft .NET Framework 4.8 Runtime..."
    $winget = Get-Command "winget.exe" -ErrorAction SilentlyContinue
    if ($winget) {
        & $winget.Source install --id Microsoft.DotNet.Framework.DeveloperPack_4 -e --source winget --accept-package-agreements --accept-source-agreements
        $st = Get-Net48Status
        if ($st.IsNet48 -and $st.HasCsc) {
            Write-Ok ".NET Framework 4.8 installed via winget."
            return $st
        }
    }
    $tmpExe = Join-Path $env:TEMP "ndp48-web.exe"
    Invoke-WebRequest -Uri $Net48FallbackUrl -OutFile $tmpExe -UseBasicParsing
    Start-Process -FilePath $tmpExe -ArgumentList "/passive", "/norestart" -Wait | Out-Null
    Remove-Item $tmpExe -Force -ErrorAction SilentlyContinue
    return (Get-Net48Status)
}

function Install-PythonAuto {
    Write-Info "Acquiring official Python 3.12 (64-bit)..."
    $winget = Get-Command "winget.exe" -ErrorAction SilentlyContinue
    if ($winget) {
        & $winget.Source install --id Python.Python.3.12 -e --source winget --scope user --accept-package-agreements --accept-source-agreements
        Refresh-SessionPath
        $check = Find-RealPython
        if ($check.Found) {
            Write-Ok "Python $($check.Version) installed via winget ($($check.ExePath))."
            return $check
        }
    }
    $tmpPy = Join-Path $env:TEMP "python-3.12.8-amd64.exe"
    Invoke-WebRequest -Uri $PythonFallbackUrl -OutFile $tmpPy -UseBasicParsing
    $proc = Start-Process -FilePath $tmpPy -ArgumentList "/passive", "InstallAllUsers=0", "PrependPath=1", "Include_pip=1", "Include_launcher=1", "Include_test=0" -Wait -PassThru
    Remove-Item $tmpPy -Force -ErrorAction SilentlyContinue
    if ($proc.ExitCode -ne 0) { throw "Python 3.12 installer exited with code $($proc.ExitCode)." }
    Refresh-SessionPath
    $check = Find-RealPython
    if (-not $check.Found) { throw "Python 3.12 installed, but could not locate python.exe automatically." }
    Write-Ok "Python $($check.Version) installed at $($check.ExePath)."
    return $check
}

function Install-PulsarAuto {
    Write-Info "Fetching latest SpaceGT/Pulsar release from GitHub..."
    try {
        $headers = @{ "User-Agent" = "SpaceEngineersMCP-Installer/1.2" }
        $rel = Invoke-RestMethod -Uri $PulsarReleasesApi -Headers $headers -TimeoutSec 15
        $asset = $rel.assets | Where-Object { $_.name -match "\.zip$|\.exe$" -and $_.name -notmatch "Linux" } | Select-Object -First 1
        if ($asset) {
            $destRoot = Join-Path $env:APPDATA "Pulsar"
            New-Item -ItemType Directory -Force -Path $destRoot | Out-Null
            $dlPath = Join-Path $env:TEMP $asset.name
            Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $dlPath -UseBasicParsing
            if ($asset.name.ToLower().EndsWith(".zip")) {
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                [System.IO.Compression.ZipFile]::ExtractToDirectory($dlPath, $destRoot)
                Remove-Item $dlPath -Force -ErrorAction SilentlyContinue
            } else {
                Copy-Item -Force $dlPath (Join-Path $destRoot $asset.name)
                Remove-Item $dlPath -Force -ErrorAction SilentlyContinue
            }
            Write-Ok "Downloaded Pulsar ($($rel.tag_name)) to $destRoot"
            return (Find-PulsarInstall)
        }
    } catch {
        Write-Warn "Could not auto-download Pulsar ($($_.Exception.Message)). Opening GitHub releases page..."
        Start-Process $PulsarReleasesPage
    }
    return (Find-PulsarInstall)
}

function New-WindowsShortcut {
    param(
        [string]$ShortcutPath,
        [string]$TargetPath,
        [string]$Arguments = "",
        [string]$WorkingDirectory = "",
        [string]$Description = ""
    )
    $parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $TargetPath
    if ($Arguments)        { $sc.Arguments = $Arguments }
    if ($WorkingDirectory) { $sc.WorkingDirectory = $WorkingDirectory }
    if ($Description)      { $sc.Description = $Description }
    $sc.Save()
}

# ===========================================================================
# STAGE 0: UPFRONT REQUIREMENTS & STAGES BRIEFING
# ===========================================================================

if (-not $Unattended) { Clear-Host }
Write-Banner "Space Engineers 1 MCP Server & In-Game Bridge - Installer V1.2"

Write-Host ""
Write-Host "  Welcome! This installer sets up everything needed for your AI assistant" -ForegroundColor White
Write-Host "  to design, analyze, manually pilot your character to build & weld block-by-block," -ForegroundColor White
Write-Host "  and construct bases, rovers, and spacecraft live inside Space Engineers 1." -ForegroundColor White
Write-Host ""
Write-Host "  Dependency Checks:" -ForegroundColor Yellow
Write-Host "    * Windows 11 / 10 (64-bit)" -ForegroundColor Gray
Write-Host "    * Space Engineers 1 (Steam installation + Installed DLC check)" -ForegroundColor Gray
Write-Host "    * .NET Framework 4.8 Runtime & C# Compiler (for SpaceEngineersMcpBridge.dll)" -ForegroundColor Gray
Write-Host "    * Python 3.10+ & Visual C++ Runtime" -ForegroundColor Gray
Write-Host "    * Optional: Pulsar Plugin Loader (or zero-install direct -plugin launcher)" -ForegroundColor Gray
Write-Host "    * Internet access for Python packages (or local 'wheels\' folder)" -ForegroundColor Gray
Write-Host ""
Write-Host "  INSTALLATION STAGES:" -ForegroundColor Yellow
Write-Host "    [1/6] Verify Windows 64-bit OS build & package connectivity" -ForegroundColor Gray
Write-Host "    [2/6] Detect Space Engineers 1, Installed DLCs & .NET Framework 4.8" -ForegroundColor Gray
Write-Host "    [3/6] Check & auto-acquire missing prerequisites (VC++ / Python / Pulsar)" -ForegroundColor Gray
Write-Host "    [4/6] Handle existing MCP installation & setup preferences" -ForegroundColor Gray
Write-Host "    [5/6] Install .venv, verify versions, compile C# plugin & merge AI configs" -ForegroundColor Gray
Write-Host "    [6/6] Run live 54-tool MCP stdio self-test & readiness scorecard" -ForegroundColor Gray
Write-Host ""

if (-not (Ask-YesNo -Prompt "Ready to begin installation?" -DefaultYes $true)) {
    Write-Host "`n  Installation cancelled by user. No changes were made." -ForegroundColor Yellow
    try { Stop-Transcript | Out-Null } catch {}
    exit 0
}

# ===========================================================================
# STAGE 1: WINDOWS & CONNECTIVITY VERIFICATION
# ===========================================================================

Write-Stage -Number 1 -Total 6 -Name "Windows & System Verification"

$winInfo = Get-WindowsInfo
if ($winInfo.IsWindows11) {
    Write-Ok "Operating System : $($winInfo.Label)"
} elseif ($winInfo.IsSupported) {
    Write-Ok "Operating System : $($winInfo.Label) (64-bit supported)"
} else {
    Write-Fail "Unsupported OS   : $($winInfo.Label). 64-bit Windows 10/11 is required."
    exit 1
}
Write-Ok "Architecture     : 64-bit=$($winInfo.Is64Bit) ($($winInfo.Arch)) | PowerShell $($winInfo.PSVersion)"

$LocalWheelsDir = Join-Path $SourceRoot "wheels"
$UseOfflineWheels = (Test-Path $LocalWheelsDir) -and ((Get-ChildItem -Path $LocalWheelsDir -Filter "*.whl" -ErrorAction SilentlyContinue).Count -gt 0)
if ($UseOfflineWheels) {
    Write-Ok "Offline wheel cache detected at $LocalWheelsDir."
} else {
    $netOk = $false
    try {
        $resp = Invoke-WebRequest -Uri "https://pypi.org/simple/" -Method Head -TimeoutSec 8 -UseBasicParsing -ErrorAction Stop
        $netOk = ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400)
    } catch { $netOk = $false }
    if ($netOk) {
        Write-Ok "Internet / PyPI  : Reachable (HTTPS 443)."
    } else {
        Write-Warn "Could not reach pypi.org right now. Package downloads require internet or a 'wheels\' folder."
        if (-not (Ask-YesNo -Prompt "Continue anyway?" -DefaultYes $false)) { exit 1 }
    }
}

# ===========================================================================
# STAGE 2: SPACE ENGINEERS 1 & .NET FRAMEWORK 4.8 VERIFICATION
# ===========================================================================

Write-Stage -Number 2 -Total 6 -Name "Space Engineers 1 & .NET 4.8 Verification"

$seInfo = Find-SpaceEngineersInstall -CustomPath $SeInstallDir
$showSeStatus = $true
while ($true) {
    if ($showSeStatus) {
        if ($seInfo.Found) {
            $buildTag = if ($seInfo.BuildId) { " (Steam Build $($seInfo.BuildId))" } else { "" }
            Write-Ok "Space Engineers  : Verified at $($seInfo.RootDir)$buildTag"
            Write-Ok "Game Assemblies  : $($seInfo.Bin64Dir) (SpaceEngineers.exe & VRage.dll OK)"
            Write-Ok "Block Data SBCs  : $($seInfo.SbcCount) CubeBlocks/*.sbc files found"
            if (Test-Path $seInfo.AppDataDir) {
                Write-Ok "User AppData Dir : $($seInfo.AppDataDir)"
            }
            break
        } else {
            Write-Warn "Space Engineers 1 (Bin64\SpaceEngineers.exe) was NOT found in standard Steam libraries."
            if ($Unattended) { break }
        }
    }
    $showSeStatus = $false

    Write-Host ""
    Write-Host "  Options:" -ForegroundColor Yellow
    Write-Host "    [1] Continue installing MCP Server anyway (offline blueprint tools still work)" -ForegroundColor Gray
    Write-Host "    [2] Open Space Engineers 1 on Steam to install it" -ForegroundColor Green
    Write-Host "    [3] Re-scan Steam libraries for Space Engineers 1" -ForegroundColor Gray
    Write-Host "    [4] Specify a custom Space Engineers folder or SpaceEngineers.exe path" -ForegroundColor Gray
    Write-Host "    [5] Abort Installation" -ForegroundColor Gray

    $choice = Ask-Value -Prompt "Choose [1/2/3/4/5]" -Default "4" -Suffix "(Enter for default)"
    if ($choice -eq "1") { break }
    elseif ($choice -eq "2") { Start-Process $SteamStoreUrl; continue }
    elseif ($choice -eq "3") { $seInfo = Find-SpaceEngineersInstall; $showSeStatus = $true; continue }
    elseif ($choice -eq "4") { $custom = Ask-Value -Prompt "Path to SpaceEngineers folder or SpaceEngineers.exe"; $seInfo = Find-SpaceEngineersInstall -CustomPath $custom; $showSeStatus = $true; continue }
    elseif ($choice -eq "5") { try { Stop-Transcript | Out-Null } catch {}; exit 0 }
}

$net48 = Get-Net48Status
if ($net48.IsNet48 -and $net48.HasCsc) {
    Write-Ok ".NET Framework   : .NET 4.8 verified (Release $($net48.Release), csc.exe ready)"
} else {
    Write-Warn ".NET Framework 4.8 or csc.exe missing (Release=$($net48.Release), csc=$($net48.HasCsc))."
    if (Ask-YesNo -Prompt "Automatically download and install Microsoft .NET Framework 4.8 now?" -DefaultYes $true) {
        $net48 = Install-Net48Auto
    }
}

# ===========================================================================
# STAGE 3: AUTOMATIC PREREQUISITE CHECK & ACQUISITION (VC++, PYTHON, PULSAR)
# ===========================================================================

Write-Stage -Number 3 -Total 6 -Name "Automatic Prerequisite Check & Acquisition"

if ((Test-Path "$env:SystemRoot\System32\vcruntime140.dll") -and (Test-Path "$env:SystemRoot\System32\vcruntime140_1.dll")) {
    Write-Ok "Visual C++       : Present (vcruntime140.dll verified)."
} else {
    Write-Warn "Visual C++ 2015-2022 Redistributable (x64) is missing."
    if (Ask-YesNo -Prompt "Automatically download and install Microsoft Visual C++ Runtime now?" -DefaultYes $true) {
        Install-VcRedistAuto | Out-Null
    }
}

$pyInfo = Find-RealPython
if ($pyInfo.Found) {
    Write-Ok "Python Runtime   : Python $($pyInfo.Version) verified ($($pyInfo.ExePath))"
} else {
    Write-Warn "No genuine Python 3.10+ installation was found."
    if (Ask-YesNo -Prompt "Automatically download and install official Python 3.12 (64-bit) now?" -DefaultYes $true) {
        $pyInfo = Install-PythonAuto
    } else {
        Write-Fail "Python 3.10+ is required to run the Space Engineers 1 MCP Server."
        exit 1
    }
}

$pulsarInfo = Find-PulsarInstall
if ($pulsarInfo.Found) {
    Write-Ok "Pulsar Loader    : Detected at $($pulsarInfo.RootDir)"
} else {
    Write-Info "Pulsar Plugin Loader is optional (built-in launch_se_with_mcp.bat works with zero extra tools)."
    if (-not $Unattended) {
        if (Ask-YesNo -Prompt "Would you also like to download & install Pulsar Plugin Loader from GitHub?" -DefaultYes $false) {
            $pulsarInfo = Install-PulsarAuto
        }
    }
}

# ===========================================================================
# STAGE 4: EXISTING INSTALLATION HANDLING & CONFIGURATION PREFERENCES
# ===========================================================================

Write-Stage -Number 4 -Total 6 -Name "Existing Install Check & Preferences"
Write-Host "  (Options shown in " -ForegroundColor Gray -NoNewline
Write-Host "green" -ForegroundColor Green -NoNewline
Write-Host " are defaults - press Enter to accept them.)" -ForegroundColor Gray
Write-Host ""

$DefaultInstallDir = if ($InstallDir -ne "") { $InstallDir } else { Join-Path $env:LOCALAPPDATA "Space-Engineers-MCP" }
$TargetDir = Ask-Value -Prompt "Install directory" -Default $DefaultInstallDir -Suffix "(press Enter for default)"

$DoCleanReinstall = [bool]$CleanReinstall
$existingItems = Get-ExistingMcpRegistrations -TargetInstallDir $TargetDir
if ($existingItems.Count -gt 0) {
    Write-Host ""
    Write-Warn "Existing Space Engineers MCP installation / registration detected:"
    foreach ($ex in $existingItems) {
        Write-Host "    * $ex" -ForegroundColor Yellow
    }
    if (-not $Unattended -and -not $CleanReinstall) {
        Write-Host ""
        Write-Host "  Existing Installation Action:" -ForegroundColor Yellow
        Write-Host "    [1] Upgrade / Repair in-place (preserves your config.json auth token & caches)" -ForegroundColor Green
        Write-Host "    [2] Clean Reinstall (rebuilds fresh .venv, fresh token, and fresh plugin DLL)" -ForegroundColor Gray
        Write-Host "    [3] Abort Installation" -ForegroundColor Gray
        $upgChoice = Ask-Value -Prompt "Choose [1/2/3]" -Default "1" -Suffix "(Enter for default)"
        if ($upgChoice -eq "2") { $DoCleanReinstall = $true }
        elseif ($upgChoice -eq "3") { try { Stop-Transcript | Out-Null } catch {}; exit 0 }
    } else {
        Write-Info "Performing automated in-place Upgrade / Repair (preserving config.json token)."
    }
}

$PortStr = Ask-Value -Prompt "Localhost C# Bridge Port" -Default "$BridgePort"
try { $TargetPort = [int]$PortStr } catch { $TargetPort = 18765 }

$DeployToPulsar = $false
if ($pulsarInfo.Found) {
    $DeployToPulsar = Ask-YesNo -Prompt "Deploy SpaceEngineersMcpBridge.dll into Pulsar ($($pulsarInfo.RootDir))?" -DefaultYes $true
}

$AgyConfigPath    = Join-Path $env:USERPROFILE ".gemini\config\mcp_config.json"
$ClaudeConfigPath = Join-Path $env:APPDATA "Claude\claude_desktop_config.json"
$CursorConfigPath = Join-Path $env:USERPROFILE ".cursor\mcp.json"

$ConfigureAgy    = Ask-YesNo -Prompt "Auto-configure Antigravity MCP ($AgyConfigPath)?" -DefaultYes $true
$ConfigureClaude = Ask-YesNo -Prompt "Auto-configure Claude Desktop MCP ($ClaudeConfigPath)?" -DefaultYes (Test-Path (Split-Path -Parent $ClaudeConfigPath))
$ConfigureCursor = Ask-YesNo -Prompt "Auto-configure Cursor MCP ($CursorConfigPath)?" -DefaultYes (Test-Path (Split-Path -Parent $CursorConfigPath))
$CreateShortcuts = Ask-YesNo -Prompt "Create Start Menu shortcuts (Launch Game with MCP, Verify, Open Folder)?" -DefaultYes $true

# ===========================================================================
# STAGE 5: INSTALL FILES, VENV, C# BRIDGE BUILD & CLIENT CONFIGS
# ===========================================================================

Write-Stage -Number 5 -Total 6 -Name "Installing MCP Server, Dependencies & C# Bridge"

$SrcNorm = (Resolve-Path $SourceRoot).Path.TrimEnd("\")
New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$DstNorm = (Resolve-Path $TargetDir).Path.TrimEnd("\")
$VenvDir    = Join-Path $TargetDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$TargetConfigJson = Join-Path $TargetDir "config.json"

# Stop any running Space Engineers MCP Python server processes so .venv & files upgrade cleanly without locks
try {
    $targetVenvPrefix = $VenvDir.ToLower()
    $activeMcp = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $cmdLine = if ($_.CommandLine) { $_.CommandLine.ToLower() } else { "" }
        $exePath = if ($_.ExecutablePath) { $_.ExecutablePath.ToLower() } else { "" }
        ($cmdLine -like "*se_mcp*" -or $cmdLine -like "*space-engineers-mcp*") -or ($exePath -like "$targetVenvPrefix*")
    })
    if ($activeMcp.Count -gt 0) {
        if (Ask-YesNo -Prompt "Stop $($activeMcp.Count) running Space Engineers MCP server process(es) so upgrade can proceed cleanly?" -DefaultYes $true) {
            foreach ($proc in $activeMcp) { try { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue } catch {} }
            Start-Sleep -Milliseconds 600
            Write-Ok "Stopped $($activeMcp.Count) running MCP process(es)."
        }
    }
} catch {}

# Preserve existing config.json token across in-place upgrades
$SavedConfigContent = $null
if ((-not $DoCleanReinstall) -and (Test-Path $TargetConfigJson)) {
    try { $SavedConfigContent = Get-Content $TargetConfigJson -Raw -Encoding UTF8 } catch {}
}

if ($DoCleanReinstall -and (Test-Path $VenvDir)) {
    Write-Info "Clean Reinstall selected: removing previous .venv at $VenvDir ..."
    Remove-Item -Path $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
}

if ($SrcNorm.ToLower() -ne $DstNorm.ToLower()) {
    Write-Info "Copying Space Engineers MCP Server files to $TargetDir ..."
    foreach ($item in @(
        "pyproject.toml", "README.md", "REVISION_NOTES.md", "CHANGELOG.md", "LICENSE", "START_HERE.txt",
        "INSTALL.bat", "install_windows.ps1", "start_server.bat",
        "build_plugin.ps1", "install_to_pulsar.ps1", "launch_se_with_mcp.bat",
        "mcp_server", "bridge_plugin", "configs", "scripts", "tests", "docs"
    )) {
        $srcPath = Join-Path $SourceRoot $item
        if (Test-Path $srcPath) {
            $dstPath = Join-Path $TargetDir $item
            if (Test-Path $dstPath) { Remove-Item -Path $dstPath -Recurse -Force -ErrorAction SilentlyContinue }
            Copy-Item -Path $srcPath -Destination $dstPath -Recurse -Force
        }
    }
}

if ($SavedConfigContent) {
    Set-Content -Path $TargetConfigJson -Value $SavedConfigContent -Encoding UTF8
    Write-Ok "Preserved existing config.json & authentication token."
}

try { Get-ChildItem -Path $TargetDir -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue } catch {}
Write-Ok "Package files installed at $TargetDir"

if (-not (Test-Path $VenvPython)) {
    Write-Info "Creating isolated Python virtual environment (.venv)..."
    & $pyInfo.ExePath -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPython)) { throw "Failed to create .venv at $VenvDir." }
} else {
    Write-Ok "Existing .venv detected - upgrading & verifying package versions in-place."
}

# Clean any leftover ~* temp directories from interrupted pip runs
Remove-Item -Recurse -Force (Join-Path $VenvDir "Lib\site-packages\~*") -ErrorAction SilentlyContinue

& $VenvPython -m ensurepip --upgrade 2>$null | Out-Null
if (-not $UseOfflineWheels) {
    & $VenvPython -m pip install --upgrade pip hatchling wheel --retries 5 --timeout 60 --quiet
}

Push-Location $TargetDir
try {
    if ($UseOfflineWheels) {
        & $VenvPython -m pip install --no-index --find-links (Join-Path $TargetDir "wheels") --no-build-isolation -e "."
    } else {
        Write-Info "Installing & verifying space-engineers-mcp dependencies (mcp>=1.12, pillow>=10.0, httpx>=0.27)..."
        & $VenvPython -m pip install --upgrade --retries 5 --timeout 60 --no-build-isolation -e "."
    }
    if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE." }
} finally { Pop-Location }
Write-Ok "Installed space-engineers-mcp and verified dependency versions."

# Initialize or update config.json with discovered Space Engineers path & selected bridge port
$seRootEsc = if ($seInfo.Found -and $seInfo.RootDir) { $seInfo.RootDir } else { "" }
& $VenvPython -c "import os, sys; os.environ['SE_MCP_CONFIG'] = sys.argv[1]; from pathlib import Path; from se_mcp.config import load_or_create_config, save_config; cfg = load_or_create_config(Path(sys.argv[1])); cfg.bridge_port = int(sys.argv[2]); cfg.se_install_dir = sys.argv[3] or cfg.se_install_dir; save_config(cfg, Path(sys.argv[1]))" $TargetConfigJson "$TargetPort" $seRootEsc
Write-Ok "Updated config.json (port=$TargetPort, auth_token ready)."

# Update launch_se_with_mcp.bat with the exact discovered Bin64 path & Compile SpaceEngineersMcpBridge.dll + zero-Pulsar SpaceEngineersMcpLauncher.exe
if ($seInfo.Found -and $seInfo.Bin64Dir) {
    $launcherPath = Join-Path $TargetDir "launch_se_with_mcp.bat"
    $launcherLines = @(
        "@echo off",
        "setlocal",
        "set `"SE_BIN64=$($seInfo.Bin64Dir)`"",
        "set `"PLUGIN_DLL=%~dp0bridge_plugin\bin\Release\SpaceEngineersMcpBridge.dll`"",
        "set `"LAUNCHER_EXE=%~dp0bridge_plugin\bin\Release\SpaceEngineersMcpLauncher.exe`"",
        "set `"SE_MCP_CONFIG=%~dp0config.json`"",
        "set `"SteamAppId=244850`"",
        "set `"SteamGameId=244850`"",
        "",
        "if not exist `"%PLUGIN_DLL%`" (",
        "    echo [SpaceEngineersMCP] Compiling plugin DLL and bootstrapper...",
        "    powershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0build_plugin.ps1`" -SEBin64 `"%SE_BIN64%`"",
        ")",
        "if not exist `"%LAUNCHER_EXE%`" (",
        "    echo [SpaceEngineersMCP] Compiling zero-Pulsar launcher bootstrapper...",
        "    powershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0build_plugin.ps1`" -SEBin64 `"%SE_BIN64%`"",
        ")",
        "",
        "if not exist `"%SE_BIN64%\SpaceEngineers.exe`" (",
        "    echo [ERROR] SpaceEngineers.exe not found at `"%SE_BIN64%\SpaceEngineers.exe`"",
        "    pause",
        "    exit /b 1",
        ")",
        "",
        "echo [SpaceEngineersMCP] Launching Space Engineers 1 with MCP Bridge Plugin (port $TargetPort)...",
        "pushd `"%SE_BIN64%`"",
        "start `"`" `"%LAUNCHER_EXE%`" -sebin64 `"%SE_BIN64%`" -plugin `"%PLUGIN_DLL%`" %*",
        "popd"
    )
    [System.IO.File]::WriteAllText($launcherPath, ($launcherLines -join "`r`n") + "`r`n", [System.Text.Encoding]::ASCII)

    if ($net48.HasCsc) {
        Write-Info "Compiling SpaceEngineersMcpBridge.dll & SpaceEngineersMcpLauncher.exe against $($seInfo.Bin64Dir) ..."
        & (Join-Path $TargetDir "build_plugin.ps1") -SEBin64 $seInfo.Bin64Dir
        Write-Ok "Compiled binary-matched SpaceEngineersMcpBridge.dll & zero-Pulsar SpaceEngineersMcpLauncher.exe."
    }
}

if ($DeployToPulsar -and $pulsarInfo.Found) {
    & (Join-Path $TargetDir "install_to_pulsar.ps1") -PulsarDir $pulsarInfo.RootDir
    Write-Ok "Deployed SpaceEngineersMcpBridge.dll to Pulsar."
}

$clientTargets = @()
if ($ConfigureAgy)    { $clientTargets += @{ Name = "Antigravity";    Path = $AgyConfigPath } }
if ($ConfigureClaude) { $clientTargets += @{ Name = "Claude Desktop"; Path = $ClaudeConfigPath } }
if ($ConfigureCursor) { $clientTargets += @{ Name = "Cursor";         Path = $CursorConfigPath } }

foreach ($ct in $clientTargets) {
    $mergeArgs = @(
        "-m", "se_mcp.installer_verify",
        "--merge-client-config", $ct.Path,
        "--server-name", "space-engineers",
        "--python-exe", $VenvPython,
        "--config-file", $TargetConfigJson,
        "--bridge-port", "$TargetPort"
    )
    if ($seInfo.Found -and $seInfo.RootDir) {
        $mergeArgs += @("--se-install-dir", $seInfo.RootDir)
    }
    $mergeOut = & $VenvPython @mergeArgs
    if ($LASTEXITCODE -eq 0) {
        Write-Ok "Configured $($ct.Name): $($ct.Path) (server='space-engineers')"
    } else {
        Write-Warn "Could not update $($ct.Name) config automatically."
    }
}

if ($CreateShortcuts) {
    $smFolder = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Space Engineers 1 MCP"
    $venvPySafe = $VenvPython.Replace("'", "''")
    $cfgSafe = $TargetConfigJson.Replace("'", "''")

    New-WindowsShortcut `
        -ShortcutPath (Join-Path $smFolder "Launch Space Engineers 1 (with MCP Bridge).lnk") `
        -TargetPath (Join-Path $TargetDir "launch_se_with_mcp.bat") `
        -WorkingDirectory $TargetDir `
        -Description "Launch Space Engineers 1 with the live MCP In-Game Bridge Plugin loaded"

    New-WindowsShortcut `
        -ShortcutPath (Join-Path $smFolder "Test & Verify Space Engineers MCP Server.lnk") `
        -TargetPath "powershell.exe" `
        -Arguments "-NoExit -NoProfile -ExecutionPolicy Bypass -Command `"`$env:SE_MCP_CONFIG='$cfgSafe'; & '$venvPySafe' -m se_mcp.installer_verify --install-root '$TargetDir'; & '$venvPySafe' -m se_mcp.doctor`"" `
        -WorkingDirectory $TargetDir `
        -Description "Verify Space Engineers 1 MCP Server readiness and DLC catalog"

    New-WindowsShortcut `
        -ShortcutPath (Join-Path $smFolder "Open Space Engineers MCP Folder.lnk") `
        -TargetPath "explorer.exe" `
        -Arguments "`"$TargetDir`"" `
        -WorkingDirectory $TargetDir `
        -Description "Open Space Engineers 1 MCP installation folder"

    Write-Ok "Created Start Menu shortcuts in: $smFolder"
}

# ===========================================================================
# STAGE 6: END-TO-END POST-INSTALL SELF-TEST & READINESS SCORECARD
# ===========================================================================

Write-Stage -Number 6 -Total 6 -Name "Post-Install Verification"

$ReportPath = Join-Path $TargetDir "install_report.json"
$env:SE_MCP_CONFIG = $TargetConfigJson
$verifyArgs = @(
    "-m", "se_mcp.installer_verify",
    "--install-root", $TargetDir,
    "--json-out", $ReportPath
)
if ($seInfo.Found -and $seInfo.RootDir) {
    $verifyArgs += @("--se-install-dir", $seInfo.RootDir)
}

Write-Info "Running live MCP stdio handshake (54 tools) & system verification..."
& $VenvPython @verifyArgs
$VerifyExit = $LASTEXITCODE

$FinalLogPath = Join-Path $TargetDir "install_log.txt"

if ($VerifyExit -eq 0) {
    Write-Host ""
    Write-Host '========================================================================' -ForegroundColor Green
    Write-Host '   ___ _   _ ____ _____  _    _     _' -ForegroundColor Green
    Write-Host '  |_ _| \ | / ___|_   _|/ \  | |   | |' -ForegroundColor Green
    Write-Host '   | ||  \| \___ \ | | / _ \ | |   | |' -ForegroundColor Green
    Write-Host '   | || |\  |___) || |/ ___ \| |___| |___' -ForegroundColor Green
    Write-Host '  |___|_| \_|____/ |_/_/   \_\_____|_____|' -ForegroundColor Green
    Write-Host ''
    Write-Host '   ____  _   _  ____ ____ _____ _____ ____  _____ ____  _' -ForegroundColor Green
    Write-Host '  / ___|| | | |/ ___/ ___| ____| ____|  _ \| ____|  _ \| |' -ForegroundColor Green
    Write-Host '  \___ \| | | | |  | |   |  _| |  _| | | | |  _| | | | | |' -ForegroundColor Green
    Write-Host '   ___) | |_| | |__| |___| |___| |___| |_| | |___| |_| |_|' -ForegroundColor Green
    Write-Host '  |____/ \___/ \____\____|_____|_____|____/|_____|____/(_)' -ForegroundColor Green
    Write-Host '========================================================================' -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host '========================================================================' -ForegroundColor Red
    Write-Host '  !!!  INSTALL FINISHED WITH ERRORS - ACTION REQUIRED  !!!' -ForegroundColor Red
    Write-Host '========================================================================' -ForegroundColor Red
}

Write-Host ""
Write-Host "  Install Folder  : $TargetDir" -ForegroundColor White
Write-Host "  JSON Scorecard  : $ReportPath" -ForegroundColor White
Write-Host "  Install Log     : $FinalLogPath" -ForegroundColor White
Write-Host ""
Write-Host "  HOW THE MCP SERVER RUNS:" -ForegroundColor Yellow
Write-Host "    * Mode: Standard Direct (stdio) - AUTOMATICALLY MANAGED by your AI client." -ForegroundColor White
Write-Host "    * Offline design, block catalog, physics analyzer & schematics work anytime." -ForegroundColor White
Write-Host "    * Live in-game building activates whenever Space Engineers runs via launch_se_with_mcp.bat." -ForegroundColor White
Write-Host ""
Write-Host "  NEXT STEPS:" -ForegroundColor Cyan
Write-Host "    1. Restart Antigravity (or Claude Desktop / Cursor) to activate 'space-engineers'." -ForegroundColor White
Write-Host "    2. Launch Space Engineers via Start Menu -> 'Launch Space Engineers 1 (with MCP Bridge)'" -ForegroundColor White
Write-Host "       (or run '$TargetDir\launch_se_with_mcp.bat')." -ForegroundColor White
Write-Host ""

try { Stop-Transcript | Out-Null } catch {}
try { Copy-Item -Path $TempLogPath -Destination $FinalLogPath -Force -ErrorAction SilentlyContinue } catch {}

if ($VerifyExit -ne 0) { exit 1 }
exit 0
