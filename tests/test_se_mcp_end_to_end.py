"""End-to-end verification suite for the Space Engineers 1 MCP Server."""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "mcp_server"))

import pytest
import server as mcp_srv


def test_catalog_and_installed_dlc_detection() -> None:
    status = mcp_srv.se_get_dlc_and_mod_status()
    assert status["catalog_total_blocks"] >= 1500
    installed_ids = {d["subtype_id"] for d in status["installed_dlcs"]}
    # Verify actual local installed DLCs detected from Space Engineers / Steam
    assert {"DeluxeEdition", "DecorativeBlocks", "HeavyIndustry", "ApexSurvival"}.issubset(installed_ids)

    # Default search excludes uninstalled DLCs
    owned_only = mcp_srv.se_search_blocks(query="thruster", only_owned_dlc=True, limit=100)
    assert owned_only["count"] > 0
    for b in owned_only["blocks"]:
        assert b["is_dlc_installed"] is True

    # Attempting to place an unowned DLC block (e.g. Warfare2 Ion Thruster or Automatons block) is blocked by default
    unowned_candidates = [
        spec for spec in mcp_srv.CATALOG.blocks_by_key.values()
        if spec.dlc and not mcp_srv.CATALOG.is_dlc_installed(spec.dlc) and spec.cube_size == "Large"
    ]
    if unowned_candidates:
        sample_unowned = unowned_candidates[0]
        mcp_srv.se_create_blueprint("DlcGuardTest", grid_size="Large", is_static=True)
        with pytest.raises(ValueError, match="uninstalled"):
            mcp_srv.se_place_blocks_batch(
                blocks=[{"subtype": sample_unowned.key, "min": [0, 0, 0]}],
                blueprint_name="DlcGuardTest",
                allow_unowned_dlc=False,
            )


def test_canonical_build_1_pressurized_outpost(tmp_path: Path) -> None:
    bp_name = "Test_Pressurized_Outpost"
    mcp_srv.se_create_blueprint(bp_name, grid_size="Large", is_static=True)

    # 1. Build windowed pressurized Hab Room (-3..3, 0..4, -3..3) with Forward door at (0, 1, -3)
    room = mcp_srv.se_build_room(
        min_pos=[-3, 0, -3],
        max_pos=[3, 4, 3],
        door_wall="Forward",
        add_windows=True,
        add_lights=True,
        add_air_vent=True,
        blueprint_name=bp_name,
    )
    assert room["blocks_placed"] > 100

    # 2. Attach 2-door Airlock extending Forward from z=-4 to z=-7
    airlock = mcp_srv.se_build_airlock(
        origin_pos=[0, 0, -4],
        forward_dir="Forward",
        blueprint_name=bp_name,
    )
    assert airlock["blocks_placed"] >= 30

    # 3. Place Battery + O2/H2 Generator on roof and route A* conveyor connecting Generator -> Room AirVent -> Airlock AirVent
    mcp_srv.se_place_blocks_batch(
        blueprint_name=bp_name,
        blocks=[
            {"subtype": "BatteryBlock/LargeBlockBatteryBlock", "min": [-2, 5, 0], "custom_name": "Base Battery"},
            {"subtype": "OxygenGenerator/", "min": [0, 5, 2], "custom_name": "Base O2/H2 Gen"},
        ],
    )
    # Connect O2/H2 Generator (0,5,2) -> Room AirVent port above (0,5,0) -> Airlock AirVent port above
    r1 = mcp_srv.se_route_conveyor(
        start_cell=[0, 5, 1],
        end_cell=room["air_vent_conveyor_attach_cell"],
        blueprint_name=bp_name,
    )
    al_port = airlock["air_vent_conveyor_port_above"]
    r2 = mcp_srv.se_route_conveyor(
        start_cell=room["air_vent_conveyor_attach_cell"],
        end_cell=al_port,
        blueprint_name=bp_name,
    )
    assert r1["path_length"] >= 1
    assert r2["path_length"] >= 2

    # 4. Run full engineering audit
    audit = mcp_srv.se_analyze_grid(blueprint_name=bp_name)
    assert audit["airtightness"]["sealed_room_count"] == 2
    assert audit["airtightness"]["leaking_vents"] == []
    assert audit["conveyor_network"]["is_fully_connected"] is True
    assert audit["power_and_fuel"]["max_power_output_mw"] >= 12.0

    # 5. Render schematic & deck slice PNGs
    mv = mcp_srv.se_render_blueprint_preview(
        blueprint_name=bp_name,
        output_path=str(tmp_path / "outpost_mv.png"),
    )
    sl = mcp_srv.se_render_blueprint_preview(
        blueprint_name=bp_name,
        slice_axis="Y",
        slice_coord=1,
        output_path=str(tmp_path / "outpost_y1.png"),
    )
    assert Path(mv["png_path"]).exists() and mv["bytes"] > 5000
    assert Path(sl["png_path"]).exists() and sl["bytes"] > 3000


def test_canonical_build_2_wheeled_rover(tmp_path: Path) -> None:
    bp_name = "Test_Pioneer_Rover"
    mcp_srv.se_create_blueprint(bp_name, grid_size="Small", is_static=False)

    # Chassis deck
    mcp_srv.se_fill_box(
        subtype="SmallBlockArmorBlock",
        min_pos=[-2, 1, -7],
        max_pos=[2, 1, 5],
        mode="solid",
        blueprint_name=bp_name,
    )
    # Functional rover blocks: Fighter Cockpit is 3x3x6 (-6..-1), SmallBattery is 3x2x3 (1..3), SmallBlockGyro is 1x1x1 (4)
    mcp_srv.se_place_blocks_batch(
        blueprint_name=bp_name,
        blocks=[
            {"subtype": "Cockpit/DBSmallBlockFighterCockpit", "min": [-1, 2, -6], "custom_name": "Rover Cockpit"},
            {"subtype": "BatteryBlock/SmallBlockBatteryBlock", "min": [-1, 2, 1], "custom_name": "Rover Battery"},
            {"subtype": "Gyro/SmallBlockGyro", "min": [0, 2, 4], "custom_name": "Rover Gyro"},
        ],
    )
    chassis = mcp_srv.se_setup_wheel_chassis(
        axle_z_positions=[-3, 3],
        half_width_x=3,
        suspension_y=0,
        wheel_size="3x3",
        gravity_g=1.0,
        blueprint_name=bp_name,
    )
    assert chassis["suspensions_placed"] == 4

    # Round-trip save & reload XML
    doc = mcp_srv.WORKSPACES[bp_name]
    saved_sbc = doc.save_to_local_blueprints(tmp_path, folder_name=bp_name)
    reloaded = mcp_srv.se_load_blueprint(sbc_path=str(saved_sbc))
    assert reloaded["grid_count"] == 5  # Main chassis + 4 wheel subgrids

    audit = mcp_srv.se_analyze_grid(sbc_path=str(saved_sbc))
    bom = mcp_srv.se_calculate_bom(sbc_path=str(saved_sbc))
    assert audit["mass_and_balance"]["gyro_count"] == 1
    assert audit["power_and_fuel"]["max_power_output_mw"] >= 4.0
    assert bom["ingots_kg"]["Iron"] > 100.0


def test_canonical_build_3_hybrid_shuttle_and_plugin_dll(tmp_path: Path) -> None:
    bp_name = "Test_Valkyrie_Shuttle"
    mcp_srv.se_create_blueprint(bp_name, grid_size="Small", is_static=False)

    # Spine, Battery, Gyro, Cockpit, H2 Tank (5x5x5 Small Hydrogen Tank is OxygenTank/SmallHydrogenTank)
    h2_tanks = mcp_srv.se_search_blocks("hydrogen tank", cube_size="Small")
    h2_sub = h2_tanks["blocks"][0]["key"]

    mcp_srv.se_place_blocks_batch(
        blueprint_name=bp_name,
        blocks=[
            # Fighter Cockpit is 3x3x6 -> occupies z = -8..-3
            {"subtype": "Cockpit/DBSmallBlockFighterCockpit", "min": [-1, 0, -8]},
            # SmallHydrogenTank is 5x5x5 -> occupies z = -2..2
            {"subtype": h2_sub, "min": [-2, 0, -2]},
            # SmallBattery is 3x2x3 -> occupies z = 3..5
            {"subtype": "BatteryBlock/SmallBlockBatteryBlock", "min": [-1, 0, 3]},
            {"subtype": "Gyro/SmallBlockGyro", "min": [0, 2, 3]},
            # Rear main thruster pushing Forward => nozzle points Backward! (3x3x3 at z=6..8)
            {"subtype": "Thrust/SmallBlockLargeHydrogenThrust", "min": [-1, 0, 6], "forward": "Backward", "up": "Up"},
            # Braking thruster on nose pushing Backward => nozzle points Forward! (1x1x1 at z=-9)
            {"subtype": "Thrust/SmallBlockSmallHydrogenThrust", "min": [0, 0, -9], "forward": "Forward", "up": "Up"},
            # Right wing pod: Lift thrusters (nozzle Down -> pushes Up!), Down thruster (nozzle Up), Lateral thruster (nozzle Right)
            {"subtype": "Thrust/SmallBlockLargeAtmosphericThrust", "min": [3, 0, -3], "forward": "Down", "up": "Forward"},
            {"subtype": "Thrust/SmallBlockLargeHydrogenThrust", "min": [3, 0, 2], "forward": "Down", "up": "Forward"},
            {"subtype": "Thrust/SmallBlockSmallHydrogenThrust", "min": [4, 5, 2], "forward": "Up", "up": "Forward"},
            {"subtype": "Thrust/SmallBlockSmallHydrogenThrust", "min": [6, 1, 2], "forward": "Right", "up": "Up"},
        ],
    )

    # Mirror the right wing pod (X >= 3) across X = 0.0 onto the left wing!
    mir = mcp_srv.se_mirror_region(
        plane_axis="X",
        plane_coord=0.0,
        source_min=[3, -2, -5],
        source_max=[8, 5, 6],
        blueprint_name=bp_name,
    )
    assert mir["mirrored_blocks_placed"] == 4

    audit = mcp_srv.se_analyze_grid(blueprint_name=bp_name)
    earth_twr = audit["propulsion_by_environment"]["earthlike_100g"]
    space_acc = audit["propulsion_by_environment"]["space_0g"]
    assert earth_twr["can_hover_upright_dry"] is True
    assert earth_twr["dry"]["Up"] >= 1.5
    # Verify all 6 directions have propulsion in 0g space!
    for axis_dir in ("Forward", "Backward", "Left", "Right", "Up", "Down"):
        assert space_acc["thrust_newtons"][axis_dir] > 0, f"Missing 0g thrust on {axis_dir}"
    assert audit["thruster_flame_hazards"] == []

    # Verify compiled C# bridge plugin DLL exists (compiling first on fresh clone if Bin64 is available)
    dll_path = PROJECT_ROOT / "bridge_plugin" / "bin" / "Release" / "SpaceEngineersMcpBridge.dll"
    if not dll_path.exists() and (mcp_srv.CFG.bin64_path / "VRage.dll").exists():
        import subprocess
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PROJECT_ROOT / "build_plugin.ps1")],
            check=True,
        )
    if (mcp_srv.CFG.bin64_path / "VRage.dll").exists():
        assert dll_path.exists() and dll_path.stat().st_size > 20000


def test_manual_character_connected_build_order_and_closed_loop_verifier() -> None:
    from se_mcp.manual_builder import plan_connected_build_order, verify_grid_against_blueprint
    from se_mcp.orientation import occupied_cells

    bp_name = "Test_Scrambled_Manual_Ship"
    mcp_srv.se_create_blueprint(bp_name, grid_size="Small", is_static=False)

    # Deliberately place blocks in an invalid disconnected manual order (wingtips & tail thruster listed BEFORE spine!)
    mcp_srv.se_place_blocks_batch(
        blueprint_name=bp_name,
        blocks=[
            # Far wingtip thrusters first (x = -4 and x = +4)
            {"subtype": "Thrust/SmallBlockSmallAtmosphericThrust", "min": [-4, 0, 0], "forward": "Down", "up": "Forward"},
            {"subtype": "Thrust/SmallBlockSmallAtmosphericThrust", "min": [4, 0, 0], "forward": "Down", "up": "Forward"},
            # Rear thruster (z = 4)
            {"subtype": "Thrust/SmallBlockSmallHydrogenThrust", "min": [0, 0, 4], "forward": "Backward", "up": "Up"},
            # Wing armor arms connecting x = +-1..+-3
            {"subtype": "SmallBlockArmorBlock", "min": [-3, 0, 0]},
            {"subtype": "SmallBlockArmorBlock", "min": [-2, 0, 0]},
            {"subtype": "SmallBlockArmorBlock", "min": [2, 0, 0]},
            {"subtype": "SmallBlockArmorBlock", "min": [3, 0, 0]},
            # Core battery (3x2x3 occupying x=-1..1, y=0..1, z=1..3), gyro, and cockpit (3x3x6 occupying x=-1..1, y=0..2, z=-5..0)
            {"subtype": "BatteryBlock/SmallBlockBatteryBlock", "min": [-1, 0, 1], "custom_name": "Ship Battery"},
            {"subtype": "Gyro/SmallBlockGyro", "min": [0, 2, 1], "custom_name": "Ship Gyro"},
            {"subtype": "Cockpit/DBSmallBlockFighterCockpit", "min": [-1, 0, -5], "custom_name": "Ship Cockpit"},
        ],
    )

    doc = mcp_srv.WORKSPACES[bp_name]
    plan = plan_connected_build_order(doc.primary_grid)
    assert plan["is_single_connected_component"] is True
    ordered = plan["ordered_blocks"]
    assert len(ordered) == 10

    # Verify EVERY block after block 0 is strictly face-adjacent to at least one already-placed cell!
    placed_cells: set[tuple[int, int, int]] = set()
    neighbors = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    for idx, blk in enumerate(ordered):
        b_cells = blk.cells()
        if idx > 0:
            touches_existing = any(
                (cx + dx, cy + dy, cz + dz) in placed_cells
                for (cx, cy, cz) in b_cells
                for (dx, dy, dz) in neighbors
            )
            assert touches_existing, f"Block {idx} ({blk.key} at {blk.min_pos}) was scheduled before any neighbor!"
        placed_cells.update(b_cells)

    # Simulate partial & faulty live grid state (cockpit welded, battery half-welded, wrong orientation on rear thruster, rest missing)
    partial_live_state = {
        "grid_id": 99901,
        "display_name": bp_name,
        "grid_size": "Small",
        "is_static": False,
        "total_blocks": 3,
        "blocks": [
            {
                "type_id": "Cockpit",
                "subtype_name": "DBSmallBlockFighterCockpit",
                "key": "Cockpit/DBSmallBlockFighterCockpit",
                "min": [-1, 0, -5],
                "max": [1, 2, 0],
                "forward": "Forward",
                "up": "Up",
                "build_ratio": 1.0,
                "integrity_ratio": 1.0,
                "is_full_integrity": True,
                "custom_name": "Ship Cockpit",
                "missing_components": {},
            },
            {
                "type_id": "BatteryBlock",
                "subtype_name": "SmallBlockBatteryBlock",
                "key": "BatteryBlock/SmallBlockBatteryBlock",
                "min": [-1, 0, 1],
                "max": [1, 1, 3],
                "forward": "Forward",
                "up": "Up",
                "build_ratio": 0.35,
                "integrity_ratio": 0.35,
                "is_full_integrity": False,
                "custom_name": "Ship Battery",
                "missing_components": {"PowerCell": 12, "Computer": 2},
            },
            {
                # Wrong orientation (Forward instead of Backward!)
                "type_id": "Thrust",
                "subtype_name": "SmallBlockSmallHydrogenThrust",
                "key": "Thrust/SmallBlockSmallHydrogenThrust",
                "min": [0, 0, 4],
                "max": [0, 0, 4],
                "forward": "Forward",
                "up": "Up",
                "build_ratio": 1.0,
                "integrity_ratio": 1.0,
                "is_full_integrity": True,
                "custom_name": None,
                "missing_components": {},
            },
        ],
    }

    report_partial = verify_grid_against_blueprint(doc, partial_live_state, mcp_srv.CATALOG)
    assert report_partial["verified_complete"] is False
    assert report_partial["expected_block_count"] == 10
    assert report_partial["fully_welded_count"] == 1
    assert report_partial["incomplete_weld_count"] == 1
    assert report_partial["mismatched_block_count"] == 1
    assert report_partial["missing_block_count"] == 7
    assert report_partial["remaining_missing_components"]["PowerCell"] >= 12
    # Wing root blocks at x=-2 and x=+2 touch Cockpit/Battery (x=-1..1), whereas x=-4/+4 wingtips do NOT yet!
    buildable_mins = {tuple(b["min"]) for b in report_partial["next_buildable_missing_blocks"]}
    assert (-2, 0, 0) in buildable_mins and (2, 0, 0) in buildable_mins
    assert (-4, 0, 0) not in buildable_mins and (4, 0, 0) not in buildable_mins

    # Simulate 100% completed and welded live grid state -> verified_complete MUST be True!
    complete_live_blocks = []
    for blk in ordered:
        cells = blk.cells()
        max_c = [max(c[0] for c in cells), max(c[1] for c in cells), max(c[2] for c in cells)]
        complete_live_blocks.append(
            {
                "type_id": blk.type_id,
                "subtype_name": blk.subtype_name,
                "key": blk.key,
                "min": list(blk.min_pos),
                "max": max_c,
                "forward": blk.forward,
                "up": blk.up,
                "build_ratio": 1.0,
                "integrity_ratio": 1.0,
                "is_full_integrity": True,
                "custom_name": blk.custom_name,
                "missing_components": {},
            }
        )
    report_done = verify_grid_against_blueprint(
        doc,
        {
            "grid_id": 99901,
            "display_name": bp_name,
            "grid_size": "Small",
            "is_static": False,
            "total_blocks": len(complete_live_blocks),
            "blocks": complete_live_blocks,
        },
        mcp_srv.CATALOG,
    )
    assert report_done["verified_complete"] is True
    assert report_done["placement_progress_percent"] == 100.0
    assert report_done["weld_completion_percent"] == 100.0
    assert report_done["remaining_missing_components"] == {}


def test_v12_tool_count_and_live_com_offset_normalization() -> None:
    import asyncio
    from se_mcp.installer_verify import EXPECTED_TOOL_COUNT

    assert EXPECTED_TOOL_COUNT == 54
    tools = asyncio.run(mcp_srv.mcp.list_tools())
    tool_names = {t.name for t in tools}
    assert len(tool_names) == 54
    expected_v12_tools = {
        "se_get_character_state",
        "se_character_control",
        "se_character_equip",
        "se_manage_character_inventory",
        "se_character_place_block",
        "se_character_weld_blocks",
        "se_character_grind_blocks",
        "se_verify_build_progress",
        "se_character_build_blueprint",
        "se_character_enter_cockpit",
        "se_character_configure_cockpit",
        "se_character_pilot_action",
        "se_save_world",
    }
    assert expected_v12_tools.issubset(tool_names)

    # Verify analyzer normalizes center_of_mass_blocks relative to primary_grid.position on live-offset grids
    mcp_srv.se_create_blueprint("Test_Live_Offset_CoM", grid_size="Small", is_static=False, seed_block="SmallBlockArmorBlock")
    doc = mcp_srv.WORKSPACES["Test_Live_Offset_CoM"]
    doc.primary_grid.position = (53510.0, -26760.0, 12002.0)
    audit = mcp_srv.se_analyze_grid(blueprint_name="Test_Live_Offset_CoM")
    assert audit["mass_and_balance"]["center_of_mass_blocks"] == [0.0, 0.0, 0.0]
