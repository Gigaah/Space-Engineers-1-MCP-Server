# Changelog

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
