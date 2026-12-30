"""Build self-contained Windows 11/10 V1.2 single-file .cmd installer and SHA-256 notes into dist/.

Matches Do-more Designer MCP & C-more 6.8 EA9 MCP packaging conventions:
  1. dist/Space-Engineers-1-MCP-InstallerV1.2.cmd
     Single-file self-extracting Windows installer (pure ASCII + CRLF,
     SHA-256 verified embedded payload, launches scripts/SmartInstaller.ps1 directly).
  2. dist/Space-Engineers-1-MCP-InstallerV1.2-Revision-Notes--And-SHA256-Hashes.txt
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

RELEASE_VERSION = "V1.2"
PACKAGE_VERSION = "1.2.0"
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
            zi = zipfile.ZipInfo(arcname, date_time=(2026, 12, 30, 0, 0, 0))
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
        "Release Date      : 2026-12-30",
        f"Current Version   : {RELEASE_VERSION} (Package v{PACKAGE_VERSION} -- 54 Tools)",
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
        f"COMPLETE REVISION HISTORY (V1.0 -- {RELEASE_VERSION})",
        "================================================================================",
        "",
        "--------------------------------------------------------------------------------",
        "VERSION 1.2 (2026-12-30) -- Manual Character Building, Welding & Cockpit Hotbars",
        "--------------------------------------------------------------------------------",
        "File Names & SHA-256 Hashes:",
        f"  * {SINGLE_FILE_FILENAME} ({cmd_size_bytes:,} bytes)",
        f"      SHA-256          : {cmd_sha256}",
        f"      Embedded Payload : {payload_sha256}",
        f"  * {REVISION_NOTES_FILENAME}",
        "  * Standalone .zip    : Not generated (single-file .cmd embeds & verifies ZIP)",
        "",
        "What's New & Fixed in V1.2 (54/54 MCP Tools Verified Offline & Live In-Game):",
        "  1. 60 Hz Manual Character Piloting, Hand Tools & Survival Inventory:",
        "     - Multi-tick 60 Hz IMultiTickJob execution on the simulation thread for",
        "       smooth character flight/walk approach, exact head/crosshair pitch aiming,",
        "       unwelded frame placement, and live welder/grinder progression.",
        "     - Added se_get_character_state, se_character_control, se_character_equip,",
        "       and se_manage_character_inventory (including nearby 250m Survival cargo",
        "       container component withdrawal and explicit jetpack arrival state).",
        "  2. Survival Block-by-Block Construction, Hand-Welding & Closed-Loop Verification:",
        "     - Added se_character_place_block, se_character_weld_blocks (including live",
        "       Survival Projector block materialization & welding),",
        "       se_character_grind_blocks, se_verify_build_progress, and",
        "       se_character_build_blueprint (connected BFS build planner + automatic",
        "       self-healing repair passes).",
        "     - Added pure-Survival ground-flush Landing Gear seed placement & magnetic",
        "       auto-lock on 100% weld completion (stabilize_during_build=False),",
        "       nearby-250m cargo refill during welding, and strict auto_stock_components",
        "       enforcement.",
        "  3. Survival Cockpit Boarding, Seated G-Menu Hotbars, Pilot Actions & World Save:",
        "     - Added se_character_enter_cockpit (action='enter'|'exit'|'inspect'),",
        "       se_character_configure_cockpit (enforcing seated pilot presence while",
        "       configuring Block Groups, flight flags, K-menu terminal properties,",
        "       multi-panel LCDs, and G-menu hotbar slots 1..9 with live slot readback),",
        "       se_character_pilot_action (hotbar slot 1..9 triggers, ship switches, and",
        "       60 Hz flight inputs), and se_save_world.",
        "     - Fixed live Block Group hotbar registration via",
        "       MyCubeGrid.OnModifyGroupSuccess + MyToolbarItem.Update so group hotbar",
        "       icons render active immediately, preserved se_begin_staging locks across",
        "       se_undo / se_redo, and normalized live-grid center_of_mass_blocks.",
        "",
        "--------------------------------------------------------------------------------",
        "VERSION 1.1 (2026-12-29) -- Zero-Pulsar Bootstrapper & Live In-Game Engine Fixes",
        "--------------------------------------------------------------------------------",
        "File Names & SHA-256 Hashes (Historical V1.1):",
        "  * Space-Engineers-1-MCP-InstallerV1.1.cmd (176,412 bytes)",
        "      SHA-256          : 05f8e8adb7436daa8462647d0a4b95014fc326fd2a53f560ce7a4a8088069360",
        "      Embedded Payload : 3452ca9813d18eadc9ea8e44f0dc9b70301e4e0a29f7991efc61c19f1d2b23ef",
        "  * Space-Engineers-1-MCP-InstallerV1.1-Revision-Notes--And-SHA256-Hashes.txt",
        "  * Standalone .zip    : Not generated (single-file .cmd embeds & verifies ZIP)",
        "",
        "What's New & Fixed in V1.1 (41/41 MCP Tools Verified Offline & Live In-Game):",
        "  1. Zero-Pulsar .NET 4.8 AppDomain Plugin Bootstrapper (SpaceEngineersMcpLauncher.exe):",
        "     - Restores 1-click zero-Pulsar launching (launch_se_with_mcp.bat) on Space",
        "       Engineers v1.211+, where VRage.Plugins.MyPlugins.RegisterFromArgs enforces",
        "       a client-side SHA-256 whitelist on direct '-plugin' CLI paths.",
        "     - Sets Win32 SteamAppId=244850 / SteamGameId=244850 to prevent Steam",
        "       relaunch argument stripping, embeds a Windows 10/11 supportedOS +",
        "       dpiAware manifest, and configures discrete GPU preference (NvApi +",
        "       HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences) for dual-GPU laptops.",
        "     - Creates a child AppDomain rooted at the discovered SpaceEngineers\\Bin64",
        "       folder (ApplicationBase = seBin64, SpaceEngineers.exe.config) so",
        "       MyShaderCompiler resolves ..\\Content\\Shaders portably without writing",
        "       any files into Steam's installation directory, registers",
        "       SpaceEngineersMcpBridge.dll via MyPlugins.RegisterUserAssemblyFiles, and",
        "       supports an optional -loadworld \"<session_dir>\" CLI flag.",
        "  2. Pure In-Memory Live Grid SBC Serialization (GridBuilder.ExportGridSbc):",
        "     - Replaced temp-file MyObjectBuilderSerializer.SerializeXML disk writes",
        "       (blocked by Keen's ModAPI path sandbox) with in-memory XmlSerializer over",
        "       MemoryStream, enabling se_fill_box, se_mirror_region, se_build_room,",
        "       se_build_airlock, se_build_hull_shell, se_route_conveyor,",
        "       se_setup_wheel_chassis, se_analyze_grid, se_calculate_bom,",
        "       se_render_blueprint_preview, and se_save_blueprint on live_grid targets.",
        "  3. Toolbar NullReference Crash Sanitizer (blueprint.py & GridBuilder.cs):",
        "     - Emits initialized <Toolbar> elements in .sbc XML and sanitizes",
        "       MyObjectBuilder_Toolbar fields across all MyObjectBuilder_CubeBlock",
        "       subclasses (EventController, TimerBlock, SensorBlock, ButtonPanel,",
        "       TurretControlBlock, TargetDummyBlock) prior to RemapObjectBuilder and",
        "       SetNewBlueprint (fuzz-verified with 0 crashes across SE v1.211).",
        "  4. Live Block Group, Undo/Redo, Survival Projector & Programmable Block Fixes:",
        "     - Switched live Block Group creation in se_configure_terminal to",
        "       MyCubeGrid.AddGroup(MyObjectBuilder_BlockGroup) + SafeGetGridObjectBuilder",
        "       so GetObjectBuilder(true) and 20-step se_undo / se_redo work cleanly.",
        "     - Reworked se_load_into_projector to auto-enable the projector, deserialize",
        "       .sbc XML directly, and invoke MyProjectorBase.SetNewBlueprint (eliminating",
        "       in-game GUI error popups and supporting multi-subgrid projections).",
        "     - Updated se_upload_pb_script to auto-enable SessionSettings.EnableIngameScripts",
        "       in Creative/Admin worlds where ingame scripts default to false.",
        "     - Scaled se_get_player_target Large Grid surface stepping to 0.25*GridSize,",
        "       allowed se_get_dlc_and_mod_status at the Main Menu, normalized",
        "       MyObjectBuilder_Projector catalog keys, fixed ConfigureCockpitToolbar",
        "       StringBuilder JSON output, and fixed FileNotFoundError in server.py.",
        "",
        "--------------------------------------------------------------------------------",
        "VERSION 1.0 (2026-12-29) -- Initial Full-Stack Release (41 Tools)",
        "--------------------------------------------------------------------------------",
        "File Names & SHA-256 Hashes (Historical V1.0):",
        "  * Space-Engineers-1-MCP-InstallerV1.0.cmd (167,688 bytes)",
        "      SHA-256          : 1fa770231ff550ddf6cbe2689ff6f9d5983e4420ee35ed75c88e0fc1cd9fdae5",
        "      Embedded Payload : 7f69f70fe9b126444e2dad88a9793d60b063ca61df84f459e85ac2bd2e9e6496",
        "  * Space-Engineers-1-MCP-InstallerV1.0-Revision-Notes--And-SHA256-Hashes.txt",
        "",
        "Key Subsystems & Capabilities Introduced in V1.0:",
        "  1. 6-Stage Guided Smart Installer (SmartInstaller.ps1 & Single-File .cmd)",
        "  2. Two-Tier Architecture (Always-On Python MCP + .NET 4.8 C# In-Game Bridge)",
        "  3. Installed-DLC Detection, 1,576+ SBC Block Catalog & Workshop Mod Sync",
        "  4. Creative & Survival Projector Building + Smart Domain Builders",
        "  5. Turnkey Subgrids, On-Board Automation, Co-Design & Engineering Analyzer",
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

    # Remove superseded old-version installer artifacts in dist/
    for old_file in dist_dir.glob("Space-Engineers-1-MCP-Installer*"):
        if old_file.name not in {SINGLE_FILE_FILENAME, REVISION_NOTES_FILENAME}:
            old_file.unlink(missing_ok=True)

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
