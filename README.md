# Space Engineers 1 MCP Server & In-Game Bridge

Production Windows 11 / 10 **Model Context Protocol (MCP)** server (`v1.2.0` — **54 tools**) and **`.NET Framework 4.8` C# In-Game Bridge Plugin & Zero-Pulsar Bootstrapper** (`SpaceEngineersMcpBridge.dll` + `SpaceEngineersMcpLauncher.exe`) for designing, analyzing, manually piloting your in-game astronaut character to build, weld & configure cockpit hotbars block-by-block, and constructing bases, wheeled land craft, spacecraft, and multi-subgrid mechanisms live inside **Space Engineers 1** in **Google Antigravity**, Claude Desktop, and Cursor.

Coexists cleanly alongside **`domore-designer-brx`**, **`cmore-programmer`** (EA7), and **`cmore-ea9-programmer`** (EA9) using dedicated install directory `%LOCALAPPDATA%\Space-Engineers-MCP`, MCP server key `space-engineers`, and localhost bridge port `18765`.

---

## One-Click Windows 11 / 10 Installation (`V1.2`)

Double-click the single-file self-extracting installer in [`dist/`](dist/) (runs as a standard Windows user — **zero UAC elevation required**):

- **Installer:** [`dist/Space-Engineers-1-MCP-InstallerV1.2.cmd`](dist/Space-Engineers-1-MCP-InstallerV1.2.cmd)
- **Revision & Checksum History:** [`dist/Space-Engineers-1-MCP-InstallerV1.2-Revision-Notes--And-SHA256-Hashes.txt`](dist/Space-Engineers-1-MCP-InstallerV1.2-Revision-Notes--And-SHA256-Hashes.txt)
- **Detailed Release Notes:** [`REVISION_NOTES.md`](REVISION_NOTES.md)

Verify integrity in Windows PowerShell:
```powershell
Get-FileHash .\dist\Space-Engineers-1-MCP-InstallerV1.2.cmd -Algorithm SHA256
```

The 6-stage `SmartInstaller.ps1` wizard automatically:
1. Verifies Windows 11 / 10 (64-bit) and PyPI connectivity / offline wheels.
2. Discovers **Space Engineers 1** across all Steam libraries (`HKCU:\Software\Valve\Steam` + `libraryfolders.vdf`), verifies all 49 `CubeBlocks/*.sbc` files, detects your **currently installed Steam DLCs**, and verifies `.NET Framework 4.8` + `csc.exe`.
3. Acquires any missing Visual C++ Runtime, Python 3.12, `.NET 4.8`, or optional **Pulsar Plugin Loader** prerequisites (with explicit permission).
4. Detects existing MCP installations or client registrations, stops running `se_mcp` processes to prevent file locks, and offers **In-Place Upgrade / Repair** (preserving your `config.json` auth token) or **Clean Reinstall**.
5. Builds an isolated `.venv` (`mcp`, `pillow`, `httpx`), compiles a binary-matched `SpaceEngineersMcpBridge.dll` and zero-Pulsar `SpaceEngineersMcpLauncher.exe` bootstrapper directly against your local `SpaceEngineers\Bin64` assemblies, safely merges `space-engineers` into your **Antigravity** (`mcp_config.json`), Claude Desktop, or Cursor config (UTF-8 without BOM + `.bak` backup), and creates Start Menu shortcuts.
6. Executes a live MCP stdio JSON-RPC handshake self-test (`se-mcp-verify`) across all **54 tools**.

---

## Core Capabilities (`V1.2` — 54 Tools)

### 1. Installed-DLC Detection, Local SBC Block Catalog & Live Workshop Mod Sync
- **1,576+ Vanilla & DLC Blocks Indexed Offline** (`se_get_dlc_and_mod_status`, `se_search_blocks`, `se_get_block_specs`): Parses `CubeBlocks/*.sbc`, `Components.sbc`, `Blueprints.sbc`, `GasProperties.sbc`, `Game/DLCs.sbc`, and `MyTexts.resx` English display names.
- **Automatic Installed-DLC Ownership Filtering**: Detects which DLCs are actually installed/owned on your Steam account (via live `MyAPIGateway.DLC` cache, `SpaceEngineers*.log` Steamworks verification, and `appmanifest_244850.acf`) so unowned DLC blocks are excluded by default unless explicitly requested.
- **Live Steam Workshop Mod Sync** (`se_sync_world_definitions`): Pulls active modded `MyCubeBlockDefinition`s directly from `MyDefinitionManager.Static` in your loaded world.

### 2. Hybrid Building Engine: Low-Level Primitives + Smart Domain Builders
- **Creative / Space Master Live Building & Offline `.sbc` Workspaces** (`se_create_grid`, `se_create_blueprint`, `se_spawn_blueprint`, `se_place_blocks_batch`, `se_fill_box`, `se_remove_blocks`, `se_paint_blocks`, `se_mirror_region`):
  - Multi-cell footprint collision validation before placement.
  - Exact Space Engineers symmetry mirroring using `<MirroringBlock>` and `<MirroringX/Y/Z>` rules.
  - **Anti-Clang Physics Staging** (`se_begin_staging` / `se_commit_staging`), automatic terrain clearance nudging, pre-charged batteries, pre-filled H2/O2 tanks, inertial dampeners ON, and 20-step **Undo/Redo** (`se_undo` / `se_redo`).
- **Smart Domain Builders (Work Identically on Offline Blueprints & Live Grids!)**:
  - `se_build_room` — Airtight pressurized rooms/modules with optional windows, slide doors, ceiling lights, and `AirVentFull`.
  - `se_build_airlock` — 2-door depressurizing airlock tunnel with inner/outer slide doors, overhead `AirVentFull`, status light, and `EventController`.
  - `se_build_hull_shell` — Tapered and beveled armor ship fuselages and rover bodies.
  - `se_route_conveyor` — **3D A\* Pathfinder** routing straight conveyor tubes and junctions around occupied blocks between functional ports.
  - `se_setup_wheel_chassis` — Symmetrical Left (`*mirrored`) & Right wheel suspensions (`1x1`, `2x2`, `3x3`, `5x5`) + attached wheel subgrids tuned for local planetary gravity.

### 3. Turnkey Subgrids, Cockpit Toolbars, Survival Projectors & Co-Design
- **Turnkey Functional Craft & Bases**:
  - `se_attach_subgrid` — Spawns and attaches wheel, rotor, hinge, and piston top subgrids.
  - `se_configure_terminal` — Sets `CustomName`, `CustomData`, terminal properties (`float`/`bool`/`Color`), triggers actions, and creates **Block Groups**.
  - `se_configure_cockpit_toolbar` — Binds block and group actions to Cockpit / Flight Seat toolbar slots `1–9` across pages.
  - `se_configure_lcd` — Configures Cockpit multi-panels and standalone LCDs with custom text or built-in TSS apps (`TSS_ArtificialHorizon`, `TSS_EnergyHydrogen`, `TSS_Velocity`, `TSS_Gravity`).
  - `se_upload_pb_script` — Uploads, compile-checks, and executes C# Ingame Scripts on Programmable Blocks.
- **Survival Projector & BOM Workflow**:
  - `se_calculate_bom` — Complete component counts, mass/volume, assembler craft time, refined ingots, and raw ore tonnage.
  - `se_load_into_projector` — Injects blueprints directly into a live in-game `IMyProjector` with offset/rotation alignment and unwelded block tracking.
- **Collaborative Co-Design & Engineering Diagnostics**:
  - `se_get_player_target` (crosshair block/cell/face raycast), `se_find_markers` (player-placed color/name markers), and `se_scan_terrain` (2D terrain slope/elevation raycast grid).
  - `se_analyze_grid` — Multi-planet 6-axis TWR & max safe cargo payload (`Space 0g`, `Moon 0.25g`, `Mars 0.9g`, `Earthlike 1.0g`, `Alien 1.1g`, `Pertam 1.2g`), **thruster flame damage cone collision checks**, power & H2 burn endurance, **conveyor connected-components graph**, and **3D flood-fill airtightness & air-leak breach coordinate finder**.
  - `se_render_blueprint_preview` (4-panel Top/Side/Front/Isometric + 2D deck-slice PNG schematics) and non-intrusive `se_capture_viewport`.

### 4. Manual Character Control, Block-by-Block Welding & Closed-Loop Verification
- **60 Hz Astronaut Piloting, Hand Tools & Backpack Inventory**:
  - `se_get_character_state` — Live character position, head/camera aim vector, velocity, jetpack/dampeners/lights/helmet, suit energy/O2/H2/health, equipped hand tool or `CubeBuilder` block, and backpack inventory.
  - `se_character_control` — Fly, walk, or move the character to world coordinates, relative offsets, or unobstructed standoff poses facing a target `[x,y,z]` grid cell while aiming the character's head & crosshair directly at the target.
  - `se_character_equip` — Equip hand tools (`welder`, `grinder`, `drill`, `hands`, or tier subtypes like `Welder4Item`) and activate blocks in `MyCubeBuilder`.
  - `se_manage_character_inventory` — Inspect backpack items/volume, withdraw components from nearby Survival cargo containers, or stock components, tools, and O2/H2 bottles.
- **Manual Block-by-Block Placement, Welding, Grinding & Verification**:
  - `se_character_place_block` — Fly to an unobstructed exterior standoff pose outside multi-cell block AABBs, aim, place an unwelded construction wireframe (or full block) enforcing neighbor connectivity, switch to the hand welder, and weld to 100% integrity with live sparks.
  - `se_character_weld_blocks` & `se_character_grind_blocks` — Fly block-to-block welding incomplete frames (or buildable **Projector** blocks!) to 100% integrity with stockpile component transfers, or grinding blocks down into inventory.
  - `se_verify_build_progress` — Closed-loop per-block verification comparing a live grid against any workspace blueprint, `.sbc` file, or expected block list (reporting exact placement/weld percentages, incomplete blocks + missing components, wrong/conflicting blocks, and next structurally buildable blocks).
  - `se_character_build_blueprint` — End-to-end closed-loop manual ship/rover/base constructor: computes a connected BFS structural build sequence (keel & internal functional blocks before exterior hull/thrusters), pilots the character around the ship placing & welding every block, runs `se_verify_build_progress`, and performs automatic self-healing repair passes until `verified_complete == True`.
- **Survival Cockpit Boarding, Seated `G`-Menu Hotbar Configuration, Pilot Actions & World Save**:
  - `se_character_enter_cockpit` — Walks/flies the astronaut within interactive Survival reach (`<= 3.5m`) of a functional Cockpit, stows tools, attaches pilot into first-person cockpit view (`action='enter'|'exit'|'inspect'`), and reads back flight flags, altitude, landing gear locks, LCDs, and all bound hotbar slots.
  - `se_character_configure_cockpit` — Enforces seated pilot presence inside the Cockpit while configuring Block Groups, flight flags, `K`-menu terminal blocks, multi-panel LCD scripts, and `G`-menu hotbar slots `1..9` with live slot verification.
  - `se_character_pilot_action` & `se_save_world` — Triggers seated hotbar slots `1..9`, ship switches (`Z` dampeners, `P` landing gear, `L` lights, `Y` power), and 60 Hz flight inputs, and saves the live world session.

---

## Repository Structure

```text
├── dist/
│   ├── Space-Engineers-1-MCP-InstallerV1.2.cmd
│   └── Space-Engineers-1-MCP-InstallerV1.2-Revision-Notes--And-SHA256-Hashes.txt
├── mcp_server/
│   ├── server.py                 # Entrypoint shim
│   └── se_mcp/
│       ├── server.py             # MCPServer (54 tools)
│       ├── config.py             # Path discovery, Steam/Log DLC detector, auth config
│       ├── catalog.py            # SBC parser (CubeBlocks, Components, Blueprints, DLCs, MyTexts.resx)
│       ├── orientation.py        # Base6Directions math, rotation matrices, footprints & mirroring
│       ├── blueprint.py          # .sbc MyObjectBuilder_CubeGrid model, occupancy guard & XML writer
│       ├── builders.py           # Smart builders: rooms, airlocks, hulls, 3D A* conveyors, wheel chassis
│       ├── manual_builder.py     # Connected BFS build-order planner & closed-loop live grid verifier
│       ├── analyzer.py           # Multi-planet TWR, flame cones, power/H2, conveyor graph, airtightness, BOM
│       ├── renderer.py           # Pillow 4-panel orthographic/isometric & deck-slice schematic PNGs
│       ├── bridge_client.py      # Typed localhost HTTP JSON-RPC client to C# bridge
│       ├── installer_verify.py   # Live stdio self-test & UTF-8 no-BOM config merger (`se-mcp-verify`)
│       └── doctor.py             # CLI diagnostics (`se-mcp-doctor`)
├── bridge_plugin/
│   ├── SpaceEngineersMcpBridge.csproj
│   ├── LauncherProgram.cs            # Zero-Pulsar .NET 4.8 AppDomain plugin bootstrapper (SE v1.211+)
│   ├── app.manifest                  # Win10/11 supportedOS + DPI awareness manifest for DirectX 11
│   └── src/
│       ├── PluginMain.cs         # VRage.Plugins.IPlugin entrypoint & config loader
│       ├── RpcServer.cs          # 127.0.0.1 HttpListener + Bearer auth + Game-Thread queue
│       ├── WorldInspector.cs     # Status, DLC/Mod sync, crosshair raycast, marker finder, terrain scan
│       ├── GridBuilder.cs        # Create/spawn grid, batch blocks, Anti-Clang staging, Undo/Redo stack
│       ├── SubgridAndTurnkey.cs  # Suspensions/wheels, rotors/hinges/pistons, toolbars, LCDs, Projectors, PBs
│       ├── CharacterController.cs    # 60 Hz character flight, aiming, tools, inventory, manual build/weld & audit
│       ├── CockpitPilotController.cs # Survival cockpit boarding, seated G-menu hotbar setup, pilot actions & world save
│       └── ViewportCapture.cs        # Non-intrusive screenshot, opt-in Spectator framing & config-gated eval
├── scripts/
│   ├── SmartInstaller.ps1        # 6-stage Windows 11/10 PowerShell 5.1/7+ interactive installer
│   └── build_installer_bundle.py # Deterministic single-file .cmd builder & SHA-256 verifier
├── configs/                      # Example Antigravity / MCP client config
├── tests/                        # End-to-end pytest verification suite (Outpost, Rover, Hybrid Shuttle)
├── docs/QUICKSTART.md            # Live launch & co-building workflow guide
├── build_plugin.ps1              # Compiles SpaceEngineersMcpBridge.dll & SpaceEngineersMcpLauncher.exe (.NET 4.8)
├── launch_se_with_mcp.bat        # Zero-Pulsar 1-click game launcher (SpaceEngineersMcpLauncher.exe)
├── install_to_pulsar.ps1         # Optional helper to deploy plugin DLL to Pulsar
├── INSTALL.bat                   # Local folder installer entrypoint
├── REVISION_NOTES.md             # Complete release & technical architecture notes
├── CHANGELOG.md                  # Release history
└── LICENSE                       # MIT License
```

---

## Developer Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
powershell -ExecutionPolicy Bypass -File .\build_plugin.ps1
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m se_mcp.installer_verify
```

To rebuild the single-file self-extracting `.cmd` installer after making changes:
```powershell
.\.venv\Scripts\python.exe scripts\build_installer_bundle.py
```
