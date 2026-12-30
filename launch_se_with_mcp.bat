@echo off
setlocal
set "SE_BIN64=C:\Program Files (x86)\Steam\steamapps\common\SpaceEngineers\Bin64"
set "PLUGIN_DLL=%~dp0bridge_plugin\bin\Release\SpaceEngineersMcpBridge.dll"
set "SE_MCP_CONFIG=%~dp0config.json"

if not exist "%PLUGIN_DLL%" (
    echo [SpaceEngineersMCP] Compiling plugin DLL first...
    powershell -ExecutionPolicy Bypass -File "%~dp0build_plugin.ps1"
)

if not exist "%SE_BIN64%\SpaceEngineers.exe" (
    echo [ERROR] SpaceEngineers.exe not found at "%SE_BIN64%\SpaceEngineers.exe"
    pause
    exit /b 1
)

echo [SpaceEngineersMCP] Launching Space Engineers 1 with MCP Bridge Plugin...
echo   Bridge DLL : "%PLUGIN_DLL%"
echo   Config     : "%SE_MCP_CONFIG%"
pushd "%SE_BIN64%"
start "" "%SE_BIN64%\SpaceEngineers.exe" -plugin "%PLUGIN_DLL%"
popd
