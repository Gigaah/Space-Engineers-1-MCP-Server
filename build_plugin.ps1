param(
    [string]$SEBin64 = "C:\Program Files (x86)\Steam\steamapps\common\SpaceEngineers\Bin64"
)

$ErrorActionPreference = "Stop"
$projRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$bpRoot = Join-Path $projRoot "bridge_plugin"
$outDir = Join-Path $bpRoot "bin\Release"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$outDll = Join-Path $outDir "SpaceEngineersMcpBridge.dll"
$outLauncher = Join-Path $outDir "SpaceEngineersMcpLauncher.exe"

$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw ".NET Framework 4.8 csc.exe not found at $csc"
}

$refs = @(
    "System.dll",
    "System.Core.dll",
    "System.Xml.dll",
    "System.Web.Extensions.dll",
    "Microsoft.CSharp.dll",
    (Join-Path $SEBin64 "netstandard.dll"),
    (Join-Path $SEBin64 "VRage.dll"),
    (Join-Path $SEBin64 "VRage.Library.dll"),
    (Join-Path $SEBin64 "VRage.Math.dll"),
    (Join-Path $SEBin64 "VRage.Game.dll"),
    (Join-Path $SEBin64 "VRage.Render.dll"),
    (Join-Path $SEBin64 "VRage.Input.dll"),
    (Join-Path $SEBin64 "Sandbox.Common.dll"),
    (Join-Path $SEBin64 "Sandbox.Game.dll"),
    (Join-Path $SEBin64 "Sandbox.Graphics.dll"),
    (Join-Path $SEBin64 "SpaceEngineers.Game.dll"),
    (Join-Path $SEBin64 "SpaceEngineers.ObjectBuilders.dll")
)

$refArgs = $refs | ForEach-Object { "/reference:`"$_`"" }

Write-Host "Compiling SpaceEngineersMcpBridge.dll against $SEBin64 ..."
& $csc /nologo /target:library /optimize+ /platform:x64 /out:"$outDll" @refArgs @(Get-ChildItem (Join-Path $bpRoot "src\*.cs") | Select-Object -ExpandProperty FullName)
if ($LASTEXITCODE -ne 0) {
    throw "SpaceEngineersMcpBridge.dll compilation failed with exit code $LASTEXITCODE"
}

$launcherSrc = Join-Path $bpRoot "LauncherProgram.cs"
$manifestPath = Join-Path $bpRoot "app.manifest"
if (Test-Path $launcherSrc) {
    Write-Host "Compiling zero-Pulsar SpaceEngineersMcpLauncher.exe bootstrapper ..."
    $launcherArgs = @("/nologo", "/target:winexe", "/optimize+", "/platform:x64", "/out:`"$outLauncher`"")
    if (Test-Path $manifestPath) {
        $launcherArgs += "/win32manifest:`"$manifestPath`""
    }
    $launcherArgs += "`"$launcherSrc`""
    & $csc @launcherArgs
    if ($LASTEXITCODE -ne 0) {
        throw "SpaceEngineersMcpLauncher.exe compilation failed with exit code $LASTEXITCODE"
    }

    $seExeConfig = Join-Path $SEBin64 "SpaceEngineers.exe.config"
    if (Test-Path $seExeConfig) {
        Copy-Item -Force $seExeConfig "$outLauncher.config"
    }

    # Register Windows DirectX High-Performance discrete GPU preference for standard user (portable across Optimus/dual-GPU laptops & desktops, zero UAC!)
    try {
        $gpuReg = "HKCU:\Software\Microsoft\DirectX\UserGpuPreferences"
        if (-not (Test-Path $gpuReg)) { New-Item -Path $gpuReg -Force | Out-Null }
        Set-ItemProperty -Path $gpuReg -Name $outLauncher -Value "GpuPreference=2;" -ErrorAction SilentlyContinue
    } catch {}
}

[System.IO.File]::WriteAllText((Join-Path $outDir "steam_appid.txt"), "244850", [System.Text.Encoding]::ASCII)
Copy-Item -Force (Join-Path $projRoot "config.json") (Join-Path $outDir "config.json") -ErrorAction SilentlyContinue
Write-Host "SUCCESS: Built $outDll ($((Get-Item $outDll).Length) bytes) & $outLauncher"
