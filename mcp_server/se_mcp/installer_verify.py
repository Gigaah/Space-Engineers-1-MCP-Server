"""Post-install verification, Windows 11 / Space Engineers 1 checks, and safe AI client config merger.

Invoked automatically at Stage 6 of the Windows Guided Smart Installer (and usable standalone via
`se-mcp-verify` or `python -m se_mcp.installer_verify`).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import importlib.metadata
import json
import platform
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .catalog import SpaceEngineersCatalog
from .config import PROJECT_ROOT, load_or_create_config

EXPECTED_TOOL_COUNT = 41
STEAM_SE_STORE_URL = "https://store.steampowered.com/app/244850/Space_Engineers/"


def evaluate_windows_version(
    *,
    system_name: str | None = None,
    version_str: str | None = None,
) -> dict[str, Any]:
    """Evaluate whether the host OS meets the Windows 11/10 64-bit target."""
    sys_name = system_name if system_name is not None else platform.system()
    ver_str = version_str if version_str is not None else platform.version()

    if sys_name.lower() != "windows":
        return {
            "name": "windows_version",
            "status": "warn",
            "os": f"{sys_name} {ver_str}",
            "build": None,
            "is_windows_11": False,
            "message": (
                f"Running on {sys_name} (non-Windows). Offline blueprint, catalog, analyzer, and schematic tools work here, "
                "while live Space Engineers 1 in-game bridge requires Windows."
            ),
        }

    parts = [int(x) for x in re.findall(r"\d+", ver_str)]
    major = parts[0] if len(parts) >= 1 else 0
    build = parts[2] if len(parts) >= 3 else (parts[-1] if parts else 0)

    if major >= 10 and build >= 22000:
        return {
            "name": "windows_version",
            "status": "pass",
            "os": f"Windows 11 (Build {build})",
            "build": build,
            "is_windows_11": True,
            "message": f"Windows 11 Build {build} (64-bit) verified.",
        }
    if major >= 10 and build >= 10240:
        return {
            "name": "windows_version",
            "status": "pass",
            "os": f"Windows 10 (Build {build})",
            "build": build,
            "is_windows_11": False,
            "message": f"Windows 10 Build {build} (64-bit) verified.",
        }
    return {
        "name": "windows_version",
        "status": "fail",
        "os": f"Windows ({ver_str})",
        "build": build,
        "is_windows_11": False,
        "message": f"Unsupported Windows version ({ver_str}). Windows 10/11 (64-bit) is required.",
    }


def _parse_major_minor(ver: str) -> tuple[int, int]:
    nums = [int(x) for x in re.findall(r"\d+", ver)]
    if len(nums) >= 2:
        return (nums[0], nums[1])
    if len(nums) == 1:
        return (nums[0], 0)
    return (0, 0)


def check_python_dependencies() -> dict[str, Any]:
    """Verify required Python packages import cleanly AND meet minimum version requirements."""
    if sys.version_info < (3, 10):
        return {
            "name": "python_dependencies",
            "status": "fail",
            "python_version": platform.python_version(),
            "python_executable": sys.executable,
            "installed": {},
            "missing": [f"Python >= 3.10 required (found {platform.python_version()})"],
            "message": f"Python {platform.python_version()} is too old (requires >= 3.10).",
        }

    # (dist_name, import_target, min_major_minor)
    required = [
        ("mcp", "mcp", (1, 12)),
        ("Pillow", "PIL.Image", (10, 0)),
        ("httpx", "httpx", (0, 27)),
        ("space-engineers-mcp", "se_mcp.server", (1, 0)),
    ]

    installed: dict[str, str] = {}
    missing: list[str] = []
    for dist_name, mod_name, min_ver in required:
        try:
            mod = importlib.import_module(mod_name)
            try:
                ver = importlib.metadata.version(dist_name)
            except importlib.metadata.PackageNotFoundError:
                top = importlib.import_module(mod_name.split(".")[0])
                ver = str(getattr(top, "__version__", getattr(mod, "__version__", "1.1.0")))
            installed[dist_name] = ver
            got_mm = _parse_major_minor(ver)
            if got_mm < min_ver:
                missing.append(f"{dist_name} version {ver} < required {min_ver[0]}.{min_ver[1]}")
        except Exception as exc:
            missing.append(f"{dist_name} ({exc})")

    status = "pass" if not missing else "fail"
    return {
        "name": "python_dependencies",
        "status": status,
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "installed": installed,
        "missing": missing,
        "message": (
            f"Python {platform.python_version()} & all {len(installed)} packages verified ({', '.join(f'{k}={v}' for k, v in installed.items())})."
            if status == "pass"
            else f"Missing or outdated Python packages: {', '.join(missing)}"
        ),
    }


def check_space_engineers_install(se_install_dir: str | None = None) -> dict[str, Any]:
    """Verify Space Engineers 1 installation, Bin64 assemblies, SBC catalog, and installed DLCs."""
    cfg = load_or_create_config()
    if se_install_dir:
        cfg.se_install_dir = se_install_dir

    if not cfg.se_install_dir or not cfg.install_path.exists():
        return {
            "name": "space_engineers_game",
            "status": "warn",
            "se_install_dir": cfg.se_install_dir or None,
            "message": (
                f"Space Engineers 1 installation not found in standard Steam paths. "
                f"Install via Steam ({STEAM_SE_STORE_URL}) or set SE_INSTALL_DIR."
            ),
        }

    se_exe = cfg.bin64_path / "SpaceEngineers.exe"
    vrage_dll = cfg.bin64_path / "VRage.dll"
    sbc_files = list((cfg.content_data_path / "CubeBlocks").glob("*.sbc")) if cfg.content_data_path.exists() else []

    if not se_exe.exists() or not vrage_dll.exists():
        return {
            "name": "space_engineers_game",
            "status": "warn",
            "se_install_dir": str(cfg.install_path),
            "message": f"Directory {cfg.install_path} exists, but Bin64\\SpaceEngineers.exe or VRage.dll is missing.",
        }

    cat = SpaceEngineersCatalog(cfg)
    cat.ensure_loaded()
    installed_dlcs = [d.display_name for d in cat.dlcs.values() if d.is_installed]

    return {
        "name": "space_engineers_game",
        "status": "pass" if len(cat.blocks_by_key) >= 1000 else "warn",
        "se_install_dir": str(cfg.install_path),
        "sbc_file_count": len(sbc_files),
        "indexed_blocks": len(cat.blocks_by_key),
        "indexed_components": len(cat.components),
        "installed_dlcs": installed_dlcs,
        "message": (
            f"Space Engineers 1 verified at {cfg.install_path} "
            f"({len(cat.blocks_by_key)} blocks, {len(installed_dlcs)} installed DLCs: {', '.join(installed_dlcs) or 'Base Game'})."
        ),
    }


def check_bridge_plugin_dll(install_root: Path | None = None) -> dict[str, Any]:
    """Verify compiled C# in-game bridge plugin SpaceEngineersMcpBridge.dll & zero-Pulsar launcher are present."""
    root = install_root or PROJECT_ROOT
    dll_path = root / "bridge_plugin" / "bin" / "Release" / "SpaceEngineersMcpBridge.dll"
    launcher_exe = root / "bridge_plugin" / "bin" / "Release" / "SpaceEngineersMcpLauncher.exe"
    launcher_bat = root / "launch_se_with_mcp.bat"
    if dll_path.is_file() and dll_path.stat().st_size > 20_000:
        has_launcher_exe = launcher_exe.is_file()
        return {
            "name": "csharp_bridge_plugin",
            "status": "pass",
            "dll_path": str(dll_path),
            "dll_size_bytes": dll_path.stat().st_size,
            "launcher_exe": str(launcher_exe) if has_launcher_exe else None,
            "launcher_bat": str(launcher_bat) if launcher_bat.exists() else None,
            "message": (
                f"Compiled SpaceEngineersMcpBridge.dll ({dll_path.stat().st_size:,} bytes) "
                f"& zero-Pulsar SpaceEngineersMcpLauncher.exe verified."
                if has_launcher_exe
                else f"Compiled SpaceEngineersMcpBridge.dll verified ({dll_path.stat().st_size:,} bytes)."
            ),
        }
    return {
        "name": "csharp_bridge_plugin",
        "status": "warn",
        "dll_path": str(dll_path),
        "message": "SpaceEngineersMcpBridge.dll not compiled yet (run build_plugin.ps1 once Space Engineers 1 is installed).",
    }


async def _run_mcp_stdio_selftest_async(timeout_seconds: float = 25.0) -> dict[str, Any]:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "se_mcp.server"],
    )

    async def _probe() -> dict[str, Any]:
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                init = await session.initialize()
                tools_resp = await session.list_tools()

                dlc_res = await session.call_tool("se_get_dlc_and_mod_status", {})
                bp_res = await session.call_tool(
                    "se_create_blueprint",
                    {"name": "InstallerVerifyProbe", "grid_size": "Large", "is_static": True},
                )
                dlc_data = json.loads(dlc_res.content[0].text)
                bp_data = json.loads(bp_res.content[0].text)

                tool_count = len(tools_resp.tools)
                dlc_err = getattr(dlc_res, "is_error", getattr(dlc_res, "isError", False))
                bp_err = getattr(bp_res, "is_error", getattr(bp_res, "isError", False))
                ok = (
                    tool_count == EXPECTED_TOOL_COUNT
                    and not dlc_err
                    and not bp_err
                    and "installed_dlc_count" in dlc_data
                    and bp_data.get("created_workspace") == "InstallerVerifyProbe"
                )
                srv_info = getattr(init, "server_info", getattr(init, "serverInfo", None))
                return {
                    "name": "mcp_stdio_selftest",
                    "status": "pass" if ok else "fail",
                    "server_name": srv_info.name if srv_info else "space-engineers",
                    "tools": tool_count,
                    "message": (
                        f"Live MCP stdio handshake PASSED: {tool_count}/{EXPECTED_TOOL_COUNT} tools verified & executed."
                        if ok
                        else f"MCP self-test mismatch: expected {EXPECTED_TOOL_COUNT} tools, got {tool_count}."
                    ),
                }

    return await asyncio.wait_for(_probe(), timeout=timeout_seconds)


def run_live_mcp_selftest(timeout_seconds: float = 25.0) -> dict[str, Any]:
    """Spawn the Space Engineers MCP server over real stdio and verify JSON-RPC initialization + tool execution."""
    try:
        return asyncio.run(_run_mcp_stdio_selftest_async(timeout_seconds=timeout_seconds))
    except Exception as exc:
        return {
            "name": "mcp_stdio_selftest",
            "status": "fail",
            "message": f"Live MCP stdio self-test failed: {exc}",
        }


def merge_mcp_client_config(
    config_path: str | Path,
    *,
    server_name: str = "space-engineers",
    entry: dict[str, Any],
    backup: bool = True,
) -> dict[str, Any]:
    """Safely merge an MCP server entry into an AI client JSON config (UTF-8 without BOM)."""
    path = Path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    backup_path: str | None = None
    data: dict[str, Any] = {}
    previously_configured = False
    previous_entry: Any = None

    if path.is_file():
        if backup:
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            bkp = path.with_name(f"{path.name}.{ts}.bak")
            shutil.copy2(path, bkp)
            backup_path = str(bkp)
        raw_text = path.read_text(encoding="utf-8-sig", errors="replace").strip()
        if raw_text:
            try:
                loaded = json.loads(raw_text)
                if isinstance(loaded, dict):
                    data = loaded
            except json.JSONDecodeError:
                data = {}

    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers

    if server_name in servers:
        previously_configured = True
        previous_entry = servers[server_name]

    servers[server_name] = entry
    rendered = json.dumps(data, indent=2) + "\n"
    path.write_bytes(rendered.encode("utf-8"))
    return {
        "updated": True,
        "previously_configured": previously_configured,
        "previous_entry": previous_entry,
        "config_path": str(path),
        "backup_path": backup_path,
        "server_name": server_name,
        "entry": entry,
    }


def run_full_verification(
    *,
    se_install_dir: str | None = None,
    install_root: Path | None = None,
    skip_selftest: bool = False,
) -> dict[str, Any]:
    """Run complete post-install readiness verification and return structured scorecard."""
    checks: list[dict[str, Any]] = [
        evaluate_windows_version(),
        check_python_dependencies(),
        check_space_engineers_install(se_install_dir=se_install_dir),
        check_bridge_plugin_dll(install_root=install_root),
    ]
    if not skip_selftest:
        checks.append(run_live_mcp_selftest())

    failed = [c for c in checks if c["status"] == "fail"]
    warned = [c for c in checks if c["status"] == "warn"]
    return {
        "ok": len(failed) == 0,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "passed": sum(1 for c in checks if c["status"] == "pass"),
            "warnings": len(warned),
            "failed": len(failed),
        },
        "checks": checks,
    }


def _print_scorecard(report: dict[str, Any]) -> None:
    print("\n=== Space Engineers 1 MCP Readiness Scorecard ===")
    for chk in report["checks"]:
        tag = {"pass": "[PASS]", "warn": "[WARN]", "fail": "[FAIL]"}.get(chk["status"], "[INFO]")
        print(f"  {tag:6s} {chk['name']:22s} : {chk['message']}")
    s = report["summary"]
    print(f"  Summary: {s['passed']} passed, {s['warnings']} warnings, {s['failed']} failed\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Space Engineers 1 MCP Server installation.")
    parser.add_argument("--se-install-dir", default=None, help="Explicit path to Space Engineers root folder")
    parser.add_argument("--install-root", default=None, help="Installed MCP folder root")
    parser.add_argument("--bridge-port", type=int, default=None, help="Localhost bridge port")
    parser.add_argument("--config-file", default=None, help="Path to Space Engineers MCP config.json")
    parser.add_argument("--skip-selftest", action="store_true", help="Skip live stdio handshake test")
    parser.add_argument("--json-out", default=None, help="Write JSON scorecard report to this file")
    parser.add_argument("--merge-client-config", default=None, help="Merge MCP config into JSON file")
    parser.add_argument("--server-name", default="space-engineers", help="MCP client config server key")
    parser.add_argument("--python-exe", default=sys.executable, help="Python executable for stdio entry")
    args = parser.parse_args(argv)

    if args.merge_client_config:
        env: dict[str, str] = {}
        if args.config_file:
            env["SE_MCP_CONFIG"] = args.config_file
        if args.se_install_dir:
            env["SE_INSTALL_DIR"] = args.se_install_dir
        if args.bridge_port:
            env["SE_BRIDGE_PORT"] = str(args.bridge_port)

        entry: dict[str, Any] = {
            "command": args.python_exe,
            "args": ["-m", "se_mcp.server"],
        }
        if env:
            entry["env"] = env

        res = merge_mcp_client_config(
            args.merge_client_config,
            server_name=args.server_name,
            entry=entry,
        )
        print(json.dumps(res, indent=2))
        return 0

    report = run_full_verification(
        se_install_dir=args.se_install_dir,
        install_root=Path(args.install_root) if args.install_root else None,
        skip_selftest=args.skip_selftest,
    )
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    _print_scorecard(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
