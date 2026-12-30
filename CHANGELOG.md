# Changelog

## v1.2.0 (2026-12-30)
- **60 Hz Manual Character Control, Hand Tools & Survival Inventory (`CharacterController.cs`, `RpcServer.cs`)**:
  - Added multi-tick 60 Hz `IMultiTickJob` simulation-thread execution in `CommandDispatcher` so character flight, approach, head/crosshair aiming, unwelded frame placement, and live welder/grinder progression run smoothly across real game frames without blocking rendering or physics.
  - Added `se_get_character_state`, `se_character_control`, `se_character_equip`, and `se_manage_character_inventory` (including 250m nearby Survival cargo container component withdrawal and honoring `jetpack=False` upon arrival).
- **Manual Block-by-Block Construction, Hand-Welding, Grinding & Closed-Loop Verification (`manual_builder.py`, `CharacterController.cs`, `server.py`)**:
  - Added `se_character_place_block`, `se_character_weld_blocks` (including live Survival **Projector** block materialization & welding), and `se_character_grind_blocks`.
  - Added `plan_connected_build_order` (priority BFS guaranteeing face-adjacent structural connectivity while placing core/internal functional blocks ahead of enclosing exterior armor and thrusters) and `se_verify_build_progress` (exact per-block placement, orientation, 100% integrity, and missing-component audit against blueprints or block manifests).
  - Added `se_character_build_blueprint` with closed-loop post-batch verification and automatic self-healing repair passes.
  - Added pure-Survival ground-flush Landing Gear seed placement & magnetic auto-lock on 100% weld completion (`stabilize_during_build=False`), nearby-250m Survival cargo refill during welding, and strict `auto_stock_components=False` enforcement.
- **Survival Cockpit Boarding, Seated `G`-Menu Hotbar Setup, Pilot Controls & World Save (`CockpitPilotController.cs`, `SubgridAndTurnkey.cs`)**:
  - Added `se_character_enter_cockpit` (`action='enter'|'exit'|'inspect'`), `se_character_configure_cockpit` (enforcing seated pilot presence while configuring groups, flight flags, `K`-menu terminal blocks, LCDs, and `G`-menu hotbar slots `1..9` with live slot readback), `se_character_pilot_action` (hotbar slot `1..9` activation, ship switches, and 60 Hz flight inputs), and `se_save_world` (bringing total MCP tool count to **54 tools**).
  - Fixed live Block Group hotbar registration in `SubgridAndTurnkey.cs` via `MyCubeGrid.OnModifyGroupSuccess` + `MyToolbarItem.Update` so group hotbar icons render active immediately, preserved `se_begin_staging` locks across `se_undo` / `se_redo` in `GridBuilder.cs`, and normalized live-grid `center_of_mass_blocks` in `analyzer.py`.

## v1.1.0 (2026-12-29)
- **Zero-Pulsar `.NET 4.8` Native Plugin Bootstrapper (`SpaceEngineersMcpLauncher.exe`)**:
  - Restores 1-click zero-Pulsar plugin launching (`launch_se_with_mcp.bat`) on Space Engineers `v1.211+`, where `VRage.Plugins.MyPlugins.RegisterFromArgs(isDedicated: false)` ignores non-whitelisted `-plugin` CLI paths.
  - Uses an `AppDomain` rooted at the discovered `SpaceEngineers\Bin64` directory (`ApplicationBase = seBin64`, `ConfigurationFile = SpaceEngineers.exe.config`) so `MyShaderCompiler` resolves `..\Content\Shaders` portably without writing any files into Steam's installation directory.
  - Sets Win32 + managed `SteamAppId=244850` / `SteamGameId=244850` to prevent Steam relaunch argument stripping, embeds a Windows 10/11 `supportedOS` + `dpiAware` manifest, configures discrete GPU preference (`NvApi` + `HKCU\Software\Microsoft\DirectX\UserGpuPreferences`) for dual-GPU laptops/workstations, and adds an optional `-loadworld "<session_dir>"` flag.
- **In-Memory Live Grid SBC Export (`GridBuilder.ExportGridSbc`)**:
  - Replaced temp-file `MyObjectBuilderSerializer.SerializeXML` disk I/O (blocked by Keen's ModAPI path sandbox) with pure in-memory `XmlSerializer` over `MemoryStream`, enabling all hybrid smart builders, `se_fill_box`, `se_mirror_region`, `se_analyze_grid`, `se_calculate_bom`, `se_render_blueprint_preview`, and `se_save_blueprint` to operate directly on `live_grid` targets.
- **Toolbar NullReference Crash Sanitizer (`blueprint.py`, `GridBuilder.cs`, `SubgridAndTurnkey.cs`)**:
  - Emits initialized `<Toolbar>` elements in `.sbc` XML and sanitizes `MyObjectBuilder_Toolbar` fields across all `MyObjectBuilder_CubeBlock` subclasses (`EventController`, `TimerBlock`, `SensorBlock`, `ButtonPanel`, `TurretControlBlock`, `TargetDummyBlock`) prior to `RemapObjectBuilder` / `SetNewBlueprint`, preventing engine crashes during `se_spawn_blueprint` and `se_load_into_projector`.
- **Live Block Group, Undo/Redo, Projector & Programmable Block Fixes**:
  - Fixed live Block Group creation in `se_configure_terminal` via `MyCubeGrid.AddGroup(MyObjectBuilder_BlockGroup)` + `SafeGetGridObjectBuilder` so `GetObjectBuilder(true)` and `se_undo` / `se_redo` work cleanly after group edits.
  - Reworked `se_load_into_projector` to deserialize `.sbc` blueprints directly and invoke `MyProjectorBase.SetNewBlueprint` (auto-enabling the projector, supporting multi-subgrid blueprints, and eliminating in-game GUI error popups).
  - Updated `se_upload_pb_script` to auto-enable `SessionSettings.EnableIngameScripts` in Creative/Admin worlds where ingame scripts default to off.
  - Scaled `se_get_player_target` Large Grid raycast surface stepping to `0.25 * grid.GridSize`, allowed `se_get_dlc_and_mod_status` at the Main Menu before loading a world, normalized `MyObjectBuilder_Projector` catalog keys, fixed `ConfigureCockpitToolbar` `StringBuilder` JSON serialization, and fixed `FileNotFoundError` handling in `server.py`.

## v1.0.0 (2026-12-29)
- Initial release of Space Engineers 1 MCP Server (`space-engineers-mcp`) & `.NET Framework 4.8` C# In-Game Bridge (`SpaceEngineersMcpBridge.dll`).
- 41 MCP tools spanning live Creative & Survival Projector workflows, smart architectural/craft builders (`se_build_room`, `se_build_airlock`, `se_build_hull_shell`, 3D A\* `se_route_conveyor`, `se_setup_wheel_chassis`), turnkey subgrids/toolbars/LCDs/PB scripts, crosshair/marker co-design, automatic installed-DLC detection & Workshop mod sync, multi-planet TWR/flame/conveyor/Airtightness diagnostics, multi-view/slice schematic PNGs, and single-file SHA-256 verified Windows `.cmd` installer.
