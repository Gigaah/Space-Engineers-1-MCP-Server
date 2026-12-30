@echo off
title Space Engineers 1 MCP Server - Installer
setlocal EnableExtensions

set "SE_MCP_INSTALL_ROOT=%~dp0"
if "%SE_MCP_INSTALL_ROOT:~-1%"=="\" set "SE_MCP_INSTALL_ROOT=%SE_MCP_INSTALL_ROOT:~0,-1%"
set "SE_MCP_PS_SCRIPT=%SE_MCP_INSTALL_ROOT%\scripts\SmartInstaller.ps1"

if not exist "%SE_MCP_PS_SCRIPT%" (
    echo.
    echo [ERROR] Could not locate scripts\SmartInstaller.ps1 next to INSTALL.bat.
    echo         Make sure you extracted the entire package before running INSTALL.bat.
    echo.
    pause
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "try { Unblock-File -Path $env:SE_MCP_PS_SCRIPT -ErrorAction SilentlyContinue } catch {}; & $env:SE_MCP_PS_SCRIPT -SourceRoot $env:SE_MCP_INSTALL_ROOT; exit $LASTEXITCODE"
set "SE_MCP_EXIT=%ERRORLEVEL%"

echo.
if "%SE_MCP_EXIT%"=="0" (
    echo Installer finished successfully. Press any key to close this window...
) else (
    echo Installer exited with code %SE_MCP_EXIT%. Review messages above, then press any key to close...
)
pause >nul
exit /b %SE_MCP_EXIT%
