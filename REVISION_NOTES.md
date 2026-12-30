# Space Engineers 1 MCP Server — Revision Notes

## Release `V1.0` (`v1.0.0` — 2026-12-29)

### Summary
Initial full-stack release of the **Space Engineers 1 MCP Server & `.NET Framework 4.8` In-Game Bridge Plugin** (`41` verified MCP tools), packaged with a self-extracting SHA-256 verified Windows 11 / 10 `.cmd` SmartInstaller (`dist/Space-Engineers-1-MCP-InstallerV1.0.cmd`).

---

### 1. Two-Tier Architecture (Always-On Python MCP + In-Game `.NET 4.8` C# Bridge)
- **External Python MCP Server (`se_mcp`)**: Runs continuously via `stdio` (managed automatically by Antigravity, Claude Desktop, or Cursor) even when Space Engineers 1 is closed, enabling offline block search, installed-DLC filtering, `.sbc` blueprint authoring, engineering simulations, Bill of Materials (BOM) calculations, and multi-angle schematic PNG rendering.
- **In-Game C# Bridge (`SpaceEngineersMcpBridge.dll`)**: Implements Keen's native `VRage.Plugins.IPlugin` targeting `.NET Framework 4.8` (`Bin64`), hosts a localhost-only `HttpListener` (`127.0.0.1:18765`) secured with an auto-generated Bearer token (`config.json`), and drains all engine commands safely on the simulation thread (`PluginMain.Update()`).
- **Flexible Game Launching**: Supports both zero-extra-install direct launching (`launch_se_with_mcp.bat` via `SpaceEngineers.exe -plugin`) and **Pulsar Plugin Loader** deployment (`install_to_pulsar.ps1`).

### 2. Installed-DLC Detection, SBC Catalog & Live Workshop Mod Sync
- Parses all `Content\Data\CubeBlocks\*.sbc` files (`1,576+` block definitions), `Components.sbc` (`33` components), `Blueprints.sbc` (component crafting recipes & `10` ore-to-ingot refinery yields), `GasProperties.sbc` (`Hydrogen` energy density `0.001556 MWh/L`), `Game\DLCs.sbc`, and `Localization\MyTexts.resx` English display names.
- **Installed-DLC Guard**: Automatically detects which Steam DLCs are installed/owned on the host PC (combining live `MyAPIGateway.DLC.HasDLC` cache, `SpaceEngineers*.log` Steamworks verification output, and Steam `appmanifest_244850.acf`) so unowned DLC blocks are filtered out by default unless `allow_unowned_dlc=True` / `only_owned_dlc=False` is specified.
- **Steam Workshop Mod Sync (`se_sync_world_definitions`)**: Extracts active modded `MyCubeBlockDefinition` entries directly from `MyDefinitionManager.Static` in any loaded world and caches them into the MCP catalog.

### 3. Creative & Survival Projector Workflows + Smart Domain Builders
- **Validated Low-Level Building**: `se_create_grid`, `se_create_blueprint`, `se_spawn_blueprint`, `se_place_blocks_batch` (with multi-cell rotated footprint collision detection), `se_fill_box` (`solid`/`hollow`/`frame`), `se_remove_blocks`, `se_paint_blocks` (HSV color + armor skin), and `se_mirror_region` (using Space Engineers' `<MirroringBlock>` and `<MirroringX/Y/Z>` symmetry definitions).
- **Anti-Clang Staging & Multi-Step Undo/Redo**: `se_begin_staging` / `se_commit_staging` temporarily freezes dynamic grids during structural edits; spawns pre-charge batteries, fill gas tanks, nudge clear of voxel terrain, and enable inertial dampeners in Creative; `se_undo` / `se_redo` maintains a 20-step per-grid snapshot stack.
- **Smart Domain Builders (Unified Offline Blueprint & Live Grid Execution)**:
  - `se_build_room`: Pressurized room shells with optional windows, slide doors, interior ceiling lights, and `AirVentFull`.
  - `se_build_airlock`: 3x3x4 2-door depressurizing airlocks with inner/outer slide doors, `AirVentFull`, status light, and `EventController`.
  - `se_build_hull_shell`: Tapered and beveled armor hulls and rover bodies.
  - `se_route_conveyor`: 3D **A\* pathfinder** routing straight conveyor tubes and junctions around existing blocks between functional ports.
  - `se_setup_wheel_chassis`: Mirrored Left/Right `MotorSuspension` placement + attached `RealWheel` subgrids tuned for local planetary gravity.
- **Survival Mode Integration**: `se_calculate_bom` (exact components, mass/volume, assembler craft time, refined ingots, and raw ores) and `se_load_into_projector` (live `IMyProjector.LoadBlueprint` injection + remaining unwelded block tracking).

### 4. Turnkey Subgrids, Cockpit Readiness, Co-Design & Engineering Diagnostics
- **Turnkey Craft & Stations**: `se_attach_subgrid` (wheels, rotors, hinges, pistons), `se_configure_terminal` (names, `CustomData`, terminal properties, actions, and `MyBlockGroup` creation), `se_configure_cockpit_toolbar` (toolbar slots `1–9` across pages), `se_configure_lcd` (custom text & built-in TSS apps), and `se_upload_pb_script` (C# Programmable Block compilation & execution).
- **Collaborative Co-Design**: `se_get_player_target` (crosshair raycast returning exact hit grid, block, cell, hit face normal, and adjacent placement cell), `se_find_markers` (player color/name anchors), and `se_scan_terrain` (2D terrain elevation & slope angle grid).
- **Engineering Analyzer (`se_analyze_grid`)**:
  - Dry & cargo-loaded mass, PCU, Center of Mass `[x, y, z]`, and gyro torque authority.
  - Multi-planet 6-axis Thrust-to-Weight Ratio (TWR) & max safe cargo payload across `Space (0g)`, `Moon (0.25g)`, `Mars (0.9g)`, `Earthlike (1.0g)`, `Alien (1.1g)`, and `Pertam (1.2g)` using exact planetary/atmospheric thruster influence curves.
  - **Thruster Flame Damage Audit**: Checks exhaust corridors along every thruster nozzle (`Forward`) for self-damaging block collisions.
  - **Power & Gas Endurance**: Peak vs available MW (Batteries, Reactors, H2 Engines, Solar/Wind), battery runtime, and Hydrogen tank full-burn flight endurance.
  - **Conveyor Network Graph**: Connected-components BFS flagging disconnected cargo/fuel/turret islands.
  - **3D Flood-Fill Airtightness & Leak Locator**: Identifies sealed interior rooms, volumes ($m^3$), serving `AirVent`s, and traces leaking vents to exact hull breach `[x, y, z]` coordinates.
- **Visual Schematics & Non-Intrusive Viewport**: `se_render_blueprint_preview` (4-panel Top/Side/Front/Isometric + 2D deck-slice PNGs via Pillow) and `se_capture_viewport` (silent live screenshot that never moves the player's camera unless already in Spectator mode with `allow_spectator_move=True`).

### 5. 6-Stage Guided SmartInstaller (`V1.0`)
- Single-file self-extracting `dist/Space-Engineers-1-MCP-InstallerV1.0.cmd` verifies embedded payload SHA-256 integrity before launching `scripts/SmartInstaller.ps1`.
- Checks OS, Space Engineers 1 Steam install & DLCs, `.NET Framework 4.8` + `csc.exe`, Visual C++ Runtime, genuine Python 3.10+, and optional Pulsar Plugin Loader, with optional automated installation of missing dependencies.
- Handles pre-existing installations cleanly (stopping active `se_mcp` processes, preserving `config.json` auth tokens on in-place Upgrade/Repair, or performing a Clean Reinstall) and runs a live 41-tool stdio handshake scorecard.
