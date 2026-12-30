# Space Engineers 1 MCP Server — Revision Notes

## Release `V1.1` (`v1.1.0` — 2026-12-29)

### Summary
Live-verified full-stack release (`41/41` MCP tools verified offline and live inside Space Engineers 1 `v1.211.019` on Windows 11), introducing a portable **Zero-Pulsar `.NET Framework 4.8` Bootstrapper (`SpaceEngineersMcpLauncher.exe`)** and 8 runtime engine fixes packaged into the self-extracting SHA-256 verified Windows 11 / 10 installer (`dist/Space-Engineers-1-MCP-InstallerV1.1.cmd`).

### What's New & Fixed in `V1.1`
1. **Zero-Pulsar `.NET 4.8` AppDomain Plugin Bootstrapper (`SpaceEngineersMcpLauncher.exe`)**:
   - Space Engineers `v1.211+` enforces a client-side SHA-256 whitelist in `VRage.Plugins.MyPlugins.RegisterFromArgs(isDedicated: false)`, causing direct `SpaceEngineers.exe -plugin ...` launches to ignore custom plugins when Pulsar is not installed.
   - `build_plugin.ps1` and `SmartInstaller.ps1` now compile `SpaceEngineersMcpLauncher.exe` (with an embedded Windows 10/11 `supportedOS` + `dpiAware` manifest and discrete GPU hints via `NvApi` + `HKCU\Software\Microsoft\DirectX\UserGpuPreferences`).
   - Sets Win32 `SteamAppId=244850` / `SteamGameId=244850`, creates an `AppDomain` rooted directly at the discovered `SpaceEngineers\Bin64` folder (`ApplicationBase = seBin64`, `ConfigurationFile = SpaceEngineers.exe.config`) so `MyShaderCompiler` resolves `..\Content\Shaders` without writing any files to the Steam installation folder, registers `SpaceEngineersMcpBridge.dll` via `MyPlugins.RegisterUserAssemblyFiles`, and supports an optional `-loadworld "<session_path>"` CLI flag.
2. **Pure In-Memory Live Grid SBC Serialization (`GridBuilder.ExportGridSbc`)**:
   - Replaced temp-file `MyObjectBuilderSerializer.SerializeXML` disk writes (rejected by Keen's ModAPI file path check) with in-memory `XmlSerializer(typeof(MyObjectBuilder_Definitions))` over `MemoryStream`, enabling `se_fill_box`, `se_mirror_region`, `se_build_room`, `se_build_airlock`, `se_build_hull_shell`, `se_route_conveyor`, `se_setup_wheel_chassis`, `se_analyze_grid`, `se_calculate_bom`, `se_render_blueprint_preview`, and `se_save_blueprint` on live in-game grids.
3. **Toolbar NullReference Crash Sanitizer (`blueprint.py`, `GridBuilder.cs`, `SubgridAndTurnkey.cs`)**:
   - Emits initialized `<Toolbar>` nodes in `.sbc` XML and sanitizes `MyObjectBuilder_Toolbar` fields across all `MyObjectBuilder_CubeBlock` subclasses (`EventController`, `TimerBlock`, `SensorBlock`, `ButtonPanel`, `TurretControlBlock`, `TargetDummyBlock`) before `RemapObjectBuilder` / `SetNewBlueprint` (fuzz-tested with `0` crashes across every block builder in SE `v1.211`).
4. **Live Block Group, Undo/Redo, Survival Projector & Programmable Block Hardening**:
   - Switched live Block Group creation in `se_configure_terminal` to `MyCubeGrid.AddGroup(MyObjectBuilder_BlockGroup)` + `SafeGetGridObjectBuilder` so `GetObjectBuilder(true)` and 20-step `se_undo` / `se_redo` succeed after creating groups.
   - Updated `se_load_into_projector` to auto-enable the projector, deserialize `.sbc` XML directly, and invoke `MyProjectorBase.SetNewBlueprint` (eliminating in-game `"Cannot find the blueprint file."` GUI error dialogs and supporting multi-subgrid projections).
   - Updated `se_upload_pb_script` to auto-enable `SessionSettings.EnableIngameScripts = true` in Creative/Admin sessions when disabled in world templates.
   - Scaled `se_get_player_target` surface stepping to `0.25 * grid.GridSize` for accurate Large Grid `adjacent_empty_cell` coordinates, enabled `se_get_dlc_and_mod_status` while at the Main Menu, normalized `MyObjectBuilder_Projector` catalog keys, fixed `ConfigureCockpitToolbar` `StringBuilder` JSON output, and fixed `FileNotFoundError` exceptions in `server.py`.

---

## Release `V1.0` (`v1.0.0` — 2026-12-29)

### Summary
Initial full-stack release of the **Space Engineers 1 MCP Server & `.NET Framework 4.8` In-Game Bridge Plugin** (`41` MCP tools), packaged with a self-extracting SHA-256 verified Windows 11 / 10 `.cmd` SmartInstaller.

### Core Architecture & Subsystems
1. **Two-Tier Architecture (Always-On Python MCP + In-Game `.NET 4.8` C# Bridge)**:
   - External Python MCP Server (`se_mcp`) runs continuously via `stdio` even when Space Engineers 1 is closed.
   - In-Game C# Bridge (`SpaceEngineersMcpBridge.dll`) implements `VRage.Plugins.IPlugin` on `.NET Framework 4.8` (`Bin64`), hosts a localhost-only `HttpListener` (`127.0.0.1:18765`) with Bearer token auth (`config.json`), and drains all engine commands safely on the simulation thread (`PluginMain.Update()`).
2. **Installed-DLC Detection, SBC Catalog & Live Workshop Mod Sync**:
   - Indexes `1,576+` vanilla/DLC block definitions, `33` components, `10` ore-to-ingot refinery yields, `GasProperties.sbc`, `Game\DLCs.sbc`, and `MyTexts.resx` English display names, with automatic installed-DLC filtering and `se_sync_world_definitions`.
3. **Creative & Survival Projector Workflows + Smart Domain Builders**:
   - Low-level primitives (`se_create_grid`, `se_create_blueprint`, `se_spawn_blueprint`, `se_place_blocks_batch`, `se_fill_box`, `se_remove_blocks`, `se_paint_blocks`, `se_mirror_region`), Anti-Clang staging (`se_begin_staging` / `se_commit_staging`), 20-step `se_undo` / `se_redo`, smart builders (`se_build_room`, `se_build_airlock`, `se_build_hull_shell`, 3D A\* `se_route_conveyor`, `se_setup_wheel_chassis`), and Survival `se_calculate_bom` + `se_load_into_projector`.
4. **Turnkey Subgrids, Cockpit Readiness, Co-Design & Engineering Diagnostics**:
   - `se_attach_subgrid`, `se_configure_terminal`, `se_configure_cockpit_toolbar`, `se_configure_lcd`, `se_upload_pb_script`, `se_get_player_target`, `se_find_markers`, `se_scan_terrain`, multi-planet `se_analyze_grid` (6-axis TWR, flame damage audit, power/H2 endurance, conveyor islands, 3D flood-fill airtightness & leak finder), `se_render_blueprint_preview`, and non-intrusive `se_capture_viewport`.
5. **6-Stage Guided SmartInstaller**:
   - Checks OS, Space Engineers 1 Steam libraries & DLCs, `.NET 4.8` + `csc.exe`, VC++ Runtime, Python 3.10+, and optional Pulsar loader; supports Upgrade/Repair or Clean Reinstall; compiles binary-matched C# assemblies; safely merges Antigravity/Claude/Cursor MCP configs; and executes a live 41-tool stdio handshake scorecard.
