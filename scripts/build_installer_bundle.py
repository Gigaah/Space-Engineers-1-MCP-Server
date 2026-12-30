"""Build self-contained Windows 11/10 V1.0 single-file .cmd installer and SHA-256 notes into dist/.

Matches Do-more Designer MCP & C-more 6.8 EA9 MCP packaging conventions:
  1. dist/Space-Engineers-1-MCP-InstallerV1.0.cmd
     Single-file self-extracting Windows installer (pure ASCII + CRLF,
     SHA-256 verified embedded payload, launches scripts/SmartInstaller.ps1 directly).
  2. dist/Space-Engineers-1-MCP-InstallerV1.0-Revision-Notes--And-SHA256-Hashes.txt
     Complete revision notes history and SHA-256 hashes (pure ASCII + CRLF).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import textwrap
import zipfile
from pathlib import Path

RELEASE_VERSION = "V1.0"
PACKAGE_VERSION = "1.0.0"
PAYLOAD_BEGIN = ":::SE1_MCP_PAYLOAD_ZIP_BEGIN:::"
PAYLOAD_END = ":::SE1_MCP_PAYLOAD_ZIP_END:::"

SINGLE_FILE_FILENAME = f"Space-Engineers-1-MCP-Installer{RELEASE_VERSION}.cmd"
REVISION_NOTES_FILENAME = (
    f"Space-Engineers-1-MCP-Installer{RELEASE_VERSION}-Revision-Notes--And-SHA256-Hashes.txt"
)

CRLF_SUFFIXES = {".bat", ".cmd", ".ps1", ".txt"}

INCLUDE_FILES = [
    "INSTALL.bat",
    "START_HERE.txt",
    "README.md",
    "REVISION_NOTES.md",
    "CHANGELOG.md",
    "LICENSE",
    "pyproject.toml",
    "install_windows.ps1",
    "start_server.bat",
    "build_plugin.ps1",
    "install_to_pulsar.ps1",
    "launch_se_with_mcp.bat",
]

INCLUDE_DIRS = [
    "mcp_server",
    "bridge_plugin",
    "configs",
    "scripts",
    "tests",
    "docs",
]

EXCLUDED_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".git",
    "dist",
    "build",
    "renders",
    "bin",
    "obj",
}


def _should_exclude(rel_path: Path) -> bool:
    for part in rel_path.parts:
        if part in EXCLUDED_NAMES or part.endswith(".egg-info"):
            return True
    if rel_path.suffix in {".pyc", ".pyo", ".pdb"}:
        return True
    # Do not embed someone's personal auth_token config.json inside redistributable installer!
    if rel_path.name.lower() in {"config.json", ".dlc_cache.json", ".mod_blocks_cache.json"}:
        return True
    return False


def _normalize_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    if path.suffix.lower() in CRLF_SUFFIXES:
        text = raw.decode("utf-8-sig")
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
        return text.encode("utf-8")
    return raw


def _collect_release_files(repo_root: Path, wheels_dir: Path | None = None) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    for rel in INCLUDE_FILES:
        p = repo_root / rel
        if not p.is_file():
            raise FileNotFoundError(f"Required release file missing: {p}")
        files.append((p, rel))

    for dname in INCLUDE_DIRS:
        dpath = repo_root / dname
        if not dpath.is_dir():
            continue
        for child in sorted(dpath.rglob("*")):
            rel_child = child.relative_to(repo_root)
            if child.is_file() and not _should_exclude(rel_child):
                files.append((child, rel_child.as_posix()))

    if wheels_dir and wheels_dir.is_dir():
        for whl in sorted(wheels_dir.glob("*.whl")):
            files.append((whl, f"wheels/{whl.name}"))

    return files


def build_zip_payload_bytes(
    repo_root: Path,
    *,
    wheels_dir: Path | None = None,
) -> tuple[bytes, str, list[str]]:
    """Build deterministic in-memory ZIP payload."""
    entries = _collect_release_files(repo_root, wheels_dir=wheels_dir)
    archived_names: list[str] = []
    buf = io.BytesIO()

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for src_path, arcname in entries:
            data = _normalize_bytes(src_path)
            zi = zipfile.ZipInfo(arcname, date_time=(2026, 12, 29, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, data)
            archived_names.append(arcname)

    zip_bytes = buf.getvalue()
    sha256_hex = hashlib.sha256(zip_bytes).hexdigest()
    return zip_bytes, sha256_hex, archived_names


def build_single_file_cmd_from_bytes(
    zip_bytes: bytes,
    zip_sha256: str,
    output_cmd: Path,
) -> tuple[Path, str]:
    """Generate a single-file self-extracting Windows .cmd installer embedding zip_bytes."""
    actual_sha = hashlib.sha256(zip_bytes).hexdigest()
    if actual_sha != zip_sha256:
        raise ValueError(f"Payload SHA-256 mismatch: {actual_sha} != {zip_sha256}")

    b64_payload = base64.b64encode(zip_bytes).decode("ascii")
    wrapped_b64 = "\r\n".join(textwrap.wrap(b64_payload, 76))

    # Split marker strings inside PS command so exact markers appear ONLY once at the payload section
    ps_begin_expr = f"'{PAYLOAD_BEGIN[:15]}' + '{PAYLOAD_BEGIN[15:]}'"
    ps_end_expr = f"'{PAYLOAD_END[:15]}' + '{PAYLOAD_END[15:]}'"

    # Inline PowerShell 5.1 & 7+ extractor (also forwards optional CLI flags like -Unattended via SE_MCP_EXTRA_ARGS!)
    ps_extract_cmd = (
        "$ErrorActionPreference='Stop';"
        "Add-Type -AssemblyName System.IO.Compression.FileSystem;"
        "$self=$env:SE_MCP_SELF_FILE;"
        "$exp=$env:SE_MCP_EXPECTED_SHA256;"
        "$stage=Join-Path $env:TEMP ('SpaceEngineersMCP_Stage_' + $PID);"
        "[void](New-Item -ItemType Directory -Force -Path $stage);"
        "try{"
        f"Write-Host 'Extracting Space Engineers 1 MCP Installer ({RELEASE_VERSION})...' -ForegroundColor Cyan;"
        "$lines=[System.IO.File]::ReadAllLines($self);"
        "$in=$false;"
        "$sb=New-Object System.Text.StringBuilder;"
        f"$mBegin={ps_begin_expr};"
        f"$mEnd={ps_end_expr};"
        "foreach($l in $lines){"
        "if($l -eq $mBegin){$in=$true;continue}"
        "if($l -eq $mEnd){break}"
        "if($in){[void]$sb.Append($l)}"
        "}"
        "$bytes=[System.Convert]::FromBase64String($sb.ToString());"
        "$sha=[System.Security.Cryptography.SHA256]::Create();"
        "$hash=([System.BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-','').ToLower();"
        "$sha.Dispose();"
        "if($hash -ne $exp){throw ('Installer integrity check failed! Expected ' + $exp + ', got ' + $hash)}"
        "$zipPath=Join-Path $stage 'payload.zip';"
        "$srcDir=Join-Path $stage 'bundle';"
        "[System.IO.File]::WriteAllBytes($zipPath,$bytes);"
        "[System.IO.Compression.ZipFile]::ExtractToDirectory($zipPath,$srcDir);"
        "$installer=Join-Path $srcDir 'scripts\\SmartInstaller.ps1';"
        "try{Unblock-File -Path $installer -ErrorAction SilentlyContinue}catch{};"
        "if($env:SE_MCP_UNATTENDED -eq '1'){& $installer -SourceRoot $srcDir -Unattended}else{& $installer -SourceRoot $srcDir};"
        "exit $LASTEXITCODE"
        "}finally{"
        "Remove-Item -Path $stage -Recurse -Force -ErrorAction SilentlyContinue"
        "}"
    )

    header_lines = [
        "@echo off",
        f"title Space Engineers 1 MCP Server ^& In-Game Bridge - Installer {RELEASE_VERSION}",
        "setlocal EnableExtensions",
        'set "SE_MCP_SELF_FILE=%~f0"',
        f'set "SE_MCP_EXPECTED_SHA256={zip_sha256}"',
        'set "SE_MCP_UNATTENDED=0"',
        'if /I "%~1"=="-Unattended" set "SE_MCP_UNATTENDED=1"',
        'if /I "%~1"=="--unattended" set "SE_MCP_UNATTENDED=1"',
        "echo.",
        f"echo Space Engineers 1 MCP Server - Installer {RELEASE_VERSION}",
        "echo Verifying package SHA-256 integrity and starting installer...",
        "echo.",
        f'powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "{ps_extract_cmd}"',
        'set "SE_MCP_EXIT=%ERRORLEVEL%"',
        "echo.",
        'if "%SE_MCP_UNATTENDED%"=="1" exit /b %SE_MCP_EXIT%',
        'if "%SE_MCP_EXIT%"=="0" (',
        "    echo Installation finished. Press any key to close this window...",
        ") else (",
        "    echo Installer exited with code %SE_MCP_EXIT%. Review messages above, then press any key to close...",
        ")",
        "pause >nul",
        "exit /b %SE_MCP_EXIT%",
        "",
        PAYLOAD_BEGIN,
    ]

    full_text = "\r\n".join(header_lines) + "\r\n" + wrapped_b64 + "\r\n" + PAYLOAD_END + "\r\n"
    full_bytes = full_text.encode("ascii")
    output_cmd.parent.mkdir(parents=True, exist_ok=True)
    output_cmd.write_bytes(full_bytes)
    cmd_sha = hashlib.sha256(full_bytes).hexdigest()
    return output_cmd, cmd_sha


def format_revision_notes_and_hashes(
    *,
    cmd_sha256: str,
    cmd_size_bytes: int,
    payload_sha256: str,
    payload_size_bytes: int,
    bundled_file_count: int,
) -> str:
    lines = [
        "================================================================================",
        "SPACE ENGINEERS 1 MCP SERVER & IN-GAME BRIDGE PLUGIN (WINDOWS 11 / 10)",
        f"INSTALLER {RELEASE_VERSION} -- REVISION NOTES HISTORY & SHA-256 HASHES",
        "================================================================================",
        "Release Date      : 2026-12-29",
        f"Current Version   : {RELEASE_VERSION} (Package v{PACKAGE_VERSION} -- 41 Tools)",
        f"Installer File    : {SINGLE_FILE_FILENAME}",
        "Privilege Model   : Standard User (Medium Integrity / Zero UAC Elevation Required)",
        "Target Platform   : Windows 11 / 10 (64-bit) + Space Engineers 1 (.NET 4.8)",
        "Coexistence       : Installs to %LOCALAPPDATA%\\Space-Engineers-MCP as",
        "                    'space-engineers' (localhost bridge port 18765) alongside",
        "                    Do-more Designer BRX, C-more EA7, and C-more EA9 MCP servers",
        "================================================================================",
        "",
        f"CURRENT RELEASE ({RELEASE_VERSION}) SHA-256 CHECKSUMS",
        "----------------------------------------",
        f"{cmd_sha256}  {SINGLE_FILE_FILENAME}",
        f"  File Size                  : {cmd_size_bytes:,} bytes",
        f"  Embedded Payload SHA-256   : {payload_sha256}",
        f"  Embedded Payload Size      : {payload_size_bytes:,} bytes ({bundled_file_count} bundled files)",
        "",
        "Windows PowerShell Verification Command:",
        f"  Get-FileHash .\\{SINGLE_FILE_FILENAME} -Algorithm SHA256",
        "",
        "================================================================================",
        f"COMPLETE REVISION HISTORY ({RELEASE_VERSION})",
        "================================================================================",
        "",
        "--------------------------------------------------------------------------------",
        "VERSION 1.0 (2026-12-29) -- Initial Full-Stack Release (41 Tools Verified)",
        "--------------------------------------------------------------------------------",
        "File Names & SHA-256 Hashes:",
        f"  * {SINGLE_FILE_FILENAME} ({cmd_size_bytes:,} bytes)",
        f"      SHA-256          : {cmd_sha256}",
        f"      Embedded Payload : {payload_sha256}",
        f"  * {REVISION_NOTES_FILENAME}",
        "  * Standalone .zip    : Not generated (single-file .cmd embeds & verifies ZIP)",
        "",
        "Key Subsystems & Capabilities in V1.0 (41/41 MCP Tools Verified):",
        "  1. 6-Stage Guided Smart Installer (SmartInstaller.ps1 & Single-File .cmd):",
        "     - Verifies Windows 11/10 (64-bit), Space Engineers 1 Steam libraries",
        "       (Registry + libraryfolders.vdf), installed Steam DLCs, .NET Framework 4.8",
        "       runtime + csc.exe compiler, Visual C++ Runtime, genuine Python 3.10+",
        "       (rejecting WindowsApps Store stubs), and optional Pulsar Plugin Loader.",
        "     - Offers automatic download & installation of missing prerequisites via",
        "       winget or official HTTPS fallbacks (Microsoft, python.org, GitHub).",
        "     - Detects existing MCP installations & client config entries, cleanly stops",
        "       running se_mcp processes to prevent file locks, and supports in-place",
        "       Upgrade/Repair (preserving config.json auth_token) or Clean Reinstall.",
        "     - Compiles binary-matched SpaceEngineersMcpBridge.dll directly against the",
        "       host's SpaceEngineers\\Bin64 assemblies, safely merges Antigravity,",
        "       Claude Desktop, and Cursor MCP configs (UTF-8 no BOM + .bak backups),",
        "       creates Start Menu shortcuts, and runs a live 41-tool MCP stdio handshake",
        "       self-test scorecard.",
        "  2. Two-Tier Architecture (Always-On Python MCP + .NET 4.8 C# In-Game Bridge):",
        "     - External Python MCP server works offline even when Space Engineers is",
        "       closed (block catalog, DLC filter, .sbc blueprint design, physics/TWR/",
        "       conveyor/airtightness audits, BOM, and multi-view PNG schematics).",
        "     - Lightweight C# VRage.Plugins.IPlugin bridge listens strictly on",
        "       127.0.0.1:18765 with Bearer token authentication and marshals live world",
        "       mutations onto the simulation thread (Update() / InvokeOnGameThread).",
        "     - Supports both zero-install direct launching (launch_se_with_mcp.bat via",
        "       SpaceEngineers.exe -plugin) and Pulsar Plugin Loader deployment.",
        "  3. Installed-DLC Detection, SBC Block Catalog & Workshop Mod Sync:",
        "     - Indexes 1,576+ vanilla/DLC blocks, 33 components, 10 ore-to-ingot",
        "       refinery yields, gas properties, and MyTexts.resx English names.",
        "     - Automatically detects installed/owned Steam DLCs (via live MyAPIGateway",
        "       DLC cache, SpaceEngineers startup log Steamworks verification, and Steam",
        "       appmanifest_244850.acf) so unowned DLC blocks are filtered out by default.",
        "     - Syncs active Steam Workshop modded block definitions from any loaded",
        "       world via se_sync_world_definitions.",
        "  4. Creative & Survival Projector Building + Smart Domain Builders:",
        "     - Low-level validated tools: se_create_grid, se_spawn_blueprint,",
        "       se_place_blocks_batch (multi-cell collision guard), se_fill_box,",
        "       se_remove_blocks, se_paint_blocks, se_mirror_region (using SE's exact",
        "       MirroringBlock & MirroringX/Y/Z definitions), Anti-Clang freeze staging",
        "       (se_begin_staging / se_commit_staging), and 20-step se_undo / se_redo.",
        "     - Smart Domain Builders (work identically on offline blueprints AND live",
        "       in-game grids!): se_build_room, se_build_airlock, se_build_hull_shell,",
        "       3D A* se_route_conveyor pathfinder, and mirrored se_setup_wheel_chassis.",
        "     - Survival Workflow: se_calculate_bom (components -> ingots -> raw ores) &",
        "       se_load_into_projector (live IMyProjector injection + weld tracking).",
        "  5. Turnkey Subgrids, On-Board Automation, Co-Design & Engineering Analyzer:",
        "     - Turnkey readiness: se_attach_subgrid (wheels/rotors/hinges/pistons),",
        "       se_configure_terminal & Block Groups, se_configure_cockpit_toolbar",
        "       (slots 1..9), se_configure_lcd (text & TSS scripts), se_upload_pb_script.",
        "     - Collaborative Co-Design: se_get_player_target (crosshair block/face/cell",
        "       raycast), se_find_markers (player color/name anchors), se_scan_terrain.",
        "     - Deep Engineering Diagnostics (se_analyze_grid): Multi-planet 6-axis TWR",
        "       & max safe cargo payload (Space 0g, Moon 0.25g, Mars 0.9g, Earthlike 1g,",
        "       Alien 1.1g, Pertam 1.2g), thruster flame damage corridor collision audit,",
        "       electrical & H2 burn endurance, conveyor connected-components islands,",
        "       and 3D flood-fill airtightness room volume & leak breach locator.",
        "     - Visual Feedback: se_render_blueprint_preview (4-panel Top/Side/Front/",
        "       Isometric + 2D deck-slice PNGs) and non-intrusive se_capture_viewport.",
        "",
    ]
    return "\r\n".join(lines) + "\r\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build single-file Windows .cmd installer for Space Engineers 1 MCP.")
    parser.add_argument("--wheels-dir", default=None, help="Optional directory of .whl files for offline bundle")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    dist_dir = repo_root / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)

    wheels_path = Path(args.wheels_dir) if args.wheels_dir else None
    zip_bytes, payload_sha, archived = build_zip_payload_bytes(repo_root, wheels_dir=wheels_path)

    cmd_path = dist_dir / SINGLE_FILE_FILENAME
    _, cmd_sha = build_single_file_cmd_from_bytes(zip_bytes, payload_sha, cmd_path)

    notes_text = format_revision_notes_and_hashes(
        cmd_sha256=cmd_sha,
        cmd_size_bytes=cmd_path.stat().st_size,
        payload_sha256=payload_sha,
        payload_size_bytes=len(zip_bytes),
        bundled_file_count=len(archived),
    )
    notes_path = dist_dir / REVISION_NOTES_FILENAME
    notes_path.write_bytes(notes_text.encode("ascii"))

    print(f"Built single-file installer : {cmd_path} ({cmd_path.stat().st_size:,} bytes)")
    print(f"  Installer SHA-256         : {cmd_sha}")
    print(f"  Payload SHA-256           : {payload_sha} ({len(archived)} files)")
    print(f"Built revision & hash notes : {notes_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
