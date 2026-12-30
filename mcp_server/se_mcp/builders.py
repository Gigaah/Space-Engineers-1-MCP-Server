"""Smart Domain Builders for Space Engineers 1:
- Airtight pressurized rooms & modules (`build_room`)
- Depressurizing 2-door airlocks (`build_airlock`)
- Tapered/beveled ship & rover armor hulls (`build_hull_shell`)
- 3D A* automatic conveyor tube & junction pathfinder (`route_conveyor`)
- Mirrored Left/Right rover wheel suspension chassis + wheel subgrids (`setup_wheel_chassis`)
"""

from __future__ import annotations

import heapq
from typing import Any, Dict, List, Optional, Set, Tuple

from .blueprint import (
    DEFAULT_COLOR_HSV,
    BlockInstance,
    BlueprintDocument,
    CubeGridModel,
)
from .catalog import SpaceEngineersCatalog
from .orientation import DIRECTION_VECTORS, VECTOR_TO_DIRECTION, Vec3i


def _armor_block_key(grid_size: str, heavy: bool = False) -> str:
    if grid_size == "Large":
        return "CubeBlock/LargeHeavyBlockArmorBlock" if heavy else "CubeBlock/LargeBlockArmorBlock"
    return "CubeBlock/SmallHeavyBlockArmorBlock" if heavy else "CubeBlock/SmallBlockArmorBlock"


def _armor_slope_key(grid_size: str, heavy: bool = False) -> str:
    if grid_size == "Large":
        return "CubeBlock/LargeHeavyBlockArmorSlope" if heavy else "CubeBlock/LargeBlockArmorSlope"
    return "CubeBlock/SmallHeavyBlockArmorSlope" if heavy else "CubeBlock/SmallBlockArmorSlope"


def _armor_corner_key(grid_size: str, heavy: bool = False) -> str:
    if grid_size == "Large":
        return "CubeBlock/LargeHeavyBlockArmorCorner" if heavy else "CubeBlock/LargeBlockArmorCorner"
    return "CubeBlock/SmallHeavyBlockArmorCorner" if heavy else "CubeBlock/SmallBlockArmorCorner"


def build_room(
    grid: CubeGridModel,
    catalog: SpaceEngineersCatalog,
    min_pos: Vec3i,
    max_pos: Vec3i,
    heavy_armor: bool = False,
    door_wall: Optional[str] = "Forward",  # "Forward", "Backward", "Left", "Right", or None
    add_windows: bool = False,
    add_lights: bool = True,
    add_air_vent: bool = True,
    color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
    skin_subtype: str = "",
    room_name: str = "Hab Module",
) -> Dict[str, Any]:
    """Build an airtight pressurized room shell with optional door, windows, ceiling lights, and air vent."""
    x0, x1 = sorted((int(min_pos[0]), int(max_pos[0])))
    y0, y1 = sorted((int(min_pos[1]), int(max_pos[1])))
    z0, z1 = sorted((int(min_pos[2]), int(max_pos[2])))

    if (x1 - x0) < 2 or (y1 - y0) < 2 or (z1 - z0) < 2:
        raise ValueError("Room bounding box must be at least 3x3x3 blocks so there is an interior cavity.")

    armor_key = _armor_block_key(grid.grid_size, heavy=heavy_armor)
    placed: List[BlockInstance] = []

    # 1. Hollow airtight armor shell
    placed.extend(
        grid.fill_box(
            catalog,
            armor_key,
            (x0, y0, z0),
            (x1, y1, z1),
            mode="hollow",
            color_hsv=color_hsv,
            skin_subtype=skin_subtype,
            overwrite=False,
        )
    )

    mid_x = (x0 + x1) // 2
    mid_y = y0 + 1  # Floor is y0; walkable doorway is y0 + 1
    mid_z = (z0 + z1) // 2

    # 2. Optional Windows on side walls (Large grid full airtight window cubes: LargeWindowSquare)
    window_positions: List[Vec3i] = []
    if add_windows and grid.grid_size == "Large" and (y1 - y0) >= 3:
        win_y = y0 + 2 if (y1 - y0) >= 4 else y0 + 1
        for z in range(z0 + 2, z1 - 1, 2):
            if door_wall != "Left":
                placed.append(
                    grid.place_block(
                        catalog,
                        "CubeBlock/LargeWindowSquare",
                        (x0, win_y, z),
                        forward="Left",
                        up="Up",
                        color_hsv=color_hsv,
                        overwrite=True,
                    )
                )
                window_positions.append((x0, win_y, z))
            if door_wall != "Right":
                placed.append(
                    grid.place_block(
                        catalog,
                        "CubeBlock/LargeWindowSquare",
                        (x1, win_y, z),
                        forward="Right",
                        up="Up",
                        color_hsv=color_hsv,
                        overwrite=True,
                    )
                )
                window_positions.append((x1, win_y, z))

    # 3. Optional Doorway (Large grid 1x1x1 AirtightSlideDoor)
    door_pos: Optional[Vec3i] = None
    if door_wall and grid.grid_size == "Large":
        wall_map: Dict[str, Tuple[Vec3i, str]] = {
            "Forward": ((mid_x, mid_y, z0), "Forward"),
            "Backward": ((mid_x, mid_y, z1), "Backward"),
            "Left": ((x0, mid_y, mid_z), "Left"),
            "Right": ((x1, mid_y, mid_z), "Right"),
        }
        if door_wall not in wall_map:
            raise ValueError(f"door_wall must be one of {list(wall_map)} or None.")
        d_pos, d_fwd = wall_map[door_wall]
        door_blk = grid.place_block(
            catalog,
            "AirtightSlideDoor/LargeBlockSlideDoor",
            d_pos,
            forward=d_fwd,
            up="Up",
            color_hsv=color_hsv,
            custom_name=f"{room_name} Door",
            overwrite=True,
        )
        placed.append(door_blk)
        door_pos = d_pos

    # 4. Integrated Airtight AirVentFull replacing one ceiling/wall block (so conveyor hooks up cleanly from outside!)
    vent_pos: Optional[Vec3i] = None
    if add_air_vent:
        vent_key = "AirVent/AirVentFull" if grid.grid_size == "Large" else "AirVent/SmallAirVentFull"
        v_pos = (mid_x, y1, mid_z)
        # AirVentFull vents out its Front face -> orient Forward="Down" so the vent grate faces into the room!
        vent_blk = grid.place_block(
            catalog,
            vent_key,
            v_pos,
            forward="Down",
            up="Forward",
            color_hsv=color_hsv,
            custom_name=f"{room_name} Air Vent",
            overwrite=True,
        )
        placed.append(vent_blk)
        vent_pos = v_pos

    # 5. Interior Ceiling Lights inside the cavity (y = y1 - 1)
    light_positions: List[Vec3i] = []
    if add_lights and (y1 - y0) >= 3:
        light_key = "InteriorLight/SmallLight" if grid.grid_size == "Large" else "InteriorLight/SmallBlockSmallLight"
        lx_coords = sorted({x0 + 1, x1 - 1}) if (x1 - x0) >= 4 else [mid_x]
        lz_coords = sorted({z0 + 1, z1 - 1}) if (z1 - z0) >= 4 else [mid_z]
        for lx in lx_coords:
            for lz in lz_coords:
                lp = (lx, y1 - 1, lz)
                if not grid.is_cell_occupied(lp):
                    # SmallLight mounts on its Back face -> Forward="Down" mounts Back onto ceiling (Up)!
                    l_blk = grid.place_block(
                        catalog,
                        light_key,
                        lp,
                        forward="Down",
                        up="Forward",
                        custom_name=f"{room_name} Light",
                    )
                    placed.append(l_blk)
                    light_positions.append(lp)

    return {
        "room_name": room_name,
        "bounds": {"min": [x0, y0, z0], "max": [x1, y1, z1]},
        "interior_bounds": {"min": [x0 + 1, y0 + 1, z0 + 1], "max": [x1 - 1, y1 - 1, z1 - 1]},
        "blocks_placed": len(placed),
        "door_position": list(door_pos) if door_pos else None,
        "air_vent_position": list(vent_pos) if vent_pos else None,
        "air_vent_conveyor_attach_cell": [vent_pos[0], vent_pos[1] + 1, vent_pos[2]] if vent_pos else None,
        "lights_placed": len(light_positions),
        "windows_placed": len(window_positions),
    }


def build_airlock(
    grid: CubeGridModel,
    catalog: SpaceEngineersCatalog,
    origin_pos: Vec3i,
    forward_dir: str = "Forward",
    color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
    skin_subtype: str = "",
    airlock_name: str = "Airlock",
) -> Dict[str, Any]:
    """Build a compact 3-wide x 3-tall x 4-long depressurizing 2-door Large Grid airlock along `forward_dir`.

    Cross-section is 3x3 airtight armor; length is 4 cells from inner door (step 0) to outer door (step 3),
    with a 1x1x2 inner pressurized vestibule, overhead AirVentFull, interior status light, and EventController.
    """
    if grid.grid_size != "Large":
        raise ValueError("build_airlock is designed for Large Grid walkable stations/ships.")
    if forward_dir not in ("Forward", "Backward", "Left", "Right"):
        raise ValueError("forward_dir for build_airlock must be horizontal: Forward, Backward, Left, or Right.")

    f_vec = DIRECTION_VECTORS[forward_dir]
    # Compute orthogonal horizontal right vector: f x Up
    r_vec = (-f_vec[2], 0, f_vec[0])

    def to_world(right_off: int, up_off: int, fwd_step: int) -> Vec3i:
        return (
            origin_pos[0] + right_off * r_vec[0] + fwd_step * f_vec[0],
            origin_pos[1] + up_off,
            origin_pos[2] + right_off * r_vec[2] + fwd_step * f_vec[2],
        )

    armor_key = _armor_block_key("Large", heavy=False)
    placed: List[BlockInstance] = []

    # Build 3x3 tunnel shell across steps 0..3
    for step in range(4):
        for r_off in (-1, 0, 1):
            for u_off in (0, 1, 2):
                # Center walkable channel is r_off == 0, u_off == 1
                if r_off == 0 and u_off == 1:
                    continue
                pos = to_world(r_off, u_off, step)
                placed.append(
                    grid.place_block(
                        catalog,
                        armor_key,
                        pos,
                        color_hsv=color_hsv,
                        skin_subtype=skin_subtype,
                        overwrite=True,
                    )
                )

    inner_door_pos = to_world(0, 1, 0)
    outer_door_pos = to_world(0, 1, 3)

    inner_door = grid.place_block(
        catalog,
        "AirtightSlideDoor/LargeBlockSlideDoor",
        inner_door_pos,
        forward=forward_dir,
        up="Up",
        color_hsv=color_hsv,
        custom_name=f"{airlock_name} - Inner Door",
        overwrite=True,
    )
    outer_door = grid.place_block(
        catalog,
        "AirtightSlideDoor/LargeBlockSlideDoor",
        outer_door_pos,
        forward=forward_dir,
        up="Up",
        color_hsv=color_hsv,
        custom_name=f"{airlock_name} - Outer Door",
        overwrite=True,
        extra_fields={"Open": False},
    )
    placed.extend([inner_door, outer_door])

    # Ceiling AirVentFull at step 1 (u_off = 2) facing Down into vestibule
    vent_pos = to_world(0, 2, 1)
    vent = grid.place_block(
        catalog,
        "AirVent/AirVentFull",
        vent_pos,
        forward="Down",
        up=forward_dir,
        color_hsv=color_hsv,
        custom_name=f"{airlock_name} - Depressurize Vent",
        overwrite=True,
    )
    placed.append(vent)

    # Interior status light inside vestibule at step 2 (u_off = 1, mounted on ceiling)
    # Wait: vestibule walkable cells are (0, 1, 1) and (0, 1, 2). SmallLight has no physics collision!
    light_pos = to_world(0, 1, 2)
    light = grid.place_block(
        catalog,
        "InteriorLight/SmallLight",
        light_pos,
        forward="Down",
        up=forward_dir,
        custom_name=f"{airlock_name} - Status Light",
        overwrite=True,
    )
    placed.append(light)

    # Embed an EventController in side wall at step 1 (r_off = 1, u_off = 2 -> above wall so wall stays airtight!)
    ctrl_pos = to_world(1, 3, 1)
    if not grid.is_cell_occupied(ctrl_pos):
        ctrl = grid.place_block(
            catalog,
            "EventControllerBlock/EventControllerLarge",
            ctrl_pos,
            forward=forward_dir,
            up="Up",
            color_hsv=color_hsv,
            custom_name=f"{airlock_name} - Interlock Controller",
        )
        placed.append(ctrl)

    grid.add_group(f"{airlock_name} Doors", [inner_door_pos, outer_door_pos])

    return {
        "airlock_name": airlock_name,
        "blocks_placed": len(placed),
        "inner_door": list(inner_door_pos),
        "outer_door": list(outer_door_pos),
        "air_vent": list(vent_pos),
        "air_vent_conveyor_port_above": [vent_pos[0], vent_pos[1] + 1, vent_pos[2]],
        "door_group": f"{airlock_name} Doors",
    }


def build_hull_shell(
    grid: CubeGridModel,
    catalog: SpaceEngineersCatalog,
    min_pos: Vec3i,
    max_pos: Vec3i,
    heavy_armor: bool = False,
    bevel_top_bottom_edges: bool = True,
    taper_nose_steps: int = 2,
    hollow: bool = True,
    color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
    skin_subtype: str = "",
) -> Dict[str, Any]:
    """Generate an armored ship fuselage or rover body with beveled longitudinal edges and tapered nose."""
    x0, x1 = sorted((int(min_pos[0]), int(max_pos[0])))
    y0, y1 = sorted((int(min_pos[1]), int(max_pos[1])))
    z0, z1 = sorted((int(min_pos[2]), int(max_pos[2])))

    armor_key = _armor_block_key(grid.grid_size, heavy=heavy_armor)
    slope_key = _armor_slope_key(grid.grid_size, heavy=heavy_armor)
    placed_count = 0

    for z in range(z0, z1 + 1):
        # Nose is toward -Z (Forward in Space Engineers!)
        dist_from_nose = z - z0
        inset = max(0, taper_nose_steps - dist_from_nose)
        cx0 = min(x0 + inset, (x0 + x1) // 2)
        cx1 = max(x1 - inset, (x0 + x1) // 2)
        cy0 = min(y0 + (inset // 2), (y0 + y1) // 2)
        cy1 = max(y1 - (inset // 2), (y0 + y1) // 2)

        for x in range(cx0, cx1 + 1):
            for y in range(cy0, cy1 + 1):
                on_x = x in (cx0, cx1)
                on_y = y in (cy0, cy1)
                on_z = z in (z0, z1) or dist_from_nose < taper_nose_steps

                if hollow and not (on_x or on_y or on_z):
                    continue
                if grid.is_cell_occupied((x, y, z)):
                    continue

                # Bevel outer longitudinal edges along X/Y corners using ArmorSlope
                # Note: LargeBlockArmorSlope solid faces are Back (+Z) and Bottom (-Y); sloped face normals toward Forward+Up.
                if bevel_top_bottom_edges and on_x and on_y and (cx1 - cx0) >= 2 and (cy1 - cy0) >= 2:
                    if x == cx0 and y == cy1:
                        # Top-Left edge: solid faces Right (+X) and Down (-Y) -> Back=+X => Forward=Left, Bottom=-Y => Up=Up
                        grid.place_block(
                            catalog, slope_key, (x, y, z), forward="Left", up="Up", color_hsv=color_hsv, skin_subtype=skin_subtype
                        )
                    elif x == cx1 and y == cy1:
                        # Top-Right edge: solid faces Left (-X) and Down (-Y) -> Back=-X => Forward=Right, Up=Up
                        grid.place_block(
                            catalog, slope_key, (x, y, z), forward="Right", up="Up", color_hsv=color_hsv, skin_subtype=skin_subtype
                        )
                    elif x == cx0 and y == cy0:
                        # Bottom-Left edge: solid faces Right (+X) and Up (+Y) -> Forward=Left, Up=Down
                        grid.place_block(
                            catalog, slope_key, (x, y, z), forward="Left", up="Down", color_hsv=color_hsv, skin_subtype=skin_subtype
                        )
                    else:
                        # Bottom-Right edge: solid faces Left (-X) and Up (+Y) -> Forward=Right, Up=Down
                        grid.place_block(
                            catalog, slope_key, (x, y, z), forward="Right", up="Down", color_hsv=color_hsv, skin_subtype=skin_subtype
                        )
                    placed_count += 1
                else:
                    grid.place_block(
                        catalog, armor_key, (x, y, z), color_hsv=color_hsv, skin_subtype=skin_subtype
                    )
                    placed_count += 1

    return {
        "bounds": {"min": [x0, y0, z0], "max": [x1, y1, z1]},
        "blocks_placed": placed_count,
        "heavy_armor": heavy_armor,
        "taper_nose_steps": taper_nose_steps,
    }


def route_conveyor(
    grid: CubeGridModel,
    catalog: SpaceEngineersCatalog,
    start_cell: Vec3i,
    end_cell: Vec3i,
    use_junctions_at_turns: bool = True,
    search_margin: int = 8,
    color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
) -> Dict[str, Any]:
    """Route a connected 3D conveyor line from `start_cell` to `end_cell` using A* through unoccupied cells.

    `start_cell` and `end_cell` should be the first and last unoccupied cells adjacent to the two functional
    block conveyor ports you want to connect (or if one is already a conveyor block, A* connects right into it).
    """
    s = (int(start_cell[0]), int(start_cell[1]), int(start_cell[2]))
    g = (int(end_cell[0]), int(end_cell[1]), int(end_cell[2]))

    bb_min, bb_max = grid.bounding_box()
    min_x = min(bb_min[0], s[0], g[0]) - search_margin
    max_x = max(bb_max[0], s[0], g[0]) + search_margin
    min_y = min(bb_min[1], s[1], g[1]) - search_margin
    max_y = max(bb_max[1], s[1], g[1]) + search_margin
    min_z = min(bb_min[2], s[2], g[2]) - search_margin
    max_z = max(bb_max[2], s[2], g[2]) + search_margin

    def is_passable(c: Vec3i) -> bool:
        if not (min_x <= c[0] <= max_x and min_y <= c[1] <= max_y and min_z <= c[2] <= max_z):
            return False
        blk = grid.get_block_at(c)
        if blk is None:
            return True
        # Allow starting/ending on an existing conveyor junction
        if c in (s, g) and blk.type_id == "Conveyor":
            return True
        return False

    if not is_passable(s):
        raise ValueError(f"start_cell {s} is already occupied by non-junction block '{grid.get_block_at(s).key}'.")  # type: ignore[union-attr]
    if not is_passable(g):
        raise ValueError(f"end_cell {g} is already occupied by non-junction block '{grid.get_block_at(g).key}'.")  # type: ignore[union-attr]

    def heuristic(a: Vec3i, b: Vec3i) -> int:
        return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])

    neighbors = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    # State includes previous step direction slightly penalizing turns so pipes prefer clean straight runs!
    open_heap: List[Tuple[float, float, Vec3i, Optional[Vec3i]]] = [(float(heuristic(s, g)), 0.0, s, None)]
    came_from: Dict[Vec3i, Optional[Vec3i]] = {s: None}
    g_score: Dict[Vec3i, float] = {s: 0.0}

    found = False
    while open_heap:
        _, cost, curr, prev_dir = heapq.heappop(open_heap)
        if curr == g:
            found = True
            break
        if cost > g_score.get(curr, float("inf")):
            continue
        for d in neighbors:
            nxt = (curr[0] + d[0], curr[1] + d[1], curr[2] + d[2])
            if not is_passable(nxt):
                continue
            turn_penalty = 0.25 if (prev_dir is not None and prev_dir != d) else 0.0
            new_cost = cost + 1.0 + turn_penalty
            if new_cost < g_score.get(nxt, float("inf")):
                g_score[nxt] = new_cost
                came_from[nxt] = curr
                heapq.heappush(open_heap, (new_cost + heuristic(nxt, g), new_cost, nxt, d))

    if not found:
        raise ValueError(f"No unobstructed 3D conveyor path found between {s} and {g} within margin={search_margin}.")

    path: List[Vec3i] = []
    cur: Optional[Vec3i] = g
    while cur is not None:
        path.append(cur)
        cur = came_from[cur]
    path.reverse()

    junc_key = "Conveyor/LargeBlockConveyor" if grid.grid_size == "Large" else "Conveyor/SmallBlockConveyor"
    tube_key = (
        "ConveyorConnector/ConveyorTube"
        if grid.grid_size == "Large"
        else "ConveyorConnector/ConveyorTubeSmall"
    )

    placed_blocks: List[Dict[str, Any]] = []
    for i, cell in enumerate(path):
        if grid.is_cell_occupied(cell):
            continue  # Already an existing conveyor junction endpoint

        # Endpoints and turns get 6-way Conveyor Junctions so they always mate cleanly with any adjacent port face;
        # interior colinear segments get lightweight Straight Conveyor Tubes aligned along the pipe axis!
        is_straight = False
        fwd_dir = "Forward"
        up_dir = "Up"
        if 0 < i < len(path) - 1:
            d_in = (cell[0] - path[i - 1][0], cell[1] - path[i - 1][1], cell[2] - path[i - 1][2])
            d_out = (path[i + 1][0] - cell[0], path[i + 1][1] - cell[1], path[i + 1][2] - cell[2])
            if d_in == d_out:
                is_straight = True
                # ConveyorTube connects along its local Up/Down (Y) or Forward/Back?
                # Wait: let's check ConveyorTube axis! In SE, ConveyorTube connects along local Y (Top/Bottom) or Z (Front/Back)?
                # Using 6-way junction if unsure or checking MountPoints from catalog!
                tube_spec = catalog.get_block(tube_key)
                if tube_spec and len(tube_spec.mount_points) == 2:
                    mp_sides = {mp.side for mp in tube_spec.mount_points}
                    axis_dir_name = VECTOR_TO_DIRECTION[d_in]
                    if mp_sides == {"Front", "Back"}:
                        fwd_dir = axis_dir_name
                        up_dir = "Up" if axis_dir_name not in ("Up", "Down") else "Forward"
                    elif mp_sides == {"Top", "Bottom"}:
                        up_dir = axis_dir_name
                        fwd_dir = "Forward" if axis_dir_name not in ("Forward", "Backward") else "Right"
                    else:
                        is_straight = False
                else:
                    is_straight = False

        chosen_key = tube_key if (is_straight and use_junctions_at_turns) else junc_key
        blk = grid.place_block(
            catalog,
            chosen_key,
            cell,
            forward=fwd_dir,
            up=up_dir,
            color_hsv=color_hsv,
        )
        placed_blocks.append({"cell": list(cell), "block": blk.key, "forward": fwd_dir, "up": up_dir})

    return {
        "path_length": len(path),
        "blocks_placed": len(placed_blocks),
        "path": [list(p) for p in path],
        "placements": placed_blocks,
    }


def setup_wheel_chassis(
    doc: BlueprintDocument,
    catalog: SpaceEngineersCatalog,
    axle_z_positions: List[int],
    half_width_x: int = 3,
    suspension_y: int = 0,
    wheel_size: str = "3x3",  # "1x1", "2x2", "3x3", "5x5"
    gravity_g: float = 1.0,
    color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
) -> Dict[str, Any]:
    """Attach symmetrical Left & Right wheel suspensions (and matching wheel subgrids) at `axle_z_positions`.

    Automatically selects the exact Right (`*Suspension*`) and Left (`*Suspension*mirrored`) blocks, tunes
    front/rear Ackermann steering, power, friction, and suspension strength for `gravity_g`.
    """
    grid = doc.primary_grid
    if wheel_size not in ("1x1", "2x2", "3x3", "5x5"):
        raise ValueError("wheel_size must be '1x1', '2x2', '3x3', or '5x5'.")
    if len(axle_z_positions) < 1:
        raise ValueError("Provide at least one axle Z coordinate (typically 2 or 3 axles).")

    prefix = "SmallSuspension" if grid.grid_size == "Small" else "Suspension"
    right_sub = f"MotorSuspension/{prefix}{wheel_size}"
    right_spec = grid.resolve_block_spec(catalog, right_sub)
    left_sub = f"MotorSuspension/{right_spec.mirroring_block}" if right_spec.mirroring_block else right_sub

    wheel_map_large = {
        "1x1": "Wheel/RealWheel1x1",
        "2x2": "Wheel/RealWheel2x2",
        "3x3": "Wheel/RealWheel",
        "5x5": "Wheel/RealWheel5x5",
    }
    wheel_map_small = {
        "1x1": "Wheel/SmallRealWheel1x1",
        "2x2": "Wheel/SmallRealWheel2x2",
        "3x3": "Wheel/SmallRealWheel",
        "5x5": "Wheel/SmallRealWheel5x5",
    }
    wheel_key = wheel_map_large[wheel_size] if grid.grid_size == "Large" else wheel_map_small[wheel_size]
    wheel_spec = catalog.get_block(wheel_key)

    sorted_z = sorted(axle_z_positions)
    min_z, max_z = sorted_z[0], sorted_z[-1]
    strength = min(100.0, max(8.0, round(18.0 * gravity_g, 1)))

    suspensions_created: List[Dict[str, Any]] = []
    susp_coords: List[Vec3i] = []

    for idx_axle, z_coord in enumerate(sorted_z):
        # Front axles (closer to min_z / -Z) steer; rear axle only steers if >2 axles and rear-steer desired
        is_front = z_coord == min_z and len(sorted_z) >= 2
        steer_override = True if len(sorted_z) == 1 else is_front

        # Right side (+X) and Left side (-X)
        # Note: For 5x5 (size 2x3x2), adjust left min_x by -(size_x - 1) so symmetry around X=0 holds!
        sx = right_spec.size[0]
        right_pos: Vec3i = (half_width_x, suspension_y, z_coord)
        left_pos: Vec3i = (-half_width_x - (sx - 1), suspension_y, z_coord)

        for side_label, pos, sub_key, wheel_out_dir, fwd_orient in [
            ("Right", right_pos, right_sub, (1, 0, 0), "Forward"),
            ("Left", left_pos, left_sub, (-1, 0, 0), "Forward"),
        ]:
            extra = {
                "Steering": steer_override,
                "Propulsion": True,
                "Power": 0.65,
                "Friction": 2.4,
                "Strength": strength / 100.0,
                "Height": -0.3,
            }
            susp_blk = grid.place_block(
                catalog,
                sub_key,
                pos,
                forward=fwd_orient,
                up="Up",
                color_hsv=color_hsv,
                custom_name=f"Wheel Suspension {idx_axle + 1} {side_label}",
                extra_fields=extra,
            )
            susp_coords.append(pos)

            # Create attached Wheel subgrid in BlueprintDocument linked via TopBlockId!
            cell_m = grid.cell_size_meters
            wheel_grid = CubeGridModel(
                display_name=f"{grid.display_name}_Wheel_{idx_axle + 1}_{side_label}",
                grid_size=grid.grid_size,
                is_static=False,
                position=(
                    grid.position[0] + (pos[0] + wheel_out_dir[0] * 1.5) * cell_m,
                    grid.position[1] + pos[1] * cell_m,
                    grid.position[2] + pos[2] * cell_m,
                ),
            )
            if wheel_spec is not None:
                w_blk = wheel_grid.place_block(
                    catalog,
                    wheel_spec.key,
                    (0, 0, 0),
                    forward="Left" if side_label == "Right" else "Right",
                    up="Up",
                    color_hsv=color_hsv,
                )
                susp_blk.top_block_id = w_blk.entity_id
                doc.grids.append(wheel_grid)

            suspensions_created.append(
                {
                    "side": side_label,
                    "axle": idx_axle + 1,
                    "position": list(pos),
                    "subtype": susp_blk.key,
                    "steering": steer_override,
                    "wheel_subgrid": wheel_grid.display_name,
                }
            )

    grid.add_group("Wheels", susp_coords)
    return {
        "wheel_size": wheel_size,
        "axles": len(sorted_z),
        "suspensions_placed": len(suspensions_created),
        "tuned_strength_pct": strength,
        "suspensions": suspensions_created,
    }
