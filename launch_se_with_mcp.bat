@echo off
setlocal
set "SE_BIN64=C:\Program Files (x86)\Steam\steamapps\common\SpaceEngineers\Bin64"
set "PLUGIN_DLL=%~dp0bridge_plugin\bin\Release\SpaceEngineersMcpBridge.dll"
set "LAUNCHER_EXE=%~dp0bridge_plugin\bin\Release\SpaceEngineersMcpLauncher.exe"
set "SE_MCP_CONFIG=%~dp0config.json"
set "SteamAppId=244850"
set "SteamGameId=244850"

if not exist "%PLUGIN_DLL%" (
    echo [SpaceEngineersMCP] Compiling plugin DLL and bootstrapper...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_plugin.ps1" -SEBin64 "%SE_BIN64%"
)
if not exist "%LAUNCHER_EXE%" (
    echo [SpaceEngineersMCP] Compiling zero-Pulsar launcher bootstrapper...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_plugin.ps1" -SEBin64 "%SE_BIN64%"
)

if not exist "%SE_BIN64%\SpaceEngineers.exe" (
    echo [ERROR] SpaceEngineers.exe not found at "%SE_BIN64%\SpaceEngineers.exe"
    pause
    exit /b 1
)

echo [SpaceEngineersMCP] Launching Space Engineers 1 with MCP Bridge Plugin (port 18765)...
pushd "%SE_BIN64%"
start "" "%LAUNCHER_EXE%" -sebin64 "%SE_BIN64%" -plugin "%PLUGIN_DLL%" %*
popd
