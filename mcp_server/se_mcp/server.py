"""Space Engineers 1 FastMCP Server.

Exposes live in-game building, co-design, subgrids, turnkey cockpit/script configuration,
Survival projector workflows, and offline/live engineering & schematic tools over MCP.
"""

from __future__ import annotations

import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from mcp.server.mcpserver import MCPServer as _MCPServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as _MCPServerClass  # type: ignore[no-redef]

from .analyzer import analyze_blueprint, calculate_bom
from .blueprint import (
    DEFAULT_COLOR_HSV,
    BlueprintDocument,
    CubeGridModel,
)
from .bridge_client import BridgeUnavailableError, SpaceEngineersBridgeClient
from .builders import (
    build_airlock,
    build_hull_shell,
    build_room,
    route_conveyor,
    setup_wheel_chassis,
)
from .catalog import SpaceEngineersCatalog
from .config import PROJECT_ROOT, load_or_create_config
from .manual_builder import plan_connected_build_order, verify_grid_against_blueprint
from .orientation import occupied_cells
from .renderer import render_deck_slice_png, render_multiview_png

mcp = _MCPServerClass("space-engineers")

CFG = load_or_create_config()
CATALOG = SpaceEngineersCatalog(CFG)
BRIDGE = SpaceEngineersBridgeClient(CFG)

# In-memory blueprint design workspaces keyed by name
WORKSPACES: Dict[str, BlueprintDocument] = {}


def _parse_vec3i(v: List[int]) -> Tuple[int, int, int]:
    if len(v) != 3:
        raise ValueError(f"Expected 3D integer coordinate [x, y, z], got {v}")
    return (int(v[0]), int(v[1]), int(v[2]))


def _parse_hsv(v: Optional[List[float]]) -> Tuple[float, float, float]:
    if not v:
        return DEFAULT_COLOR_HSV
    if len(v) != 3:
        raise ValueError(f"Expected 3-element HSV [h, s, v], got {v}")
    return (float(v[0]), float(v[1]), float(v[2]))


def _resolve_blueprint_doc(
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> BlueprintDocument:
    """Resolve a BlueprintDocument from in-memory workspace, disk .sbc file, or a live in-game grid."""
    CATALOG.ensure_loaded()
    if live_grid:
        params: Dict[str, Any] = {}
        if live_grid.isdigit():
            params["grid_id"] = int(live_grid)
        else:
            params["grid_name"] = live_grid
        exported = BRIDGE.call("export_grid_sbc", params)
        xml_str = exported["sbc_xml"]
        with tempfile.NamedTemporaryFile("w", suffix=".sbc", delete=False, encoding="utf-8") as tf:
            tf.write(xml_str)
            tmp_path = Path(tf.name)
        try:
            return BlueprintDocument.load_from_sbc(tmp_path, CATALOG)
        finally:
            tmp_path.unlink(missing_ok=True)

    if sbc_path:
        p = Path(sbc_path)
        if sbc_path and not Path(sbc_path).exists():
            raise FileNotFoundError(f"SBC file not found: {p}")
        doc = BlueprintDocument.load_from_sbc(p, CATALOG)
        WORKSPACES[doc.name] = doc
        return doc

    if blueprint_name:
        if blueprint_name in WORKSPACES:
            return WORKSPACES[blueprint_name]
        local_bp = CFG.local_blueprints_path / blueprint_name / "bp.sbc"
        if local_bp.exists():
            doc = BlueprintDocument.load_from_sbc(local_bp, CATALOG)
            WORKSPACES[blueprint_name] = doc
            return doc
        raise ValueError(
            f"Blueprint '{blueprint_name}' not found in workspace or {CFG.local_blueprints_path}. "
            f"Call se_create_blueprint first or pass sbc_path / live_grid."
        )

    raise ValueError("Provide one of: blueprint_name, sbc_path, or live_grid.")


def _grid_rpc_selector(grid_name_or_id: str) -> Dict[str, Any]:
    if str(grid_name_or_id).lstrip("-").isdigit():
        return {"grid_id": int(grid_name_or_id)}
    return {"grid_name": str(grid_name_or_id)}


# ============================================================================
# 1. CATALOG, INSTALLED DLCs & MOD DEFINITIONS
# ============================================================================


@mcp.tool()
def se_get_dlc_and_mod_status() -> Dict[str, Any]:
    """Check which Space Engineers DLCs are installed/owned on this PC and list active Workshop mods if in-game."""
    live_info: Optional[Dict[str, Any]] = None
    if BRIDGE.is_connected():
        try:
            live_info = BRIDGE.call("get_dlc_and_mod_status")
        except Exception:
            live_info = None

    dlcs = CATALOG.refresh_dlc_status()
    installed = [
        {
            "subtype_id": d.subtype_id,
            "app_id": d.app_id,
            "display_name": d.display_name,
            "detected_by": d.detected_by,
        }
        for d in dlcs
        if d.is_installed
    ]
    uninstalled = [
        {"subtype_id": d.subtype_id, "app_id": d.app_id, "display_name": d.display_name}
        for d in dlcs
        if not d.is_installed and d.app_id < 900000000
    ]
    return {
        "bridge_connected": live_info is not None,
        "installed_dlc_count": len(installed),
        "installed_dlcs": installed,
        "uninstalled_dlcs": uninstalled,
        "active_world_mods": live_info.get("active_mods", []) if live_info else [],
        "catalog_total_blocks": len(CATALOG.blocks_by_key),
    }


@mcp.tool()
def se_search_blocks(
    query: str = "",
    cube_size: Optional[str] = None,
    type_id: Optional[str] = None,
    only_owned_dlc: bool = True,
    limit: int = 35,
) -> Dict[str, Any]:
    """Search Space Engineers 1 blocks by keyword, cube_size ('Large' or 'Small'), or type_id.
    By default filters out blocks requiring DLCs that are not currently installed/owned."""
    matches = CATALOG.search_blocks(
        query=query,
        cube_size=cube_size,
        type_id=type_id,
        only_owned_dlc=only_owned_dlc,
        limit=limit,
    )
    return {"count": len(matches), "only_owned_dlc": only_owned_dlc, "blocks": matches}


@mcp.tool()
def se_get_block_specs(subtype_or_key: str) -> Dict[str, Any]:
    """Get full engineering specifications (dimensions, mass, thrust, power, conveyor, airtightness, components, DLC) for a block."""
    spec = CATALOG.get_block(subtype_or_key)
    if spec is None:
        raise ValueError(f"Block '{subtype_or_key}' not found. Use se_search_blocks first.")
    return spec.to_dict(dlc_installed=CATALOG.is_dlc_installed(spec.dlc))


@mcp.tool()
def se_sync_world_definitions() -> Dict[str, Any]:
    """Sync active Steam Workshop modded block definitions from the currently loaded Space Engineers world into the MCP catalog."""
    res = BRIDGE.call("sync_world_definitions")
    defs = res.get("definitions", [])
    added = CATALOG.merge_live_mod_definitions(defs)
    return {
        "world_mod_definitions_received": len(defs),
        "new_blocks_merged": added,
        "catalog_total_blocks": len(CATALOG.blocks_by_key),
    }


# ============================================================================
# 2. LIVE WORLD, PLAYER CO-DESIGN TARGETING & TERRAIN SCANNING
# ============================================================================


@mcp.tool()
def se_get_status() -> Dict[str, Any]:
    """Get Space Engineers connection state, world mode (Creative/Survival), player coordinates, gravity, and workspace blueprints."""
    try:
        live = BRIDGE.call("get_status")
    except BridgeUnavailableError as exc:
        live = {"bridge_connected": False, "message": str(exc)}

    return {
        "live": live,
        "offline_catalog_ready": True,
        "workspace_blueprints": list(WORKSPACES.keys()),
        "local_blueprints_dir": str(CFG.local_blueprints_path),
    }


@mcp.tool()
def se_get_player_target(max_distance: float = 200.0) -> Dict[str, Any]:
    """Raycast from the player's in-game crosshair to inspect the exact grid, block, coordinate [x,y,z], hit face, and adjacent empty cell they are pointing at."""
    return BRIDGE.call("get_player_target", {"max_distance": max_distance})


@mcp.tool()
def se_find_markers(
    grid: str,
    name_prefix: str = "",
    subtype_filter: str = "",
    color_hsv: Optional[List[float]] = None,
    color_tolerance: float = 0.08,
) -> Dict[str, Any]:
    """Find marker blocks placed or painted by the player on a live grid for collaborative co-building."""
    params = _grid_rpc_selector(grid)
    if name_prefix:
        params["name_prefix"] = name_prefix
    if subtype_filter:
        params["subtype_filter"] = subtype_filter
    if color_hsv is not None:
        params["color_hsv"] = color_hsv
        params["color_tolerance"] = color_tolerance
    return BRIDGE.call("find_markers", params)


@mcp.tool()
def se_list_grids(max_distance: float = 50000.0) -> Dict[str, Any]:
    """List all live grids in the loaded Space Engineers world sorted by distance from the player."""
    return BRIDGE.call("list_grids", {"max_distance": max_distance})


@mcp.tool()
def se_get_grid_details(grid: str, include_blocks: bool = False) -> Dict[str, Any]:
    """Get live grid bounding box, world pose, block counts, and optionally individual block coordinates."""
    params = _grid_rpc_selector(grid)
    params["include_blocks"] = include_blocks
    return BRIDGE.call("get_grid_details", params)


@mcp.tool()
def se_scan_terrain(
    center: Optional[List[float]] = None,
    radius: float = 15.0,
    samples_per_axis: int = 5,
) -> Dict[str, Any]:
    """Sample a 2D terrain heightmap, slope angles, and gravity-up basis around a world site (defaults to 15m ahead of player)."""
    params: Dict[str, Any] = {"radius": radius, "samples_per_axis": samples_per_axis}
    if center is not None:
        params["center"] = center
    return BRIDGE.call("scan_terrain", params)


# ============================================================================
# 3. BLUEPRINT WORKSPACE & FILE MANAGEMENT (OFFLINE + LIVE EXPORT)
# ============================================================================


@mcp.tool()
def se_create_blueprint(
    name: str,
    grid_size: str = "Large",
    is_static: bool = False,
    seed_block: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a new in-memory blueprint design workspace ('Large' or 'Small' grid) for designing bases, rovers, or spacecraft."""
    CATALOG.ensure_loaded()
    grid = CubeGridModel(display_name=name, grid_size=grid_size, is_static=is_static)
    if seed_block:
        grid.place_block(CATALOG, seed_block, (0, 0, 0))
    doc = BlueprintDocument(name=name, grids=[grid])
    WORKSPACES[name] = doc
    return {"created_workspace": name, "summary": grid.summary()}


@mcp.tool()
def se_list_blueprints() -> Dict[str, Any]:
    """List both active in-memory design workspaces and saved local Space Engineers blueprints in %AppData%\\SpaceEngineers\\Blueprints\\local."""
    saved: List[str] = []
    if CFG.local_blueprints_path.exists():
        for d in sorted(CFG.local_blueprints_path.iterdir()):
            if d.is_dir() and (d / "bp.sbc").exists():
                saved.append(d.name)
    return {
        "workspace_blueprints": {k: v.primary_grid.summary() for k, v in WORKSPACES.items()},
        "saved_local_blueprints": saved,
        "local_blueprints_dir": str(CFG.local_blueprints_path),
    }


@mcp.tool()
def se_load_blueprint(blueprint_name: Optional[str] = None, sbc_path: Optional[str] = None) -> Dict[str, Any]:
    """Load an existing local .sbc blueprint (or prefab) into the design workspace for inspection, analysis, or modification."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, sbc_path=sbc_path)
    WORKSPACES[doc.name] = doc
    return {
        "blueprint_name": doc.name,
        "grid_count": len(doc.grids),
        "primary_grid": doc.primary_grid.summary(),
    }


@mcp.tool()
def se_save_blueprint(
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
    save_as_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Save a workspace blueprint OR export a live in-game grid (including subgrids) to %AppData%\\SpaceEngineers\\Blueprints\\local\\<name>\\bp.sbc."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    target_name = save_as_name or doc.name
    doc.name = target_name
    bp_file = doc.save_to_local_blueprints(CFG.local_blueprints_path, folder_name=target_name)
    return {
        "saved_blueprint": target_name,
        "sbc_path": str(bp_file),
        "grid_count": len(doc.grids),
        "primary_grid_blocks": len(doc.primary_grid.blocks),
    }


# ============================================================================
# 4. LOW-LEVEL BUILDING, ANTI-CLANG STAGING & UNDO/REDO (BLUEPRINT OR LIVE!)
# ============================================================================


@mcp.tool()
def se_create_grid(
    display_name: str,
    grid_size: str = "Large",
    is_static: bool = False,
    seed_subtype: Optional[str] = None,
    position: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Spawn a new live CubeGrid in Space Engineers (Creative / Admin mode) aligned safely to local gravity & terrain."""
    CATALOG.ensure_loaded()
    default_seed = "LargeBlockArmorBlock" if grid_size.lower() == "large" else "SmallBlockArmorBlock"
    chosen = seed_subtype or default_seed
    spec = CATALOG.get_block(chosen)
    if spec is None:
        raise ValueError(f"Unknown seed block '{chosen}'.")
    if not CATALOG.is_dlc_installed(spec.dlc):
        raise ValueError(f"Seed block '{spec.key}' requires uninstalled DLC '{spec.dlc}'.")

    params: Dict[str, Any] = {
        "display_name": display_name,
        "grid_size": spec.cube_size,
        "is_static": is_static,
        "blocks": [
            {
                "type_id": spec.type_id,
                "subtype_name": spec.subtype_name,
                "xsi_type": spec.xsi_type,
                "min": [0, 0, 0],
                "forward": "Forward",
                "up": "Up",
            }
        ],
    }
    if position is not None:
        params["position"] = position
    return BRIDGE.call("create_grid", params)


@mcp.tool()
def se_spawn_blueprint(
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    position: Optional[List[float]] = None,
    force_static: bool = False,
) -> Dict[str, Any]:
    """Spawn a workspace or saved .sbc blueprint (including wheel/rotor/piston subgrids) live into the world with Anti-Clang terrain clearance."""
    resolved_path = sbc_path
    if not resolved_path:
        if not blueprint_name:
            raise ValueError("Provide blueprint_name or sbc_path.")
        if blueprint_name in WORKSPACES:
            bp_file = WORKSPACES[blueprint_name].save_to_local_blueprints(CFG.local_blueprints_path)
            resolved_path = str(bp_file)
        else:
            candidate = CFG.local_blueprints_path / blueprint_name / "bp.sbc"
            if not candidate.exists():
                raise FileNotFoundException(f"Blueprint '{blueprint_name}' not found at {candidate}")
            resolved_path = str(candidate)

    params: Dict[str, Any] = {"sbc_path": resolved_path, "force_static": force_static}
    if position is not None:
        params["position"] = position
    return BRIDGE.call("spawn_blueprint", params)


@mcp.tool()
def se_place_blocks_batch(
    blocks: List[Dict[str, Any]],
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
    overwrite: bool = False,
    allow_unowned_dlc: bool = False,
) -> Dict[str, Any]:
    """Place 1 or more validated blocks on a workspace blueprint OR a live in-game grid.
    Each block dict takes: {'subtype': str, 'min': [x,y,z], 'forward': 'Forward', 'up': 'Up', 'color_hsv': [h,s,v], 'skin_subtype': '', 'custom_name': ''}."""
    CATALOG.ensure_loaded()
    if blueprint_name:
        doc = _resolve_blueprint_doc(blueprint_name=blueprint_name)
        g = doc.primary_grid
        placed = 0
        for item in blocks:
            sub = item.get("subtype") or item.get("subtype_name") or item.get("key", "")
            g.place_block(
                CATALOG,
                sub,
                _parse_vec3i(item["min"]),
                forward=item.get("forward", "Forward"),
                up=item.get("up", "Up"),
                color_hsv=_parse_hsv(item.get("color_hsv")),
                skin_subtype=item.get("skin_subtype", ""),
                custom_name=item.get("custom_name"),
                custom_data=item.get("custom_data"),
                overwrite=overwrite,
                enforce_owned_dlc=not allow_unowned_dlc,
            )
            placed += 1
        return {"target": f"blueprint:{blueprint_name}", "placed_count": placed, "grid_blocks": len(g.blocks)}

    if not live_grid:
        raise ValueError("Specify either blueprint_name (offline design) or live_grid (live in-game grid).")

    rpc_blocks: List[Dict[str, Any]] = []
    for item in blocks:
        sub = item.get("subtype") or item.get("subtype_name") or item.get("key", "")
        spec = CATALOG.get_block(sub)
        if spec is None:
            raise ValueError(f"Unknown block '{sub}'. Use se_search_blocks to verify SubtypeName.")
        if not allow_unowned_dlc and not CATALOG.is_dlc_installed(spec.dlc):
            raise ValueError(f"Block '{spec.key}' requires uninstalled DLC '{spec.dlc}'.")
        rpc_blocks.append(
            {
                "type_id": spec.type_id,
                "subtype_name": spec.subtype_name,
                "xsi_type": spec.xsi_type,
                "min": list(_parse_vec3i(item["min"])),
                "forward": item.get("forward", "Forward"),
                "up": item.get("up", "Up"),
                "color_hsv": list(_parse_hsv(item.get("color_hsv"))),
                "skin_subtype": item.get("skin_subtype", ""),
                "custom_name": item.get("custom_name", ""),
                "custom_data": item.get("custom_data", ""),
            }
        )

    params = _grid_rpc_selector(live_grid)
    params["blocks"] = rpc_blocks
    params["overwrite"] = overwrite
    return BRIDGE.call("place_blocks_batch", params)


@mcp.tool()
def se_fill_box(
    subtype: str,
    min_pos: List[int],
    max_pos: List[int],
    mode: str = "solid",
    forward: str = "Forward",
    up: str = "Up",
    color_hsv: Optional[List[float]] = None,
    skin_subtype: str = "",
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
    overwrite: bool = False,
) -> Dict[str, Any]:
    """Fill a 3D coordinate box with a 1x1x1 block in 'solid', 'hollow', or 'frame' mode on a blueprint or live grid."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    created = doc.primary_grid.fill_box(
        CATALOG,
        subtype,
        _parse_vec3i(min_pos),
        _parse_vec3i(max_pos),
        mode=mode,
        forward=forward,
        up=up,
        color_hsv=_parse_hsv(color_hsv),
        skin_subtype=skin_subtype,
        overwrite=overwrite,
    )
    if live_grid and created:
        params = _grid_rpc_selector(live_grid)
        params["blocks"] = [b.to_rpc_dict() for b in created]
        params["overwrite"] = overwrite
        return BRIDGE.call("place_blocks_batch", params)
    return {"placed_count": len(created), "total_blocks": len(doc.primary_grid.blocks)}


@mcp.tool()
def se_remove_blocks(
    positions: Optional[List[List[int]]] = None,
    min_pos: Optional[List[int]] = None,
    max_pos: Optional[List[int]] = None,
    subtype_filter: Optional[str] = None,
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Remove blocks by coordinate list OR bounding box [min_pos..max_pos] on a blueprint or live grid."""
    if blueprint_name:
        doc = _resolve_blueprint_doc(blueprint_name=blueprint_name)
        if positions:
            removed = doc.primary_grid.remove_at([_parse_vec3i(p) for p in positions])
        elif min_pos is not None and max_pos is not None:
            removed = doc.primary_grid.remove_box(_parse_vec3i(min_pos), _parse_vec3i(max_pos), subtype_filter)
        else:
            raise ValueError("Provide either positions or both min_pos and max_pos.")
        return {"removed_count": removed, "remaining_blocks": len(doc.primary_grid.blocks)}

    if not live_grid:
        raise ValueError("Specify blueprint_name or live_grid.")
    params = _grid_rpc_selector(live_grid)
    if positions:
        params["positions"] = positions
    elif min_pos is not None and max_pos is not None:
        params["min"] = min_pos
        params["max"] = max_pos
        if subtype_filter:
            params["subtype_filter"] = subtype_filter
    return BRIDGE.call("remove_blocks", params)


@mcp.tool()
def se_paint_blocks(
    min_pos: List[int],
    max_pos: List[int],
    color_hsv: Optional[List[float]] = None,
    skin_subtype: Optional[str] = None,
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Apply HSV color mask and/or armor skin across [min_pos..max_pos] on a blueprint or live grid."""
    if blueprint_name:
        doc = _resolve_blueprint_doc(blueprint_name=blueprint_name)
        cnt = doc.primary_grid.paint_region(
            _parse_vec3i(min_pos),
            _parse_vec3i(max_pos),
            color_hsv=_parse_hsv(color_hsv) if color_hsv else None,
            skin_subtype=skin_subtype,
        )
        return {"painted_blocks": cnt}

    if not live_grid:
        raise ValueError("Specify blueprint_name or live_grid.")
    params = _grid_rpc_selector(live_grid)
    params["min"] = min_pos
    params["max"] = max_pos
    if color_hsv is not None:
        params["color_hsv"] = color_hsv
    if skin_subtype is not None:
        params["skin_subtype"] = skin_subtype
    return BRIDGE.call("paint_blocks", params)


@mcp.tool()
def se_mirror_region(
    plane_axis: str,
    plane_coord: float = 0.0,
    source_min: Optional[List[int]] = None,
    source_max: Optional[List[int]] = None,
    overwrite: bool = False,
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Mirror blocks across an X, Y, or Z symmetry plane (use integer coord like 0.0 for odd center cell, or half-integer like 0.5 for even seam) with automatic SE MirroringBlock & orientation remapping."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    created = doc.primary_grid.mirror_region(
        CATALOG,
        plane_axis=plane_axis,
        plane_coord=plane_coord,
        source_min=_parse_vec3i(source_min) if source_min else None,
        source_max=_parse_vec3i(source_max) if source_max else None,
        overwrite=overwrite,
    )
    if live_grid and created:
        params = _grid_rpc_selector(live_grid)
        params["blocks"] = [b.to_rpc_dict() for b in created]
        params["overwrite"] = overwrite
        return BRIDGE.call("place_blocks_batch", params)
    return {"mirrored_blocks_placed": len(created), "total_blocks": len(doc.primary_grid.blocks)}


@mcp.tool()
def se_begin_staging(live_grid: str) -> Dict[str, Any]:
    """Anti-Clang: temporarily freeze/lock a live dynamic grid before performing multi-step structural edits."""
    return BRIDGE.call("begin_staging", _grid_rpc_selector(live_grid))


@mcp.tool()
def se_commit_staging(live_grid: str, keep_static: bool = False) -> Dict[str, Any]:
    """Release Anti-Clang staging lock on a live grid with zeroed velocities."""
    params = _grid_rpc_selector(live_grid)
    params["keep_static"] = keep_static
    return BRIDGE.call("commit_staging", params)


@mcp.tool()
def se_undo(live_grid: str) -> Dict[str, Any]:
    """Undo the previous mutating build/remove/paint step on a live in-game grid (up to 20 steps)."""
    return BRIDGE.call("undo", _grid_rpc_selector(live_grid))


@mcp.tool()
def se_redo(live_grid: str) -> Dict[str, Any]:
    """Redo a previously undone step on a live in-game grid."""
    return BRIDGE.call("redo", _grid_rpc_selector(live_grid))


# ============================================================================
# 5. SMART DOMAIN BUILDERS (WORKS ON BOTH BLUEPRINTS AND LIVE GRIDS!)
# ============================================================================


def _sync_delta_to_live_if_needed(
    live_grid: Optional[str],
    before_count: int,
    doc: BlueprintDocument,
    summary: Dict[str, Any],
    overwrite: bool = True,
) -> Dict[str, Any]:
    if not live_grid:
        return summary
    # Note: smart builders may overwrite doorway/window/vent cells in their own shell, so send all blocks touched or newly added
    new_blocks = doc.primary_grid.blocks[before_count:]
    if new_blocks:
        params = _grid_rpc_selector(live_grid)
        params["blocks"] = [b.to_rpc_dict() for b in new_blocks]
        params["overwrite"] = overwrite
        live_res = BRIDGE.call("place_blocks_batch", params)
        summary["live_sync"] = live_res
    return summary


@mcp.tool()
def se_build_room(
    min_pos: List[int],
    max_pos: List[int],
    heavy_armor: bool = False,
    door_wall: Optional[str] = "Forward",
    add_windows: bool = False,
    add_lights: bool = True,
    add_air_vent: bool = True,
    color_hsv: Optional[List[float]] = None,
    skin_subtype: str = "",
    room_name: str = "Hab Module",
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Construct a complete airtight pressurized room (shell, optional windows, slide door, interior lights, and integrated AirVentFull) on a blueprint or live grid."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    before_ids = {id(b) for b in doc.primary_grid.blocks}
    res = build_room(
        doc.primary_grid,
        CATALOG,
        _parse_vec3i(min_pos),
        _parse_vec3i(max_pos),
        heavy_armor=heavy_armor,
        door_wall=door_wall,
        add_windows=add_windows,
        add_lights=add_lights,
        add_air_vent=add_air_vent,
        color_hsv=_parse_hsv(color_hsv),
        skin_subtype=skin_subtype,
        room_name=room_name,
    )
    if live_grid:
        delta = [b.to_rpc_dict() for b in doc.primary_grid.blocks if id(b) not in before_ids]
        params = _grid_rpc_selector(live_grid)
        params["blocks"] = delta
        params["overwrite"] = True
        res["live_sync"] = BRIDGE.call("place_blocks_batch", params)
    return res


@mcp.tool()
def se_build_airlock(
    origin_pos: List[int],
    forward_dir: str = "Forward",
    color_hsv: Optional[List[float]] = None,
    skin_subtype: str = "",
    airlock_name: str = "Airlock",
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a 3x3x4 2-door depressurizing Large Grid airlock with inner/outer slide doors, AirVentFull, status light, and Event Controller."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    before_ids = {id(b) for b in doc.primary_grid.blocks}
    res = build_airlock(
        doc.primary_grid,
        CATALOG,
        _parse_vec3i(origin_pos),
        forward_dir=forward_dir,
        color_hsv=_parse_hsv(color_hsv),
        skin_subtype=skin_subtype,
        airlock_name=airlock_name,
    )
    if live_grid:
        delta = [b.to_rpc_dict() for b in doc.primary_grid.blocks if id(b) not in before_ids]
        params = _grid_rpc_selector(live_grid)
        params["blocks"] = delta
        params["overwrite"] = True
        res["live_sync"] = BRIDGE.call("place_blocks_batch", params)
    return res


@mcp.tool()
def se_build_hull_shell(
    min_pos: List[int],
    max_pos: List[int],
    heavy_armor: bool = False,
    bevel_top_bottom_edges: bool = True,
    taper_nose_steps: int = 2,
    hollow: bool = True,
    color_hsv: Optional[List[float]] = None,
    skin_subtype: str = "",
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a tapered and beveled spacecraft fuselage or rover body shell (nose oriented toward -Z Forward)."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    before_cnt = len(doc.primary_grid.blocks)
    res = build_hull_shell(
        doc.primary_grid,
        CATALOG,
        _parse_vec3i(min_pos),
        _parse_vec3i(max_pos),
        heavy_armor=heavy_armor,
        bevel_top_bottom_edges=bevel_top_bottom_edges,
        taper_nose_steps=taper_nose_steps,
        hollow=hollow,
        color_hsv=_parse_hsv(color_hsv),
        skin_subtype=skin_subtype,
    )
    return _sync_delta_to_live_if_needed(live_grid, before_cnt, doc, res, overwrite=False)


@mcp.tool()
def se_route_conveyor(
    start_cell: List[int],
    end_cell: List[int],
    color_hsv: Optional[List[float]] = None,
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Automatically route a 3D A* conveyor pipeline through empty cells between two port-adjacent coordinates on a blueprint or live grid."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    before_cnt = len(doc.primary_grid.blocks)
    res = route_conveyor(
        doc.primary_grid,
        CATALOG,
        _parse_vec3i(start_cell),
        _parse_vec3i(end_cell),
        color_hsv=_parse_hsv(color_hsv),
    )
    return _sync_delta_to_live_if_needed(live_grid, before_cnt, doc, res, overwrite=False)


@mcp.tool()
def se_setup_wheel_chassis(
    axle_z_positions: List[int],
    half_width_x: int = 3,
    suspension_y: int = 0,
    wheel_size: str = "3x3",
    gravity_g: float = 1.0,
    color_hsv: Optional[List[float]] = None,
    blueprint_name: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Attach mirrored Left/Right wheel suspensions (1x1, 2x2, 3x3, or 5x5) and wheels tuned for local gravity on a blueprint or live rover grid."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, live_grid=live_grid)
    before_cnt = len(doc.primary_grid.blocks)
    res = setup_wheel_chassis(
        doc,
        CATALOG,
        axle_z_positions=axle_z_positions,
        half_width_x=half_width_x,
        suspension_y=suspension_y,
        wheel_size=wheel_size,
        gravity_g=gravity_g,
        color_hsv=_parse_hsv(color_hsv),
    )
    if live_grid:
        new_susps = doc.primary_grid.blocks[before_cnt:]
        params = _grid_rpc_selector(live_grid)
        params["blocks"] = [b.to_rpc_dict() for b in new_susps]
        params["overwrite"] = True
        BRIDGE.call("place_blocks_batch", params)
        # Trigger live "Add Wheel" action & tune properties on each placed suspension!
        attached_wheels = 0
        for b in new_susps:
            att = BRIDGE.call("attach_subgrid", {**_grid_rpc_selector(live_grid), "block_pos": list(b.min_pos)})
            if att.get("attached"):
                attached_wheels += 1
        res["live_wheels_attached"] = attached_wheels
    return res


# ============================================================================
# 6. SUBGRIDS, TURNKEY TERMINAL, COCKPIT TOOLBARS, LCDs, PROJECTORS & PBs
# ============================================================================


@mcp.tool()
def se_attach_subgrid(
    live_grid: str,
    block_pos: Optional[List[int]] = None,
    block_name: Optional[str] = None,
    small_head: bool = False,
) -> Dict[str, Any]:
    """Spawn and attach the mechanical top part / wheel subgrid on a live Rotor, Hinge, Piston, or Wheel Suspension and return its new subgrid_id."""
    params = _grid_rpc_selector(live_grid)
    if block_pos is not None:
        params["block_pos"] = block_pos
    if block_name:
        params["block_name"] = block_name
    params["small_head"] = small_head
    return BRIDGE.call("attach_subgrid", params)


@mcp.tool()
def se_configure_terminal(
    live_grid: str,
    block_pos: Optional[List[int]] = None,
    block_name: Optional[str] = None,
    new_name: Optional[str] = None,
    custom_data: Optional[str] = None,
    properties: Optional[Dict[str, Any]] = None,
    trigger_action: Optional[str] = None,
    create_group_name: Optional[str] = None,
    group_block_positions: Optional[List[List[int]]] = None,
) -> Dict[str, Any]:
    """Configure live terminal block names, CustomData, properties (float/bool/color), trigger actions, or create Block Groups."""
    params = _grid_rpc_selector(live_grid)
    if block_pos is not None:
        params["block_pos"] = block_pos
    if block_name:
        params["block_name"] = block_name
    if new_name:
        params["new_name"] = new_name
    if custom_data is not None:
        params["custom_data"] = custom_data
    if properties:
        params["properties"] = properties
    if trigger_action:
        params["trigger_action"] = trigger_action
    if create_group_name and group_block_positions:
        params["create_group_name"] = create_group_name
        params["group_block_positions"] = group_block_positions
    return BRIDGE.call("configure_terminal", params)


@mcp.tool()
def se_configure_cockpit_toolbar(
    live_grid: str,
    bindings: List[Dict[str, Any]],
    cockpit_pos: Optional[List[int]] = None,
    cockpit_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Bind block or group actions to Cockpit/Flight Seat toolbar slots 1..9.
    Each binding dict: {'slot': 1..9, 'page': 0, 'action': 'OnOff'|'SwitchLock'|'Reverse'|'Run', 'target_group': '...', 'target_name': '...', 'target_pos': [x,y,z], 'argument': ''}."""
    params = _grid_rpc_selector(live_grid)
    params["bindings"] = bindings
    if cockpit_pos is not None:
        params["cockpit_pos"] = cockpit_pos
    if cockpit_name:
        params["cockpit_name"] = cockpit_name
    return BRIDGE.call("configure_cockpit_toolbar", params)


@mcp.tool()
def se_configure_lcd(
    live_grid: str,
    block_pos: Optional[List[int]] = None,
    block_name: Optional[str] = None,
    surface_index: int = 0,
    text: Optional[str] = None,
    script_name: Optional[str] = None,
    font_size: float = 1.0,
    font_color: Optional[List[int]] = None,
    background_color: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Configure a standalone LCD or Cockpit display panel with custom text OR a built-in script (e.g. 'TSS_ArtificialHorizon', 'TSS_EnergyHydrogen', 'TSS_Velocity')."""
    params = _grid_rpc_selector(live_grid)
    if block_pos is not None:
        params["block_pos"] = block_pos
    if block_name:
        params["block_name"] = block_name
    params["surface_index"] = surface_index
    if text is not None:
        params["text"] = text
        params["font_size"] = font_size
    if script_name:
        params["script_name"] = script_name
    if font_color:
        params["font_color"] = font_color
    if background_color:
        params["background_color"] = background_color
    return BRIDGE.call("configure_lcd", params)


@mcp.tool()
def se_upload_pb_script(
    live_grid: str,
    code: str,
    block_pos: Optional[List[int]] = None,
    block_name: Optional[str] = None,
    run_after_compile: bool = True,
    run_argument: str = "",
) -> Dict[str, Any]:
    """Upload, compile-check, and optionally run a C# Ingame Script on a live Programmable Block."""
    params = _grid_rpc_selector(live_grid)
    params["code"] = code
    params["run_after_compile"] = run_after_compile
    params["run_argument"] = run_argument
    if block_pos is not None:
        params["block_pos"] = block_pos
    if block_name:
        params["block_name"] = block_name
    return BRIDGE.call("upload_pb_script", params)


@mcp.tool()
def se_load_into_projector(
    live_grid: str,
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    projector_pos: Optional[List[int]] = None,
    projector_name: Optional[str] = None,
    offset: Optional[List[int]] = None,
    rotation: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Survival & Creative workflow: save/resolve a blueprint and load it directly into a live in-game Projector block with weld progress tracking."""
    resolved_path = sbc_path
    if not resolved_path:
        if not blueprint_name:
            raise ValueError("Provide blueprint_name or sbc_path.")
        if blueprint_name in WORKSPACES:
            resolved_path = str(WORKSPACES[blueprint_name].save_to_local_blueprints(CFG.local_blueprints_path))
        else:
            candidate = CFG.local_blueprints_path / blueprint_name / "bp.sbc"
            if not candidate.exists():
                raise FileNotFoundError(f"Blueprint not found: {candidate}")
            resolved_path = str(candidate)

    params = _grid_rpc_selector(live_grid)
    params["sbc_path"] = resolved_path
    if projector_pos is not None:
        params["projector_pos"] = projector_pos
    if projector_name:
        params["projector_name"] = projector_name
    if offset is not None:
        params["offset"] = offset
    if rotation is not None:
        params["rotation"] = rotation
    return BRIDGE.call("load_into_projector", params)


# ============================================================================
# 7. ENGINEERING DIAGNOSTICS, SURVIVAL BOM & VISUAL RENDERING
# ============================================================================


@mcp.tool()
def se_analyze_grid(
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    live_grid: Optional[str] = None,
    cargo_fill_kg: float = 0.0,
) -> Dict[str, Any]:
    """Run full engineering diagnostics on a workspace blueprint, .sbc file, OR live in-game grid:
    multi-planet 6-axis TWR, max safe payload, thruster flame damage collisions, power/H2 endurance, conveyor graph islands, and 3D flood-fill airtightness & leak coordinates."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, sbc_path=sbc_path, live_grid=live_grid)
    return analyze_blueprint(doc, CATALOG, cargo_fill_kg=cargo_fill_kg)


@mcp.tool()
def se_calculate_bom(
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Calculate complete Survival Bill of Materials (components, mass/volume, assembler craft time, refined ingots, and raw ore tonnage)."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, sbc_path=sbc_path, live_grid=live_grid)
    return calculate_bom(doc, CATALOG)


@mcp.tool()
def se_render_blueprint_preview(
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    live_grid: Optional[str] = None,
    output_path: Optional[str] = None,
    slice_axis: Optional[str] = None,
    slice_coord: int = 1,
) -> Dict[str, Any]:
    """Render a 4-panel Top/Side/Front/Isometric engineering schematic PNG (or a 2D deck floorplan slice PNG if slice_axis='X'|'Y'|'Z' is set)."""
    doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, sbc_path=sbc_path, live_grid=live_grid)
    renders_dir = PROJECT_ROOT / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)

    if slice_axis:
        out = Path(output_path) if output_path else (renders_dir / f"{doc.name}_slice_{slice_axis.upper()}{slice_coord}.png")
        saved = render_deck_slice_png(doc, out, slice_axis=slice_axis, slice_coord=slice_coord)
        mode = f"deck_slice_{slice_axis.upper()}={slice_coord}"
    else:
        out = Path(output_path) if output_path else (renders_dir / f"{doc.name}_multiview.png")
        saved = render_multiview_png(doc, out)
        mode = "multiview_4panel"

    return {
        "blueprint_name": doc.name,
        "render_mode": mode,
        "png_path": str(saved),
        "bytes": saved.stat().st_size,
    }


@mcp.tool()
def se_capture_viewport(
    output_path: Optional[str] = None,
    allow_spectator_move: bool = False,
    grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Capture a non-intrusive live Space Engineers viewport screenshot. Never moves the camera unless the player is already in Spectator mode AND allow_spectator_move=True."""
    params: Dict[str, Any] = {"allow_spectator_move": allow_spectator_move}
    if output_path:
        params["output_path"] = output_path
    else:
        renders_dir = PROJECT_ROOT / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        params["output_path"] = str(renders_dir / "live_viewport.png")
    if grid:
        params.update(_grid_rpc_selector(grid))
    return BRIDGE.call("capture_viewport", params)


@mcp.tool()
def se_eval_csharp(code: str) -> Dict[str, Any]:
    """Config-gated developer escape hatch: execute a C# method body on the Space Engineers game thread (disabled by default unless allow_unsafe_eval=true in config.json)."""
    if not CFG.allow_unsafe_eval:
        raise PermissionError("se_eval_csharp is disabled by default. Set allow_unsafe_eval=true in config.json to enable.")
    return BRIDGE.call("eval_csharp", {"code": code})


# ============================================================================
# 8. MANUAL CHARACTER CONTROL, BLOCK-BY-BLOCK BUILDING, WELDING & VERIFICATION
# ============================================================================


def _build_temp_doc_from_blocks_list(
    blocks: List[Dict[str, Any]],
    grid_size: str = "Small",
    is_static: bool = False,
    allow_unowned_dlc: bool = False,
    name: str = "ManualBuildPlan",
) -> BlueprintDocument:
    CATALOG.ensure_loaded()
    g = CubeGridModel(display_name=name, grid_size=grid_size, is_static=is_static)
    for item in blocks:
        sub = item.get("subtype") or item.get("subtype_name") or item.get("key", "")
        g.place_block(
            CATALOG,
            sub,
            _parse_vec3i(item["min"]),
            forward=item.get("forward", "Forward"),
            up=item.get("up", "Up"),
            color_hsv=_parse_hsv(item.get("color_hsv")),
            skin_subtype=item.get("skin_subtype", ""),
            custom_name=item.get("custom_name"),
            custom_data=item.get("custom_data"),
            overwrite=True,
            enforce_owned_dlc=not allow_unowned_dlc,
        )
    return BlueprintDocument(name=name, grids=[g])


@mcp.tool()
def se_get_character_state() -> Dict[str, Any]:
    """Get live in-game astronaut character telemetry: position, head aim vector, velocity, jetpack/dampeners/lights/helmet state, health/energy/O2/H2, equipped tool or active CubeBuilder block, and backpack inventory."""
    return BRIDGE.call("get_character_state")


@mcp.tool()
def se_character_control(
    position: Optional[List[float]] = None,
    relative_offset: Optional[List[float]] = None,
    look_at: Optional[List[float]] = None,
    live_grid: Optional[str] = None,
    target_cell: Optional[List[int]] = None,
    move_to_cell_standoff: bool = False,
    standoff_distance: float = 2.0,
    move_mode: str = "fly",
    speed_mps: float = 9.0,
    jetpack: Optional[bool] = None,
    dampeners: Optional[bool] = None,
    lights: Optional[bool] = None,
    helmet: Optional[bool] = None,
    crouch: Optional[bool] = None,
    exit_cockpit: bool = True,
    exit_spectator: bool = True,
) -> Dict[str, Any]:
    """Control the player's in-game astronaut character: toggle jetpack/dampeners/lights/helmet/crouch, exit cockpit/spectator, fly/walk/teleport to world coordinates or relative_offset [right, up, forward], or fly to an unobstructed standoff pose facing target_cell [x,y,z] on live_grid."""
    params: Dict[str, Any] = {
        "move_mode": move_mode,
        "speed_mps": speed_mps,
        "standoff_distance": standoff_distance,
        "move_to_cell_standoff": move_to_cell_standoff,
        "exit_cockpit": exit_cockpit,
        "exit_spectator": exit_spectator,
        "rpc_timeout_sec": 60,
    }
    if position is not None:
        params["position"] = position
    if relative_offset is not None:
        params["relative_offset"] = relative_offset
    if look_at is not None:
        params["look_at"] = look_at
    if live_grid:
        params.update(_grid_rpc_selector(live_grid))
    if target_cell is not None:
        params["target_cell"] = _parse_vec3i(target_cell)
    if jetpack is not None:
        params["jetpack"] = jetpack
    if dampeners is not None:
        params["dampeners"] = dampeners
    if lights is not None:
        params["lights"] = lights
    if helmet is not None:
        params["helmet"] = helmet
    if crouch is not None:
        params["crouch"] = crouch
    return BRIDGE.call("character_control", params, timeout=65.0)


@mcp.tool()
def se_character_equip(
    tool: Optional[str] = None,
    block_subtype: Optional[str] = None,
    ensure_in_inventory: bool = True,
    exit_cockpit: bool = True,
    exit_spectator: bool = True,
) -> Dict[str, Any]:
    """Equip a hand tool on the in-game character ('welder', 'grinder', 'drill', 'hands', or specific subtype like 'Welder4Item') and/or activate a block in the character's CubeBuilder placement planner."""
    params: Dict[str, Any] = {
        "ensure_in_inventory": ensure_in_inventory,
        "exit_cockpit": exit_cockpit,
        "exit_spectator": exit_spectator,
    }
    if tool is not None:
        params["tool"] = tool
    if block_subtype:
        CATALOG.ensure_loaded()
        spec = CATALOG.get_block(block_subtype)
        if spec is not None:
            params["block_type_id"] = spec.type_id
            params["block_subtype"] = spec.subtype_name
        else:
            params["block_subtype"] = block_subtype
    return BRIDGE.call("character_equip", params)


@mcp.tool()
def se_manage_character_inventory(
    action: str = "inspect",
    items: Optional[Dict[str, int]] = None,
    source_grid: Optional[str] = None,
    allow_spawn: bool = True,
) -> Dict[str, Any]:
    """Manage the character's backpack inventory:
    - action='inspect': list items, mass (kg), and volume (L).
    - action='withdraw_from_cargo': pull components (e.g. {'SteelPlate': 50, 'Motor': 10}) from nearby/source_grid cargo containers.
    - action='stock_items': stock components, hand tools ('Welder4Item'), or gas bottles ('HydrogenBottle', 'OxygenBottle') into inventory.
    - action='clear_components': clear leftover components from backpack."""
    params: Dict[str, Any] = {"action": action, "allow_spawn": allow_spawn}
    if items is not None:
        params["items"] = items
    if source_grid:
        params.update(_grid_rpc_selector(source_grid))
    return BRIDGE.call("manage_character_inventory", params)


@mcp.tool()
def se_character_place_block(
    subtype: str,
    min_pos: List[int] = [0, 0, 0],
    forward: str = "Forward",
    up: str = "Up",
    live_grid: Optional[str] = None,
    create_new_grid: bool = False,
    display_name: str = "Manual_Construct",
    is_static: bool = False,
    position: Optional[List[float]] = None,
    color_hsv: Optional[List[float]] = None,
    skin_subtype: str = "",
    custom_name: str = "",
    as_unwelded_frame: bool = True,
    weld_to_full: bool = True,
    weld_ticks: int = 15,
    move_mode: str = "fly",
    fly_speed_mps: float = 10.0,
    require_adjacent: bool = True,
    overwrite: bool = False,
    auto_stock_components: bool = True,
    pull_from_cargo: bool = True,
    stabilize_during_build: bool = True,
    release_stabilization_when_done: bool = False,
    allow_unowned_dlc: bool = False,
) -> Dict[str, Any]:
    """Have the in-game character fly to a clear standoff pose, aim at min_pos, manually place a single block (as an unwelded wireframe skeleton or full block), optionally switch to their welder and weld it to 100% integrity with sparks, and verify live placement.
    Set create_new_grid=True (and omit live_grid) to start a brand-new ship or station grid in front of the character."""
    CATALOG.ensure_loaded()
    spec = CATALOG.get_block(subtype)
    if spec is None:
        raise ValueError(f"Unknown block '{subtype}'. Use se_search_blocks first.")
    if not allow_unowned_dlc and not CATALOG.is_dlc_installed(spec.dlc):
        raise ValueError(f"Block '{spec.key}' requires uninstalled DLC '{spec.dlc}'.")
    if not create_new_grid and not live_grid:
        raise ValueError("Provide live_grid to place onto an existing grid, or set create_new_grid=True to start a new ship/station.")

    block_payload = {
        "type_id": spec.type_id,
        "subtype_name": spec.subtype_name,
        "min": list(_parse_vec3i(min_pos)),
        "forward": forward,
        "up": up,
        "color_hsv": list(_parse_hsv(color_hsv)),
        "skin_subtype": skin_subtype,
        "custom_name": custom_name,
    }
    params: Dict[str, Any] = {
        "blocks": [block_payload],
        "create_new_grid": create_new_grid,
        "display_name": display_name,
        "is_static": is_static,
        "as_unwelded_frame": as_unwelded_frame,
        "weld_to_full": weld_to_full,
        "weld_ticks_per_block": weld_ticks,
        "move_mode": move_mode,
        "fly_speed_mps": fly_speed_mps,
        "require_adjacent": require_adjacent,
        "overwrite": overwrite,
        "auto_stock_components": auto_stock_components,
        "pull_from_cargo": pull_from_cargo,
        "stabilize_during_build": stabilize_during_build,
        "release_stabilization_when_done": release_stabilization_when_done,
        "rpc_timeout_sec": 90,
    }
    if live_grid:
        params.update(_grid_rpc_selector(live_grid))
    if position is not None:
        params["position"] = position
    return BRIDGE.call("character_build_sequence", params, timeout=95.0)


@mcp.tool()
def se_character_weld_blocks(
    live_grid: str,
    positions: Optional[List[List[int]]] = None,
    projector_name: Optional[str] = None,
    projector_pos: Optional[List[int]] = None,
    max_blocks: int = 30,
    move_mode: str = "fly",
    fly_speed_mps: float = 10.0,
    ticks_per_block: int = 12,
    pull_from_cargo: bool = True,
    auto_stock_components: bool = True,
) -> Dict[str, Any]:
    """Have the character equip their hand welder, fly to each target [x,y,z] block (or all incomplete blocks on live_grid, or buildable projected blocks from an active Projector!), transfer components into the stockpile, weld to 100% integrity, and verify."""
    params = _grid_rpc_selector(live_grid)
    if positions is not None:
        params["positions"] = [list(_parse_vec3i(p)) for p in positions]
    if projector_name:
        params["projector_name"] = projector_name
    if projector_pos is not None:
        params["projector_pos"] = list(_parse_vec3i(projector_pos))
    params["max_blocks"] = max_blocks
    params["move_mode"] = move_mode
    params["fly_speed_mps"] = fly_speed_mps
    params["ticks_per_block"] = ticks_per_block
    params["pull_from_cargo"] = pull_from_cargo
    params["auto_stock_components"] = auto_stock_components
    params["rpc_timeout_sec"] = 180
    return BRIDGE.call("character_weld_blocks", params, timeout=185.0)


@mcp.tool()
def se_character_grind_blocks(
    live_grid: str,
    positions: List[List[int]],
    move_mode: str = "fly",
    fly_speed_mps: float = 10.0,
    ticks_per_block: int = 12,
) -> Dict[str, Any]:
    """Have the character equip their angle grinder, fly to each [x,y,z] coordinate on live_grid, grind the blocks down to 0% recovering components into inventory, and remove them."""
    params = _grid_rpc_selector(live_grid)
    params["positions"] = [list(_parse_vec3i(p)) for p in positions]
    params["move_mode"] = move_mode
    params["fly_speed_mps"] = fly_speed_mps
    params["ticks_per_block"] = ticks_per_block
    params["rpc_timeout_sec"] = 180
    return BRIDGE.call("character_grind_blocks", params, timeout=185.0)


@mcp.tool()
def se_verify_build_progress(
    live_grid: str,
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    expected_blocks: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Verify construction & weld progress of a live in-game grid.
    - When blueprint_name, sbc_path, or expected_blocks is provided: verifies every single target block's presence, exact [x,y,z] cell, orientation, and 100% weld integrity, reporting missing blocks (and which ones are structurally buildable right now), half-welded blocks + missing components, and mismatched blocks.
    - When called with only live_grid: inspects every block currently on live_grid and verifies whether 100% of placed blocks are at full weld integrity with zero missing components."""
    CATALOG.ensure_loaded()
    live_state = BRIDGE.call("inspect_grid_build_state", _grid_rpc_selector(live_grid))

    if blueprint_name or sbc_path or expected_blocks:
        if expected_blocks is not None:
            doc = _build_temp_doc_from_blocks_list(
                expected_blocks,
                grid_size=live_state.get("grid_size", "Small"),
                is_static=bool(live_state.get("is_static", False)),
            )
        else:
            doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, sbc_path=sbc_path)
        return verify_grid_against_blueprint(doc, live_state, CATALOG)

    return {
        "grid_id": live_state["grid_id"],
        "grid_name": live_state["display_name"],
        "grid_size": live_state["grid_size"],
        "verified_complete": bool(live_state["all_blocks_welded"]),
        "total_blocks": live_state["total_blocks"],
        "fully_welded_count": live_state["full_integrity_blocks"],
        "incomplete_weld_count": live_state["incomplete_blocks"],
        "overall_integrity_percent": round(100.0 * float(live_state["overall_integrity_ratio"]), 2),
        "total_missing_components": live_state["total_missing_components"],
        "incomplete_blocks": [b for b in live_state["blocks"] if not b["is_full_integrity"]][:100],
    }


@mcp.tool()
def se_character_build_blueprint(
    blueprint_name: Optional[str] = None,
    sbc_path: Optional[str] = None,
    blocks: Optional[List[Dict[str, Any]]] = None,
    grid_size: str = "Small",
    live_grid: Optional[str] = None,
    display_name: Optional[str] = None,
    is_static: Optional[bool] = None,
    position: Optional[List[float]] = None,
    max_blocks: int = 0,
    batch_size: int = 20,
    move_mode: str = "fly",
    fly_speed_mps: float = 12.0,
    as_unwelded_frame: bool = True,
    weld_to_full: bool = True,
    weld_ticks_per_block: int = 8,
    pull_from_cargo: bool = True,
    auto_stock_components: bool = True,
    repair_mismatches: bool = True,
    max_repair_passes: int = 2,
    stabilize_during_build: bool = True,
    release_stabilization_when_complete: bool = True,
    attach_mechanical_subgrids: bool = True,
    allow_unowned_dlc: bool = False,
) -> Dict[str, Any]:
    """Closed-loop manual character ship/rover/base builder:
    Pilots the in-game astronaut character to manually construct and weld a target blueprint (or explicit blocks list) block-by-block:
    1. Computes a 100% structurally connected BFS build order (keel & internal functional blocks before exterior armor/thrusters).
    2. Flies the character around the hull to unobstructed 3D standoff poses, places unwelded construction frames, switches to the hand welder, stocks/transfers components, and welds each block to 100% integrity across 60 Hz simulation ticks.
    3. Runs closed-loop se_verify_build_progress after each batch and automatically performs up to max_repair_passes self-healing passes (grinding mismatched blocks, re-placing missed blocks, and finishing any partial welds) so construction is guaranteed verified."""
    CATALOG.ensure_loaded()
    if blocks is not None:
        doc = _build_temp_doc_from_blocks_list(
            blocks,
            grid_size=grid_size,
            is_static=bool(is_static) if is_static is not None else False,
            allow_unowned_dlc=allow_unowned_dlc,
            name=display_name or "Manual_Ship_Construct",
        )
    else:
        doc = _resolve_blueprint_doc(blueprint_name=blueprint_name, sbc_path=sbc_path)

    if not allow_unowned_dlc:
        for b in doc.primary_grid.blocks:
            spec = CATALOG.get_block(b.key)
            if spec is not None and not CATALOG.is_dlc_installed(spec.dlc):
                raise ValueError(f"Blueprint block '{b.key}' at {b.min_pos} requires uninstalled DLC '{spec.dlc}'.")

    target_name = display_name or doc.name
    target_static = doc.primary_grid.is_static if is_static is None else is_static

    active_grid_selector: Optional[str] = live_grid
    live_occupied_cells: set = set()

    # If resuming onto an existing live_grid, inspect its current state first!
    if active_grid_selector:
        live_state = BRIDGE.call("inspect_grid_build_state", _grid_rpc_selector(active_grid_selector))
        pre_verify = verify_grid_against_blueprint(doc, live_state, CATALOG)
        if repair_mismatches and pre_verify["mismatched_blocks"]:
            grind_Targets = [m["conflicting_min"] for m in pre_verify["mismatched_blocks"]]
            BRIDGE.call(
                "character_grind_blocks",
                {
                    **_grid_rpc_selector(active_grid_selector),
                    "positions": grind_Targets,
                    "move_mode": move_mode,
                    "fly_speed_mps": fly_speed_mps,
                    "ticks_per_block": max(2, weld_ticks_per_block),
                    "rpc_timeout_sec": 180,
                },
                timeout=185.0,
            )
            live_state = BRIDGE.call("inspect_grid_build_state", _grid_rpc_selector(active_grid_selector))

        for lb in live_state.get("blocks", []):
            lmin = lb["min"]
            lmax = lb["max"]
            for x in range(lmin[0], lmax[0] + 1):
                for y in range(lmin[1], lmax[1] + 1):
                    for z in range(lmin[2], lmax[2] + 1):
                        live_occupied_cells.add((x, y, z))

    plan_info = plan_connected_build_order(doc.primary_grid, existing_live_cells=live_occupied_cells)
    ordered_blocks = list(plan_info["ordered_blocks"])
    # Append any disconnected blocks at end (with require_adjacent relaxed only for disconnected blueprint islands)
    disconnected_set = {b.min_pos for b in plan_info["disconnected_blocks"]}
    ordered_blocks.extend(plan_info["disconnected_blocks"])

    limit = len(ordered_blocks) if (max_blocks is None or max_blocks <= 0) else min(len(ordered_blocks), max_blocks)
    target_slice = ordered_blocks[:limit]
    is_full_blueprint_run = limit == len(ordered_blocks)

    chunk_sz = max(1, min(60, batch_size))
    total_placed = 0
    total_welded = 0
    batches_executed = 0
    batch_failures: List[Dict[str, Any]] = []

    for start in range(0, len(target_slice), chunk_sz):
        chunk = target_slice[start : start + chunk_sz]
        rpc_blocks = [b.to_rpc_dict() for b in chunk]
        has_disconnected = any(b.min_pos in disconnected_set for b in chunk)

        req_params: Dict[str, Any] = {
            "blocks": rpc_blocks,
            "create_new_grid": active_grid_selector is None,
            "display_name": target_name,
            "is_static": target_static,
            "move_mode": move_mode,
            "fly_speed_mps": fly_speed_mps,
            "as_unwelded_frame": as_unwelded_frame,
            "weld_to_full": weld_to_full,
            "weld_ticks_per_block": weld_ticks_per_block,
            "require_adjacent": not has_disconnected,
            "overwrite": repair_mismatches,
            "pull_from_cargo": pull_from_cargo,
            "auto_stock_components": auto_stock_components,
            "stabilize_during_build": stabilize_during_build,
            "release_stabilization_when_done": False,
            "rpc_timeout_sec": 240,
        }
        if active_grid_selector is not None:
            req_params.update(_grid_rpc_selector(active_grid_selector))
        elif position is not None:
            req_params["position"] = position

        res = BRIDGE.call("character_build_sequence", req_params, timeout=250.0)
        batches_executed += 1
        total_placed += int(res.get("placed_count", 0))
        total_welded += int(res.get("welded_to_full_count", 0))
        if res.get("failures"):
            batch_failures.extend(res["failures"])
        if active_grid_selector is None and res.get("grid_id"):
            active_grid_selector = str(res["grid_id"])

    if not active_grid_selector:
        raise RuntimeError("Manual build failed to create or resolve a live grid.")

    # Closed-loop verification + automatic self-healing repair passes!
    live_state = BRIDGE.call("inspect_grid_build_state", _grid_rpc_selector(active_grid_selector))
    verification = verify_grid_against_blueprint(doc, live_state, CATALOG)
    repair_passes_run = 0

    while (
        is_full_blueprint_run
        and weld_to_full
        and not verification["verified_complete"]
        and repair_passes_run < max_repair_passes
    ):
        repair_passes_run += 1

        # 1. Grind any wrong/conflicting blocks if allowed
        if repair_mismatches and verification["mismatched_blocks"]:
            BRIDGE.call(
                "character_grind_blocks",
                {
                    **_grid_rpc_selector(active_grid_selector),
                    "positions": [m["conflicting_min"] for m in verification["mismatched_blocks"]],
                    "move_mode": move_mode,
                    "fly_speed_mps": fly_speed_mps,
                    "ticks_per_block": max(2, weld_ticks_per_block),
                    "rpc_timeout_sec": 180,
                },
                timeout=185.0,
            )

        # 2. Weld any incomplete blocks already placed
        if verification["incomplete_blocks"]:
            BRIDGE.call(
                "character_weld_blocks",
                {
                    **_grid_rpc_selector(active_grid_selector),
                    "positions": [ib["min"] for ib in verification["incomplete_blocks"]],
                    "move_mode": move_mode,
                    "fly_speed_mps": fly_speed_mps,
                    "ticks_per_block": max(4, weld_ticks_per_block),
                    "pull_from_cargo": pull_from_cargo,
                    "auto_stock_components": auto_stock_components,
                    "rpc_timeout_sec": 180,
                },
                timeout=185.0,
            )

        # 3. Re-place & weld any remaining missing blocks in connected order
        live_state = BRIDGE.call("inspect_grid_build_state", _grid_rpc_selector(active_grid_selector))
        verification = verify_grid_against_blueprint(doc, live_state, CATALOG)
        if verification["missing_block_count"] > 0:
            present_mins = {
                tuple(int(v) for v in lb["min"])
                for lb in live_state.get("blocks", [])
            }
            still_missing = [b for b in ordered_blocks if b.min_pos not in present_mins]
            if still_missing:
                fix_res = BRIDGE.call(
                    "character_build_sequence",
                    {
                        **_grid_rpc_selector(active_grid_selector),
                        "blocks": [b.to_rpc_dict() for b in still_missing],
                        "create_new_grid": False,
                        "move_mode": move_mode,
                        "fly_speed_mps": fly_speed_mps,
                        "as_unwelded_frame": as_unwelded_frame,
                        "weld_to_full": weld_to_full,
                        "weld_ticks_per_block": weld_ticks_per_block,
                        "require_adjacent": False,
                        "overwrite": repair_mismatches,
                        "pull_from_cargo": pull_from_cargo,
                        "auto_stock_components": auto_stock_components,
                        "stabilize_during_build": stabilize_during_build,
                        "release_stabilization_when_done": False,
                        "rpc_timeout_sec": 240,
                    },
                    timeout=250.0,
                )
                total_placed += int(fix_res.get("placed_count", 0))
                total_welded += int(fix_res.get("welded_to_full_count", 0))

        live_state = BRIDGE.call("inspect_grid_build_state", _grid_rpc_selector(active_grid_selector))
        verification = verify_grid_against_blueprint(doc, live_state, CATALOG)

    # Attach mechanical wheel/rotor/piston top parts if present on welded suspensions/stators
    subgrids_attached = 0
    if attach_mechanical_subgrids and is_full_blueprint_run and verification["verified_complete"]:
        for b in doc.primary_grid.blocks:
            if b.type_id in ("MotorSuspension", "MotorStator", "MotorAdvancedStator", "ExtendedPistonBase"):
                try:
                    att = BRIDGE.call(
                        "attach_subgrid",
                        {**_grid_rpc_selector(active_grid_selector), "block_pos": list(b.min_pos)},
                    )
                    if att.get("attached"):
                        subgrids_attached += 1
                except Exception:
                    pass

    # Release temporary build stabilization once the full ship is verified complete (unless originally static)
    if (
        stabilize_during_build
        and release_stabilization_when_complete
        and not target_static
        and is_full_blueprint_run
        and verification["verified_complete"]
    ):
        BRIDGE.call("commit_staging", {**_grid_rpc_selector(active_grid_selector), "keep_static": False})

    return {
        "grid_id": verification["grid_id"],
        "grid_name": verification["grid_name"],
        "blueprint_name": doc.name,
        "full_blueprint_targeted": is_full_blueprint_run,
        "batches_executed": batches_executed,
        "blocks_placed_this_run": total_placed,
        "blocks_welded_this_run": total_welded,
        "self_healing_repair_passes": repair_passes_run,
        "mechanical_subgrids_attached": subgrids_attached,
        "connected_plan_single_island": plan_info["is_single_connected_component"],
        "initial_batch_failures": batch_failures,
        "verification": verification,
    }


@mcp.tool()
def se_character_enter_cockpit(
    live_grid: Optional[str] = None,
    action: str = "enter",
    cockpit_name: Optional[str] = None,
    cockpit_pos: Optional[List[int]] = None,
    auto_approach: bool = True,
    move_mode: str = "fly",
    speed_mps: float = 8.0,
    max_interact_distance: float = 3.5,
) -> Dict[str, Any]:
    """Survival & Creative Cockpit boarding/exiting tool:
    - action='enter': Walks/flies the astronaut character within interactive reach (<=3.5m) of a functional Cockpit / Flight Seat on live_grid, stows active hand tools, climbs inside (AttachPilot + first-person cockpit camera), and returns full seated cockpit, toolbar, and LCD telemetry.
    - action='exit': Exits the currently occupied Cockpit back to astronaut foot/jetpack control.
    - action='inspect': Inspects the currently occupied Cockpit (or target Cockpit on live_grid), including all bound G-menu toolbar slots and LCD panels."""
    params: Dict[str, Any] = {
        "action": action,
        "auto_approach": auto_approach,
        "move_mode": move_mode,
        "speed_mps": speed_mps,
        "max_interact_distance": max_interact_distance,
        "rpc_timeout_sec": 60,
    }
    if live_grid:
        params.update(_grid_rpc_selector(live_grid))
    if cockpit_name:
        params["cockpit_name"] = cockpit_name
    if cockpit_pos is not None:
        params["cockpit_pos"] = list(_parse_vec3i(cockpit_pos))
    return BRIDGE.call("character_enter_cockpit", params, timeout=65.0)


@mcp.tool()
def se_character_configure_cockpit(
    clear_toolbar_first: bool = False,
    cockpit_new_name: Optional[str] = None,
    cockpit_custom_data: Optional[str] = None,
    cockpit_properties: Optional[Dict[str, Any]] = None,
    groups: Optional[List[Dict[str, Any]]] = None,
    terminal_configs: Optional[List[Dict[str, Any]]] = None,
    lcd_panels: Optional[List[Dict[str, Any]]] = None,
    toolbar_bindings: Optional[List[Dict[str, Any]]] = None,
    live_grid: Optional[str] = None,
) -> Dict[str, Any]:
    """Survival-authentic manual Cockpit & G-menu Toolbar configuration tool:
    Requires the player's astronaut character to be physically seated inside the Cockpit (call se_character_enter_cockpit first!).
    While seated inside the Cockpit, configures:
    - groups: [{'name': 'Thrusters', 'positions': [[x,y,z], ...]}]
    - cockpit_properties: {'MainCockpit': True, 'ControlThrusters': True, 'ControlGyros': True, 'ControlWheels': False, 'DampenersOverride': True, 'HorizonIndicator': True}
    - terminal_configs: [{'block_name': '...', 'new_name': '...', 'properties': {...}, 'trigger_action': '...'}]
    - lcd_panels: [{'surface_index': 0, 'script_name': 'TSS_ArtificialHorizon'}, ...]
    - toolbar_bindings: [{'slot': 1..9, 'page': 0, 'action': 'OnOff'|'SwitchLock'|'Recharge', 'target_group': '...', 'target_name': '...'}]
    Returns the complete live readback of all bound Cockpit toolbar slots, flight flags, and LCD surfaces."""
    params: Dict[str, Any] = {
        "clear_toolbar_first": clear_toolbar_first,
    }
    if live_grid:
        params.update(_grid_rpc_selector(live_grid))
    if cockpit_new_name:
        params["cockpit_new_name"] = cockpit_new_name
    if cockpit_custom_data is not None:
        params["cockpit_custom_data"] = cockpit_custom_data
    if cockpit_properties is not None:
        params["cockpit_properties"] = cockpit_properties
    if groups is not None:
        params["groups"] = groups
    if terminal_configs is not None:
        params["terminal_configs"] = terminal_configs
    if lcd_panels is not None:
        params["lcd_panels"] = lcd_panels
    if toolbar_bindings is not None:
        params["toolbar_bindings"] = toolbar_bindings
    return BRIDGE.call("character_configure_cockpit", params)


@mcp.tool()
def se_character_pilot_action(
    trigger_slot: Optional[int] = None,
    trigger_slots: Optional[List[int]] = None,
    page: int = 0,
    switch_dampeners: bool = False,
    switch_landing_gears: bool = False,
    switch_lights: bool = False,
    switch_thrusters: bool = False,
    switch_handbrake: bool = False,
    switch_reactors: bool = False,
    move_indicator: Optional[List[float]] = None,
    rotation_indicator: Optional[List[float]] = None,
    roll_indicator: float = 0.0,
    duration_ticks: int = 0,
    exit_after: bool = False,
) -> Dict[str, Any]:
    """Operate ship controls manually from the pilot seat while seated inside a Cockpit:
    - trigger_slot / trigger_slots: press G-menu toolbar hotkeys 1..9 on `page` (0-indexed)
    - switch_dampeners (Z), switch_landing_gears (P), switch_lights (L), switch_thrusters, switch_handbrake, switch_reactors (Y)
    - move_indicator [x, y, z] (+X=Right, +Y=Up, -Z=Forward, +Z=Backward) + rotation_indicator [pitch, yaw] + roll_indicator across `duration_ticks` 60 Hz frames for live hover/flight testing!"""
    params: Dict[str, Any] = {
        "page": page,
        "switch_dampeners": switch_dampeners,
        "switch_landing_gears": switch_landing_gears,
        "switch_lights": switch_lights,
        "switch_thrusters": switch_thrusters,
        "switch_handbrake": switch_handbrake,
        "switch_reactors": switch_reactors,
        "roll_indicator": roll_indicator,
        "duration_ticks": duration_ticks,
        "exit_after": exit_after,
        "rpc_timeout_sec": 60,
    }
    if trigger_slot is not None:
        params["trigger_slot"] = trigger_slot
    if trigger_slots is not None:
        params["trigger_slots"] = trigger_slots
    if move_indicator is not None:
        params["move_indicator"] = move_indicator
    if rotation_indicator is not None:
        params["rotation_indicator"] = rotation_indicator
    return BRIDGE.call("character_pilot_action", params, timeout=65.0)


@mcp.tool()
def se_save_world(custom_save_name: Optional[str] = None) -> Dict[str, Any]:
    """Save the currently loaded Space Engineers world session to disk."""
    params: Dict[str, Any] = {}
    if custom_save_name:
        params["custom_save_name"] = custom_save_name
    return BRIDGE.call("save_world", params)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()

