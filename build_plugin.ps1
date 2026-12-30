param(
    [string]$SEBin64 = "C:\Program Files (x86)\Steam\steamapps\common\SpaceEngineers\Bin64"
)

$ErrorActionPreference = "Stop"
$projRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$outDir = Join-Path $projRoot "bridge_plugin\bin\Release"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$outDll = Join-Path $outDir "SpaceEngineersMcpBridge.dll"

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
$srcFiles = Get-ChildItem (Join-Path $projRoot "bridge_plugin\src\*.cs") | ForEach-Object { "`"$($_.FullName)`"" }

Write-Host "Compiling SpaceEngineersMcpBridge.dll against $SEBin64 ..."
& $csc /nologo /target:library /optimize+ /platform:x64 /out:"$outDll" @refArgs @(Get-ChildItem (Join-Path $projRoot "bridge_plugin\src\*.cs") | Select-Object -ExpandProperty FullName)
if ($LASTEXITCODE -ne 0) {
    throw "Compilation failed with exit code $LASTEXITCODE"
}

Copy-Item -Force (Join-Path $projRoot "config.json") (Join-Path $outDir "config.json") -ErrorAction SilentlyContinue
Write-Host "SUCCESS: Built $outDll ($((Get-Item $outDll).Length) bytes)"
