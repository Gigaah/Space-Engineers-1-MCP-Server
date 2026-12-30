"""Schematic, Multi-Angle Isometric/Orthographic, and Deck-Slice PNG Renderer for Space Engineers Grids."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

from .blueprint import BlockInstance, BlueprintDocument, CubeGridModel
from .orientation import Vec3i

RGB = Tuple[int, int, int]

# Color-coded engineering categories so both human engineers and vision LLMs can read schematics immediately
CATEGORY_COLORS: Dict[str, RGB] = {
    "Armor/Structure": (118, 134, 152),
    "Window/Glass": (130, 215, 245),
    "Thruster": (245, 135, 50),
    "Power/Battery": (80, 215, 110),
    "Cargo/Conveyor": (235, 200, 65),
    "Gas/LifeSupport": (65, 175, 235),
    "Control/Cockpit": (185, 110, 245),
    "Door/Airlock": (230, 85, 130),
    "Wheel/Mechanical": (175, 130, 85),
    "Weapon/Tool": (235, 70, 70),
}


def classify_block_category(blk: BlockInstance) -> str:
    tid = blk.type_id
    sub = blk.subtype_name
    if "Window" in sub:
        return "Window/Glass"
    if tid == "Thrust":
        return "Thruster"
    if tid in ("BatteryBlock", "Reactor", "HydrogenEngine", "SolarPanel", "WindTurbine"):
        return "Power/Battery"
    if tid in ("CargoContainer", "Conveyor", "ConveyorConnector", "ConveyorSorter", "ShipConnector", "Collector"):
        return "Cargo/Conveyor"
    if tid in ("OxygenTank", "OxygenGenerator", "AirVent", "MedicalRoom", "CryoChamber"):
        return "Gas/LifeSupport"
    if tid in ("Cockpit", "RemoteControl", "Gyro", "MyProgrammableBlock", "TimerBlock", "EventControllerBlock", "Beacon", "RadioAntenna"):
        return "Control/Cockpit"
    if tid in ("Door", "AirtightSlideDoor", "AirtightHangarDoor"):
        return "Door/Airlock"
    if tid in ("MotorSuspension", "Wheel", "MotorStator", "MotorAdvancedStator", "PistonBase", "ExtendedPistonBase"):
        return "Wheel/Mechanical"
    if "Turret" in tid or "Gun" in tid or "Launcher" in tid or tid in ("Drill", "ShipWelder", "ShipGrinder"):
        return "Weapon/Tool"
    return "Armor/Structure"


def _shade(rgb: RGB, factor: float) -> RGB:
    return (
        max(0, min(255, int(rgb[0] * factor))),
        max(0, min(255, int(rgb[1] * factor))),
        max(0, min(255, int(rgb[2] * factor))),
    )


def render_multiview_png(
    doc: BlueprintDocument,
    output_path: Path,
    width: int = 1400,
    height: int = 960,
) -> Path:
    """Render a 4-quadrant engineering blueprint PNG:
      Top-Left: Top View (X vs Z, Nose -Z UP)
      Top-Right: Isometric 3D Shaded View
      Bottom-Left: Side Elevation (Z vs Y, Nose -Z LEFT, +Y UP)
      Bottom-Right: Front Elevation (X vs Y, +Y UP) + Legend
    """
    grid = doc.primary_grid
    img = Image.new("RGB", (width, height), (14, 22, 34))
    draw = ImageDraw.Draw(img)

    # Background blueprint grid lines
    for gx in range(0, width, 40):
        draw.line([(gx, 0), (gx, height)], fill=(22, 34, 52), width=1)
    for gy in range(0, height, 40):
        draw.line([(0, gy), (width, gy)], fill=(22, 34, 52), width=1)

    # Header bar
    draw.rectangle([0, 0, width, 54], fill=(20, 32, 48), outline=(55, 90, 130))
    bb_min, bb_max = grid.bounding_box()
    dims = [bb_max[i] - bb_min[i] + 1 if grid.blocks else 0 for i in range(3)]
    dims_m = [round(d * grid.cell_size_meters, 1) for d in dims]
    title = (
        f"SPACE ENGINEERS BLUEPRINT: {doc.name}  |  Grid: {grid.grid_size} ({'Static' if grid.is_static else 'Dynamic'})  "
        f"|  Blocks: {len(grid.blocks)} (+{len(doc.grids) - 1} subgrids)  |  Size: {dims[0]}x{dims[1]}x{dims[2]} ({dims_m[0]}m x {dims_m[1]}m x {dims_m[2]}m)"
    )
    draw.text((18, 18), title, fill=(220, 238, 255))

    mid_x = width // 2
    mid_y = (height + 54) // 2
    draw.line([(mid_x, 54), (mid_x, height)], fill=(55, 90, 130), width=2)
    draw.line([(0, mid_y), (width, mid_y)], fill=(55, 90, 130), width=2)

    if not grid.blocks:
        draw.text((width // 2 - 80, height // 2), "EMPTY GRID", fill=(180, 195, 215))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, "PNG")
        return output_path

    # Collect cell -> category color
    cell_colors: Dict[Vec3i, RGB] = {}
    for blk in grid.blocks:
        col = CATEGORY_COLORS[classify_block_category(blk)]
        for c in blk.cells():
            cell_colors[c] = col

    # Also project wheel/subgrid blocks in approximate primary grid space so rovers show their wheels!
    if len(doc.grids) > 1:
        cm = grid.cell_size_meters
        for sub_g in doc.grids[1:]:
            ox = int(round((sub_g.position[0] - grid.position[0]) / cm))
            oy = int(round((sub_g.position[1] - grid.position[1]) / cm))
            oz = int(round((sub_g.position[2] - grid.position[2]) / cm))
            for blk in sub_g.blocks:
                col = CATEGORY_COLORS[classify_block_category(blk)]
                for cx, cy, cz in blk.cells():
                    sc = (cx + ox, cy + oy, cz + oz)
                    if sc not in cell_colors:
                        cell_colors[sc] = col

    all_xs = [c[0] for c in cell_colors]
    all_ys = [c[1] for c in cell_colors]
    all_zs = [c[2] for c in cell_colors]
    x0, x1 = min(all_xs), max(all_xs)
    y0, y1 = min(all_ys), max(all_ys)
    z0, z1 = min(all_zs), max(all_zs)

    # Quadrant 1: TOP VIEW (X horizontal, Z vertical with Forward -Z at top)
    _draw_ortho_panel(
        draw,
        rect=(16, 68, mid_x - 16, mid_y - 16),
        label="TOP VIEW (X right, Forward -Z up)",
        cells=cell_colors,
        u_range=(x0, x1),
        v_range=(z0, z1),
        project=lambda c: (c[0], c[2], c[1]),  # (u=x, v=z, depth=y highest wins)
        invert_v=False,  # z0 (-Z Forward) at top!
    )

    # Quadrant 3: SIDE VIEW (Z horizontal with Forward -Z left, Y vertical with +Y up)
    _draw_ortho_panel(
        draw,
        rect=(16, mid_y + 14, mid_x - 16, height - 16),
        label="SIDE VIEW (Forward -Z left, +Y up)",
        cells=cell_colors,
        u_range=(z0, z1),
        v_range=(y0, y1),
        project=lambda c: (c[2], c[1], c[0]),  # highest X (Right side) wins
        invert_v=True,
    )

    # Quadrant 4: FRONT VIEW (X horizontal, Y vertical with +Y up) + Legend strip
    _draw_ortho_panel(
        draw,
        rect=(mid_x + 16, mid_y + 14, width - 195, height - 16),
        label="FRONT VIEW (X right, +Y up)",
        cells=cell_colors,
        u_range=(x0, x1),
        v_range=(y0, y1),
        project=lambda c: (c[0], c[1], -c[2]),  # closest to -Z (Front) wins
        invert_v=True,
    )

    # Quadrant 2: ISOMETRIC 3D SHADED VIEW
    _draw_isometric_panel(
        draw,
        rect=(mid_x + 16, 68, width - 16, mid_y - 16),
        label="ISOMETRIC 3D VIEW",
        cells=cell_colors,
    )

    # Legend box in bottom-right margin
    lx = width - 182
    ly = mid_y + 22
    draw.rectangle([lx, ly, width - 14, height - 16], fill=(18, 28, 44), outline=(50, 80, 115))
    draw.text((lx + 10, ly + 8), "SYSTEM LEGEND", fill=(200, 225, 250))
    row_y = ly + 30
    for cat_name, rgb in CATEGORY_COLORS.items():
        draw.rectangle([lx + 10, row_y, lx + 24, row_y + 14], fill=rgb, outline=(230, 240, 250))
        draw.text((lx + 30, row_y + 1), cat_name, fill=(190, 210, 230))
        row_y += 22

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, "PNG")
    return output_path


def _draw_ortho_panel(
    draw: ImageDraw.ImageDraw,
    rect: Tuple[int, int, int, int],
    label: str,
    cells: Dict[Vec3i, RGB],
    u_range: Tuple[int, int],
    v_range: Tuple[int, int],
    project,
    invert_v: bool,
) -> None:
    px0, py0, px1, py1 = rect
    draw.text((px0, py0), label, fill=(155, 195, 235))
    py0 += 22
    avail_w = max(40, px1 - px0 - 20)
    avail_h = max(40, py1 - py0 - 20)

    u_span = max(1, u_range[1] - u_range[0] + 1)
    v_span = max(1, v_range[1] - v_range[0] + 1)
    tile = max(3, min(32, avail_w // u_span, avail_h // v_span))

    grid_w = u_span * tile
    grid_h = v_span * tile
    ox = px0 + (avail_w - grid_w) // 2 + 10
    oy = py0 + (avail_h - grid_h) // 2 + 10

    # Painter's buffer: (u, v) -> (best_depth, color)
    proj_map: Dict[Tuple[int, int], Tuple[int, RGB]] = {}
    for c, col in cells.items():
        u, v, depth = project(c)
        prev = proj_map.get((u, v))
        if prev is None or depth >= prev[0]:
            proj_map[(u, v)] = (depth, col)

    for (u, v), (_, col) in proj_map.items():
        iu = u - u_range[0]
        iv = (v_range[1] - v) if invert_v else (v - v_range[0])
        rx = ox + iu * tile
        ry = oy + iv * tile
        outline = _shade(col, 0.55) if tile >= 5 else col
        draw.rectangle([rx, ry, rx + tile - 1, ry + tile - 1], fill=col, outline=outline)


def _draw_isometric_panel(
    draw: ImageDraw.ImageDraw,
    rect: Tuple[int, int, int, int],
    label: str,
    cells: Dict[Vec3i, RGB],
) -> None:
    px0, py0, px1, py1 = rect
    draw.text((px0, py0), label, fill=(155, 195, 235))
    py0 += 20

    # Sort back-to-front in isometric view (looking from Front-Right-Top: -Z, +X, +Y toward origin)
    # Wait: if camera looks from (-Z, +X, +Y), back cells have larger Z, smaller X, smaller Y:
    # Let's project standard iso: screen_x = (x + z) * cos30, screen_y = (z - x) * sin30 - y
    # Camera at (+X, +Y, +Z) looking toward (-X, -Y, -Z): back-to-front order is increasing (x + y + z)!
    sorted_cells = sorted(cells.keys(), key=lambda c: (c[0] + c[1] + c[2], c[1]))

    # Compute unscaled iso bounds
    raw_pts = []
    for x, y, z in sorted_cells:
        sx = (x - z) * 1.0
        sy = (x + z) * 0.5 - y * 1.0
        raw_pts.append((sx, sy))

    min_sx = min(p[0] for p in raw_pts) - 1.5
    max_sx = max(p[0] for p in raw_pts) + 1.5
    min_sy = min(p[1] for p in raw_pts) - 1.5
    max_sy = max(p[1] for p in raw_pts) + 1.5

    avail_w = max(40, px1 - px0 - 20)
    avail_h = max(40, py1 - py0 - 20)
    scale = max(3.0, min(22.0, avail_w / max(1.0, max_sx - min_sx), avail_h / max(1.0, max_sy - min_sy)))

    cx_screen = (px0 + px1) * 0.5
    cy_screen = (py0 + py1) * 0.5
    mid_sx = (min_sx + max_sx) * 0.5
    mid_sy = (min_sy + max_sy) * 0.5

    cell_set = set(cells.keys())
    hw = scale * 1.0
    hh = scale * 0.5

    for x, y, z in sorted_cells:
        # Cull completely interior hidden cubes for huge speed & crispness boost
        if (
            (x + 1, y, z) in cell_set
            and (x, y + 1, z) in cell_set
            and (x, y, z + 1) in cell_set
        ):
            continue
        col = cells[(x, y, z)]
        sx = cx_screen + ((x - z) - mid_sx) * scale
        sy = cy_screen + (((x + z) * 0.5 - y) - mid_sy) * scale

        # Isometric cube faces centered around top vertex (sx, sy - scale)
        top_poly = [
            (sx, sy - scale),
            (sx + hw, sy - hh),
            (sx, sy),
            (sx - hw, sy - hh),
        ]
        left_poly = [
            (sx - hw, sy - hh),
            (sx, sy),
            (sx, sy + scale),
            (sx - hw, sy + hh),
        ]
        right_poly = [
            (sx, sy),
            (sx + hw, sy - hh),
            (sx + hw, sy + hh),
            (sx, sy + scale),
        ]
        edge = _shade(col, 0.35)
        draw.polygon(top_poly, fill=_shade(col, 1.15), outline=edge)
        draw.polygon(left_poly, fill=_shade(col, 0.85), outline=edge)
        draw.polygon(right_poly, fill=_shade(col, 0.65), outline=edge)


def render_deck_slice_png(
    doc: BlueprintDocument,
    output_path: Path,
    slice_axis: str = "Y",
    slice_coord: int = 1,
    width: int = 960,
    height: int = 760,
) -> Path:
    """Render a 2D deck / cross-section slice PNG at `slice_axis == slice_coord` showing interior layout."""
    grid = doc.primary_grid
    axis = slice_axis.upper()
    if axis not in ("X", "Y", "Z"):
        raise ValueError("slice_axis must be 'X', 'Y', or 'Z'.")

    img = Image.new("RGB", (width, height), (14, 22, 34))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, 48], fill=(20, 32, 48), outline=(55, 90, 130))
    draw.text(
        (16, 15),
        f"DECK / CROSS-SECTION SLICE: {doc.name}  |  Plane: {axis} = {slice_coord}  |  Grid: {grid.grid_size}",
        fill=(220, 238, 255),
    )

    bb_min, bb_max = grid.bounding_box()
    if not grid.blocks:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, "PNG")
        return output_path

    if axis == "Y":
        u0, u1 = bb_min[0], bb_max[0]
        v0, v1 = bb_min[2], bb_max[2]
        get_cell = lambda u, v: (u, slice_coord, v)
        invert_v = False  # -Z Forward at top
        axis_hint = "Horizontal: X (Left->Right)  |  Vertical: Z (Forward -Z at Top)"
    elif axis == "X":
        u0, u1 = bb_min[2], bb_max[2]
        v0, v1 = bb_min[1], bb_max[1]
        get_cell = lambda u, v: (slice_coord, v, u)
        invert_v = True
        axis_hint = "Horizontal: Z (Forward -Z at Left)  |  Vertical: Y (+Y Up)"
    else:
        u0, u1 = bb_min[0], bb_max[0]
        v0, v1 = bb_min[1], bb_max[1]
        get_cell = lambda u, v: (u, v, slice_coord)
        invert_v = True
        axis_hint = "Horizontal: X (Left->Right)  |  Vertical: Y (+Y Up)"

    draw.text((16, 56), axis_hint, fill=(155, 195, 235))

    u_span = max(1, u1 - u0 + 1)
    v_span = max(1, v1 - v0 + 1)
    avail_w = width - 80
    avail_h = height - 130
    tile = max(6, min(48, avail_w // u_span, avail_h // v_span))
    ox = 45 + (avail_w - u_span * tile) // 2
    oy = 88 + (avail_h - v_span * tile) // 2

    for u in range(u0, u1 + 1):
        for v in range(v0, v1 + 1):
            iu = u - u0
            iv = (v1 - v) if invert_v else (v - v0)
            rx = ox + iu * tile
            ry = oy + iv * tile
            blk = grid.get_block_at(get_cell(u, v))
            if blk is None:
                draw.rectangle([rx, ry, rx + tile - 1, ry + tile - 1], fill=(22, 33, 48), outline=(34, 50, 72))
            else:
                cat = classify_block_category(blk)
                col = CATEGORY_COLORS[cat]
                draw.rectangle([rx, ry, rx + tile - 1, ry + tile - 1], fill=col, outline=_shade(col, 0.45))
                if tile >= 22:
                    abbr = (blk.subtype_name or blk.type_id)[:3].upper()
                    draw.text((rx + 3, ry + tile // 2 - 5), abbr, fill=(15, 20, 28))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_path, "PNG")
    return output_path
