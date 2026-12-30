# Space Engineers 1 MCP Server — Quickstart & Usage Guide

## 1. Architecture Overview

This project combines:
1. **External Python FastMCP Server** (`mcp_server/server.py`) — Always available even when Space Engineers is closed. Indexes all 1,576+ blocks, components, and recipes from your local Steam installation, detects your **installed/owned DLCs**, builds & edits `.sbc` blueprints, runs multi-planet physics/conveyor/airtightness audits, and renders multi-angle & deck-slice schematic PNGs.
2. **In-Game C# Bridge Plugin** (`bridge_plugin/bin/Release/SpaceEngineersMcpBridge.dll`) — Compiled directly against your local Space Engineers 1 `.NET Framework 4.8` (`Bin64`) assemblies. Listens strictly on `127.0.0.1:18765` with Bearer token auth from `config.json` and marshals all live world queries, raycasts, Anti-Clang grid spawning/editing, subgrids, Cockpit toolbars, LCDs, Programmable Block scripts, and Survival Projectors onto the game simulation thread.

---

## 2. Launching Space Engineers with Live MCP Control

### Option A: Zero-Pulsar 1-Click Direct Launch (Recommended)
Double-click the Start Menu shortcut **"Launch Space Engineers 1 (with MCP Bridge)"** or run:
```bat
"%LOCALAPPDATA%\Space-Engineers-MCP\launch_se_with_mcp.bat"
```
This runs `SpaceEngineersMcpLauncher.exe`, a self-compiled `.NET Framework 4.8` in-process bootstrapper that sets `SteamAppId=244850`, creates an `AppDomain` rooted at your discovered `SpaceEngineers\Bin64` directory, registers `SpaceEngineersMcpBridge.dll` via `VRage.Plugins.MyPlugins.RegisterUserAssemblyFiles` (bypassing SE `v1.211`'s client `-plugin` CLI whitelist without modifying any Steam files or requiring Pulsar), and supports an optional `-loadworld "<save_folder>"` argument.

### Option B: Deploy to Pulsar Plugin Loader
If you install [Pulsar](https://github.com/SpaceGT/Pulsar), run:
```powershell
powershell -ExecutionPolicy Bypass -File .\install_to_pulsar.ps1
```
Then enable the local `SpaceEngineersMcpBridge` plugin in Pulsar.

---

## 3. Collaborative Co-Building & Survival Workflows

- **Point & Co-Build (`se_get_player_target`)**: Look at any block, wall, or terrain spot with your crosshair in-game and tell the AI: *"Extend the wall I'm looking at by 8 blocks"* or *"Fix the conveyor connection on the ship under my crosshair."*
- **Marker Sketching (`se_find_markers`)**: Place temporary colored blocks or named terminal blocks (`MARKER_...`) where you want turrets, thrusters, or rooms, and ask the AI to populate them.
- **Creative / Space Master Mode**: Instant live grid spawning (`se_create_grid`, `se_spawn_blueprint`), batch block building, smart rooms/airlocks/hulls, A\* conveyor auto-routing, wheel suspension + wheel attachment, Anti-Clang freeze staging (`se_begin_staging` / `se_commit_staging`), and 20-step `se_undo` / `se_redo`.
- **Survival Mode (`se_load_into_projector` + `se_calculate_bom`)**: Design and engineer any craft or base module, compute its exact Component / Ingot / Raw Ore Bill of Materials, and inject the blueprint straight into a live in-game **Projector** ready to weld!
- **Manual Character Building, Seated Cockpit Setup & Closed-Loop Verification (`se_character_place_block`, `se_character_build_blueprint`, `se_character_enter_cockpit`, `se_character_configure_cockpit`, `se_verify_build_progress`)**: Pilot your actual in-game astronaut character to fly around, start ground-locked ships on welded Landing Gear, place unwelded frames block-by-block in connected structural order, equip the hand welder, withdraw components from nearby cargo, weld every block to 100% integrity with sparks, climb inside the Cockpit to configure groups/LCDs/`1–9` hotbar controls, and verify completion block-by-block.
