"""Space Engineers 1 Engineering Analyzer & Survival BOM Calculator.

Provides:
- Mass, PCU, Center of Mass, Gyro authority, and Wheel/Landing support check
- Multi-planet 6-axis Thrust-to-Weight Ratio (TWR) & max safe cargo payload
- Thruster flame damage corridor collision detector
- Electrical power balance & Hydrogen/Oxygen tank flight endurance
- Conveyor network connected-components graph audit
- 3D flood-fill airtightness room detector & air-leak breach coordinate locator
- Survival Bill of Materials (Components -> Ingots -> Raw Ores)
"""

from __future__ import annotations

from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

from .blueprint import BlockInstance, BlueprintDocument, CubeGridModel
from .catalog import BlockSpec, SpaceEngineersCatalog
from .orientation import (
    DIRECTION_VECTORS,
    OPPOSITE_DIRECTION,
    Vec3i,
    rotated_size,
)

G0 = 9.81  # m/s^2 per 1.0g in Space Engineers

# Standard Space Engineers planetary & orbital environments: (gravity_g, air_density)
ENVIRONMENTS: Dict[str, Tuple[float, float]] = {
    "space_0g": (0.0, 0.0),
    "moon_025g": (0.25, 0.0),
    "mars_090g": (0.90, 0.75),
    "earthlike_100g": (1.00, 1.00),
    "alien_110g": (1.10, 1.10),
    "pertam_120g": (1.20, 0.85),
}


def thruster_effectiveness(spec: BlockSpec, air_density: float) -> float:
    """Compute SE planetary influence thrust multiplier at `air_density`."""
    if spec.thruster_type == "Atmospheric" and air_density <= spec.min_planetary_influence:
        return 0.0
    if spec.needs_atmosphere_for_influence and air_density <= 0.0:
        return spec.effectiveness_at_min_influence

    lo = spec.min_planetary_influence
    hi = spec.max_planetary_influence
    if hi <= lo:
        t = 1.0 if air_density >= hi else 0.0
    else:
        t = max(0.0, min(1.0, (air_density - lo) / (hi - lo)))
    eff = spec.effectiveness_at_min_influence + t * (
        spec.effectiveness_at_max_influence - spec.effectiveness_at_min_influence
    )
    return max(0.0, eff)


def analyze_blueprint(
    doc: BlueprintDocument,
    catalog: SpaceEngineersCatalog,
    cargo_fill_kg: float = 0.0,
) -> Dict[str, Any]:
    """Run full engineering diagnostics on a BlueprintDocument (main grid + subgrids)."""
    catalog.ensure_loaded()
    main_grid = doc.primary_grid
    cell_m = main_grid.cell_size_meters

    total_mass = 0.0
    total_pcu = 0
    total_blocks = 0
    com_accum = [0.0, 0.0, 0.0]
    cargo_volume_m3 = 0.0
    gyro_count = 0
    gyro_torque = 0.0

    # Power & gas accumulators
    max_power_out_mw = 0.0
    battery_out_mw = 0.0
    reactor_out_mw = 0.0
    h2_engine_out_mw = 0.0
    solar_wind_out_mw = 0.0
    battery_stored_mwh = 0.0
    utility_power_draw_mw = 0.0

    h2_capacity_l = 0.0
    o2_capacity_l = 0.0
    o2_generators = 0

    # Thrusters grouped by push direction (Opposite of BlockOrientation.Forward!)
    thrusters_by_push_dir: Dict[str, List[Tuple[BlockInstance, BlockSpec]]] = {
        d: [] for d in DIRECTION_VECTORS
    }
    electric_thrust_draw_mw = 0.0
    h2_thrust_burn_l_per_s = 0.0
    h2_energy_density = catalog.gas_energy_density.get("Hydrogen", 0.001556)

    unowned_dlc_blocks: Dict[str, str] = {}

    for g_idx, grid in enumerate(doc.grids):
        g_cell_m = grid.cell_size_meters
        for blk in grid.blocks:
            total_blocks += 1
            spec = catalog.get_block(blk.key) or catalog.get_block(blk.subtype_name)
            b_mass = spec.mass if spec else 100.0
            b_pcu = spec.pcu if spec else 1
            total_mass += b_mass
            total_pcu += b_pcu

            if spec and spec.dlc and not catalog.is_dlc_installed(spec.dlc):
                unowned_dlc_blocks[blk.key] = spec.dlc

            # Block center in primary grid coordinates (approximate for subgrids via position offset)
            dx, dy, dz = rotated_size(blk.size, blk.forward, blk.up)
            rel_pos_x = grid.position[0] - main_grid.position[0]
            rel_pos_y = grid.position[1] - main_grid.position[1]
            rel_pos_z = grid.position[2] - main_grid.position[2]
            cx = (blk.min_pos[0] + (dx - 1) * 0.5) * g_cell_m + rel_pos_x
            cy = (blk.min_pos[1] + (dy - 1) * 0.5) * g_cell_m + rel_pos_y
            cz = (blk.min_pos[2] + (dz - 1) * 0.5) * g_cell_m + rel_pos_z
            com_accum[0] += cx * b_mass
            com_accum[1] += cy * b_mass
            com_accum[2] += cz * b_mass

            if spec is None:
                continue

            cargo_volume_m3 += spec.inventory_max_volume

            if spec.type_id == "Gyro":
                gyro_count += 1
                gyro_torque += spec.force_magnitude

            # Power producers
            if spec.max_power_output > 0:
                max_power_out_mw += spec.max_power_output
                if spec.type_id == "BatteryBlock":
                    battery_out_mw += spec.max_power_output
                    battery_stored_mwh += spec.max_stored_power
                elif spec.type_id == "Reactor":
                    reactor_out_mw += spec.max_power_output
                elif spec.type_id == "HydrogenEngine":
                    h2_engine_out_mw += spec.max_power_output
                else:
                    solar_wind_out_mw += spec.max_power_output

            # Gas tanks & generators
            if spec.type_id == "OxygenTank":
                if spec.stored_gas_subtype == "Hydrogen":
                    h2_capacity_l += spec.capacity
                else:
                    o2_capacity_l += spec.capacity
            elif spec.type_id == "OxygenGenerator":
                o2_generators += 1

            # Thrusters (counted on primary grid for directional control)
            if spec.type_id == "Thrust":
                push_dir = OPPOSITE_DIRECTION.get(blk.forward, "Forward")
                if g_idx == 0:
                    thrusters_by_push_dir[push_dir].append((blk, spec))
                if spec.fuel_gas_subtype == "Hydrogen":
                    # L/s = MW / (EnergyDensity_MWh_per_L * 3600 * Efficiency)
                    burn = spec.max_power_consumption / (h2_energy_density * 3600.0 * max(spec.fuel_efficiency, 0.01))
                    h2_thrust_burn_l_per_s += burn
                else:
                    electric_thrust_draw_mw += spec.max_power_consumption
            else:
                utility_power_draw_mw += max(spec.required_power_input, spec.operational_power_consumption)

    loaded_mass = total_mass + max(0.0, cargo_fill_kg)
    com_meters = (
        [round(com_accum[i] / total_mass, 2) for i in range(3)] if total_mass > 0 else [0.0, 0.0, 0.0]
    )
    com_blocks = [round(com_meters[i] / cell_m, 2) for i in range(3)]

    # 1. Multi-planet 6-axis propulsion & TWR matrix
    propulsion_report: Dict[str, Any] = {}
    for env_name, (grav_g, air_dens) in ENVIRONMENTS.items():
        axis_force_n: Dict[str, float] = {}
        axis_twr_dry: Dict[str, float] = {}
        axis_twr_loaded: Dict[str, float] = {}
        weight_dry_n = total_mass * grav_g * G0
        weight_loaded_n = loaded_mass * grav_g * G0

        for push_dir, t_list in thrusters_by_push_dir.items():
            f_sum = sum(spec.force_magnitude * thruster_effectiveness(spec, air_dens) for _, spec in t_list)
            axis_force_n[push_dir] = round(f_sum, 1)
            if grav_g > 0 and weight_dry_n > 0:
                axis_twr_dry[push_dir] = round(f_sum / weight_dry_n, 2)
                axis_twr_loaded[push_dir] = round(f_sum / weight_loaded_n, 2)
            else:
                # In 0g report acceleration in m/s^2 instead
                axis_twr_dry[push_dir] = round(f_sum / max(total_mass, 1.0), 2)
                axis_twr_loaded[push_dir] = round(f_sum / max(loaded_mass, 1.0), 2)

        up_force = axis_force_n.get("Up", 0.0)
        max_hover_mass_kg = round(up_force / (grav_g * G0), 1) if grav_g > 0 else None
        max_safe_cargo_kg = (
            round(max(0.0, (up_force / (grav_g * G0 * 1.15)) - total_mass), 1) if grav_g > 0 else None
        )
        propulsion_report[env_name] = {
            "gravity_g": grav_g,
            "air_density": air_dens,
            "metric": "TWR (ratio >= 1.0 hovers, >= 1.25 safe climb)" if grav_g > 0 else "accel_m_s2",
            "thrust_newtons": axis_force_n,
            "dry": axis_twr_dry,
            "loaded": axis_twr_loaded,
            "can_hover_upright_dry": (up_force >= weight_dry_n) if grav_g > 0 else True,
            "max_hover_total_mass_kg": max_hover_mass_kg,
            "max_safe_cargo_payload_kg_at_15pct_margin": max_safe_cargo_kg,
        }

    # 2. Thruster flame damage collision check on primary grid
    flame_hazards = _check_thruster_flame_damage(main_grid, thrusters_by_push_dir)

    # 3. Conveyor connectivity graph audit on primary grid
    conveyor_audit = _audit_conveyor_network(main_grid, catalog)

    # 4. 3D Airtightness flood-fill & leak coordinate locator (especially meaningful for Large grids / pressurized cabins)
    airtightness_audit = _audit_airtightness(main_grid, catalog)

    # 5. Power & Hydrogen endurance
    peak_power_draw_mw = electric_thrust_draw_mw + utility_power_draw_mw
    battery_full_load_minutes = (
        round((battery_stored_mwh / peak_power_draw_mw) * 60.0, 1)
        if peak_power_draw_mw > 0 and battery_stored_mwh > 0
        else None
    )
    h2_full_burn_minutes = (
        round((h2_capacity_l / h2_thrust_burn_l_per_s) / 60.0, 1)
        if h2_thrust_burn_l_per_s > 0 and h2_capacity_l > 0
        else None
    )

    # 6. Actionable Design Warnings & Recommendations
    warnings: List[str] = []
    if unowned_dlc_blocks:
        warnings.append(
            f"Contains {len(unowned_dlc_blocks)} block type(s) from unowned/uninstalled DLCs: {unowned_dlc_blocks}"
        )
    if not main_grid.is_static:
        if gyro_count == 0:
            warnings.append("Dynamic craft has 0 Gyroscopes — it will not be able to pitch/yaw/roll.")
        if max_power_out_mw <= 0:
            warnings.append("Dynamic craft has 0 MW electrical power output (needs Battery, Reactor, or H2 Engine).")
        elif electric_thrust_draw_mw > max_power_out_mw:
            warnings.append(
                f"Peak electric thruster draw ({electric_thrust_draw_mw:.2f} MW) exceeds total max power output ({max_power_out_mw:.2f} MW) — risk of power overload blackout during multi-axis maneuvers."
            )
        if h2_thrust_burn_l_per_s > 0 and h2_capacity_l <= 0 and o2_generators == 0:
            warnings.append("Craft has Hydrogen Thrusters but no Hydrogen Tank or O2/H2 Generator!")
    if flame_hazards:
        warnings.append(
            f"{len(flame_hazards)} thruster(s) have blocks inside their exhaust flame damage corridor!"
        )
    if conveyor_audit["island_count"] > 1:
        warnings.append(
            f"Conveyor network is split into {conveyor_audit['island_count']} disconnected islands! Check conveyor_network.islands."
        )
    if airtightness_audit["leaking_vents"]:
        warnings.append(
            f"{len(airtightness_audit['leaking_vents'])} Air Vent(s) are exposed to unsealed vacuum leaks! See airtightness.leaking_vents for breach coordinates."
        )

    return {
        "blueprint_name": doc.name,
        "grid_count": len(doc.grids),
        "primary_grid": main_grid.summary(),
        "mass_and_balance": {
            "dry_mass_kg": round(total_mass, 1),
            "loaded_mass_kg": round(loaded_mass, 1),
            "total_blocks": total_blocks,
            "total_pcu": total_pcu,
            "cargo_capacity_m3": round(cargo_volume_m3, 2),
            "center_of_mass_meters": com_meters,
            "center_of_mass_blocks": com_blocks,
            "gyro_count": gyro_count,
            "gyro_torque_nm": round(gyro_torque, 1),
        },
        "power_and_fuel": {
            "max_power_output_mw": round(max_power_out_mw, 3),
            "breakdown_output_mw": {
                "batteries": round(battery_out_mw, 3),
                "reactors": round(reactor_out_mw, 3),
                "hydrogen_engines": round(h2_engine_out_mw, 3),
                "solar_and_wind": round(solar_wind_out_mw, 3),
            },
            "battery_stored_mwh": round(battery_stored_mwh, 3),
            "electric_thruster_peak_mw": round(electric_thrust_draw_mw, 3),
            "utility_and_production_peak_mw": round(utility_power_draw_mw, 3),
            "battery_runtime_at_peak_minutes": battery_full_load_minutes,
            "hydrogen_capacity_liters": round(h2_capacity_l, 1),
            "oxygen_capacity_liters": round(o2_capacity_l, 1),
            "o2_h2_generators": o2_generators,
            "hydrogen_full_thrust_burn_l_per_s": round(h2_thrust_burn_l_per_s, 2),
            "hydrogen_full_burn_endurance_minutes": h2_full_burn_minutes,
        },
        "propulsion_by_environment": propulsion_report,
        "thruster_flame_hazards": flame_hazards,
        "conveyor_network": conveyor_audit,
        "airtightness": airtightness_audit,
        "warnings": warnings,
    }


def _check_thruster_flame_damage(
    grid: CubeGridModel,
    thrusters_by_push_dir: Dict[str, List[Tuple[BlockInstance, BlockSpec]]],
) -> List[Dict[str, Any]]:
    hazards: List[Dict[str, Any]] = []
    for t_list in thrusters_by_push_dir.values():
        for blk, spec in t_list:
            if spec.flame_damage <= 0 or spec.flame_damage_length_scale <= 0:
                continue
            # Flame shoots along blk.forward! Estimate reach in grid cells from nozzle face
            flame_dir = DIRECTION_VECTORS[blk.forward]
            dx, dy, dz = rotated_size(blk.size, blk.forward, blk.up)
            # Estimate flame corridor length in cells (conservative SE rule: ~2-4 cells for small, ~4-7 cells for large)
            nozzle_depth = abs(dx * flame_dir[0]) + abs(dy * flame_dir[1]) + abs(dz * flame_dir[2])
            reach_cells = max(2, int(round(spec.flame_damage_length_scale * nozzle_depth * 1.5)))

            blk_cells = set(blk.cells())
            # Find nozzle frontier cells (cells in blk whose neighbor along flame_dir is outside blk)
            frontier = [
                c
                for c in blk_cells
                if (c[0] + flame_dir[0], c[1] + flame_dir[1], c[2] + flame_dir[2]) not in blk_cells
            ]
            hit_blocks: Dict[str, Vec3i] = {}
            for fc in frontier:
                for step in range(1, reach_cells + 1):
                    probe = (
                        fc[0] + flame_dir[0] * step,
                        fc[1] + flame_dir[1] * step,
                        fc[2] + flame_dir[2] * step,
                    )
                    victim = grid.get_block_at(probe)
                    if victim is not None and victim is not blk:
                        hit_blocks[f"{victim.key}@{victim.min_pos}"] = probe
                        break
            if hit_blocks:
                hazards.append(
                    {
                        "thruster": blk.key,
                        "thruster_min": list(blk.min_pos),
                        "exhaust_direction": blk.forward,
                        "reach_cells_checked": reach_cells,
                        "damaged_blocks": [
                            {"victim": k, "hit_cell": list(v)} for k, v in hit_blocks.items()
                        ],
                    }
                )
    return hazards


def _audit_conveyor_network(grid: CubeGridModel, catalog: SpaceEngineersCatalog) -> Dict[str, Any]:
    conv_blocks: List[BlockInstance] = []
    id_to_blk: Dict[int, BlockInstance] = {}
    cell_to_conv_id: Dict[Vec3i, int] = {}

    for blk in grid.blocks:
        spec = catalog.get_block(blk.key) or catalog.get_block(blk.subtype_name)
        if spec and spec.has_conveyor:
            conv_blocks.append(blk)
            bid = id(blk)
            id_to_blk[bid] = blk
            for c in blk.cells():
                cell_to_conv_id[c] = bid

    if not conv_blocks:
        return {"conveyor_block_count": 0, "island_count": 0, "is_fully_connected": True, "islands": []}

    adj: Dict[int, Set[int]] = {id(b): set() for b in conv_blocks}
    dirs = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    for c, bid in cell_to_conv_id.items():
        for d in dirs:
            nb = (c[0] + d[0], c[1] + d[1], c[2] + d[2])
            nb_id = cell_to_conv_id.get(nb)
            if nb_id is not None and nb_id != bid:
                adj[bid].add(nb_id)
                adj[nb_id].add(bid)

    visited: Set[int] = set()
    islands: List[Dict[str, Any]] = []
    for blk in conv_blocks:
        bid = id(blk)
        if bid in visited:
            continue
        comp: List[BlockInstance] = []
        q = deque([bid])
        visited.add(bid)
        while q:
            cur = q.popleft()
            comp.append(id_to_blk[cur])
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        islands.append(
            {
                "block_count": len(comp),
                "functional_endpoints": [
                    {
                        "block": b.key,
                        "name": b.custom_name,
                        "min": list(b.min_pos),
                    }
                    for b in comp
                    if b.type_id not in ("Conveyor", "ConveyorConnector")
                ][:25],
            }
        )

    islands.sort(key=lambda item: -item["block_count"])
    return {
        "conveyor_block_count": len(conv_blocks),
        "island_count": len(islands),
        "is_fully_connected": len(islands) <= 1,
        "islands": islands,
    }


def _is_block_airtight_barrier(blk: BlockInstance, catalog: SpaceEngineersCatalog) -> bool:
    """Determine if a placed block seals cells against vacuum in our 3D flood-fill."""
    spec = catalog.get_block(blk.key) or catalog.get_block(blk.subtype_name)
    # Doors, SlideDoors, HangarDoors, Windows, Full Armor Cubes, AirVentFull, Batteries, Cargo, etc.
    if blk.type_id in ("Door", "AirtightSlideDoor", "AirtightHangarDoor"):
        return True
    if "Window" in blk.subtype_name or "AirVentFull" in blk.subtype_name:
        return True
    if spec is not None:
        if spec.is_airtight is True:
            return True
        if len(spec.mount_points) >= 6:
            return True
    return False


def _audit_airtightness(grid: CubeGridModel, catalog: SpaceEngineersCatalog) -> Dict[str, Any]:
    if not grid.blocks:
        return {"sealed_room_count": 0, "sealed_rooms": [], "leaking_vents": []}

    bb_min, bb_max = grid.bounding_box()
    # Guard large bounding boxes so flood-fill stays fast (< 250k cells)
    span_x = (bb_max[0] - bb_min[0]) + 3
    span_y = (bb_max[1] - bb_min[1]) + 3
    span_z = (bb_max[2] - bb_min[2]) + 3
    if span_x * span_y * span_z > 300_000:
        return {
            "sealed_room_count": 0,
            "sealed_rooms": [],
            "leaking_vents": [],
            "skipped_reason": "Grid bounding box exceeds 300,000 cells.",
        }

    x0, x1 = bb_min[0] - 1, bb_max[0] + 1
    y0, y1 = bb_min[1] - 1, bb_max[1] + 1
    z0, z1 = bb_min[2] - 1, bb_max[2] + 1

    barrier_cells: Set[Vec3i] = set()
    air_vents: List[Tuple[BlockInstance, Vec3i]] = []

    for blk in grid.blocks:
        if _is_block_airtight_barrier(blk, catalog):
            for c in blk.cells():
                barrier_cells.add(c)
        if blk.type_id == "AirVent":
            # AirVent pressurizes the cell directly in front of its Front face (blk.forward) if AirVentFull,
            # or its own cell if half-block AirVent!
            if "Full" in blk.subtype_name:
                f_vec = DIRECTION_VECTORS[blk.forward]
                target = (blk.min_pos[0] + f_vec[0], blk.min_pos[1] + f_vec[1], blk.min_pos[2] + f_vec[2])
            else:
                target = blk.min_pos
            air_vents.append((blk, target))

    # Flood-fill exterior vacuum starting from (x0, y0, z0)
    exterior: Set[Vec3i] = set()
    start = (x0, y0, z0)
    q = deque([start])
    exterior.add(start)
    dirs = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]

    while q:
        cx, cy, cz = q.popleft()
        for dx, dy, dz in dirs:
            nx, ny, nz = cx + dx, cy + dy, cz + dz
            if x0 <= nx <= x1 and y0 <= ny <= y1 and z0 <= nz <= z1:
                nc = (nx, ny, nz)
                if nc not in exterior and nc not in barrier_cells:
                    exterior.add(nc)
                    q.append(nc)

    # Every non-barrier, non-exterior cell inside [bb_min..bb_max] belongs to a sealed interior pocket!
    visited_interior: Set[Vec3i] = set()
    sealed_rooms: List[Dict[str, Any]] = []
    cell_vol_m3 = grid.cell_size_meters ** 3

    for x in range(bb_min[0], bb_max[0] + 1):
        for y in range(bb_min[1], bb_max[1] + 1):
            for z in range(bb_min[2], bb_max[2] + 1):
                c = (x, y, z)
                if c in barrier_cells or c in exterior or c in visited_interior:
                    continue
                room_cells: Set[Vec3i] = set()
                rq = deque([c])
                visited_interior.add(c)
                while rq:
                    cur = rq.popleft()
                    room_cells.add(cur)
                    for dx, dy, dz in dirs:
                        nb = (cur[0] + dx, cur[1] + dy, cur[2] + dz)
                        if nb not in barrier_cells and nb not in exterior and nb not in visited_interior:
                            visited_interior.add(nb)
                            rq.append(nb)

                rx = [p[0] for p in room_cells]
                ry = [p[1] for p in room_cells]
                rz = [p[2] for p in room_cells]
                serving_vents = [
                    v_blk.custom_name or f"AirVent@{v_blk.min_pos}"
                    for v_blk, v_target in air_vents
                    if v_target in room_cells
                ]
                sealed_rooms.append(
                    {
                        "cell_count": len(room_cells),
                        "volume_m3": round(len(room_cells) * cell_vol_m3, 1),
                        "bounds": {
                            "min": [min(rx), min(ry), min(rz)],
                            "max": [max(rx), max(ry), max(rz)],
                        },
                        "has_air_vent": len(serving_vents) > 0,
                        "air_vents": serving_vents,
                    }
                )

    # Check if any AirVent target cell leaked to exterior vacuum, and trace shortest path to breach!
    leaking_vents: List[Dict[str, Any]] = []
    for v_blk, v_target in air_vents:
        if v_target in exterior:
            breach = _trace_leak_breach(v_target, barrier_cells, bb_min, bb_max)
            leaking_vents.append(
                {
                    "air_vent": v_blk.custom_name or v_blk.key,
                    "vent_position": list(v_blk.min_pos),
                    "sampled_air_cell": list(v_target),
                    "nearest_hull_exit_cell": list(breach) if breach else list(v_target),
                }
            )

    sealed_rooms.sort(key=lambda r: -r["cell_count"])
    return {
        "sealed_room_count": len(sealed_rooms),
        "sealed_rooms": sealed_rooms,
        "leaking_vents": leaking_vents,
    }


def _trace_leak_breach(
    start_cell: Vec3i,
    barrier_cells: Set[Vec3i],
    bb_min: Vec3i,
    bb_max: Vec3i,
) -> Optional[Vec3i]:
    """BFS from a leaking AirVent's air cell to the nearest open cell on the grid's outer bounding surface."""
    dirs = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    q = deque([start_cell])
    seen = {start_cell}
    while q:
        cur = q.popleft()
        if (
            cur[0] <= bb_min[0]
            or cur[0] >= bb_max[0]
            or cur[1] <= bb_min[1]
            or cur[1] >= bb_max[1]
            or cur[2] <= bb_min[2]
            or cur[2] >= bb_max[2]
        ):
            return cur
        for dx, dy, dz in dirs:
            nb = (cur[0] + dx, cur[1] + dy, cur[2] + dz)
            if nb not in seen and nb not in barrier_cells:
                seen.add(nb)
                q.append(nb)
    return None


def calculate_bom(doc: BlueprintDocument, catalog: SpaceEngineersCatalog) -> Dict[str, Any]:
    """Calculate complete Survival Bill of Materials (Components -> Ingots -> Raw Ores)."""
    catalog.ensure_loaded()
    comp_counts: Dict[str, int] = {}
    for grid in doc.grids:
        for blk in grid.blocks:
            spec = catalog.get_block(blk.key) or catalog.get_block(blk.subtype_name)
            if spec is None:
                continue
            for c_sub, cnt in spec.components:
                comp_counts[c_sub] = comp_counts.get(c_sub, 0) + cnt

    ingot_totals: Dict[str, float] = {}
    total_comp_mass = 0.0
    total_comp_vol = 0.0
    total_craft_sec = 0.0
    components_detail: List[Dict[str, Any]] = []

    for c_sub, count in sorted(comp_counts.items(), key=lambda kv: -kv[1]):
        c_info = catalog.components.get(c_sub)
        c_mass = (c_info.mass * count) if c_info else 0.0
        c_vol = (c_info.volume * count) if c_info else 0.0
        c_time = (c_info.production_time_sec * count) if c_info else 0.0
        total_comp_mass += c_mass
        total_comp_vol += c_vol
        total_craft_sec += c_time

        if c_info:
            for ing, amt in c_info.ingot_recipe.items():
                ingot_totals[ing] = ingot_totals.get(ing, 0.0) + amt * count

        components_detail.append(
            {
                "component": c_sub,
                "display_name": c_info.display_name if c_info else c_sub,
                "count": count,
                "mass_kg": round(c_mass, 1),
                "volume_liters": round(c_vol, 1),
            }
        )

    ore_totals: Dict[str, float] = {}
    for ing, kg in ingot_totals.items():
        yield_ratio = catalog.ore_to_ingot_yield.get(ing, 0.7)
        ore_name = "Scrap/Stone" if ing == "Stone" else ing
        ore_totals[ore_name] = round(kg / max(yield_ratio, 0.0001), 1)

    return {
        "blueprint_name": doc.name,
        "total_component_mass_kg": round(total_comp_mass, 1),
        "total_component_volume_liters": round(total_comp_vol, 1),
        "base_assembler_time_seconds": round(total_craft_sec, 1),
        "components": components_detail,
        "ingots_kg": {k: round(v, 2) for k, v in sorted(ingot_totals.items(), key=lambda kv: -kv[1])},
        "raw_ores_kg_at_base_refinery_yield": dict(sorted(ore_totals.items(), key=lambda kv: -kv[1])),
    }
