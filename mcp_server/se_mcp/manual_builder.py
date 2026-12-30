"""Connected manual build-order planning and closed-loop grid verification for Space Engineers 1.

Ensures block-by-block character construction follows structurally connected adjacency waves
(core & internal functional blocks before exterior armor enclosure) and verifies every live
block's placement, orientation, and 100% weld integrity against the target blueprint.
"""

from __future__ import annotations

import heapq
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .blueprint import BlockInstance, BlueprintDocument, CubeGridModel
from .catalog import SpaceEngineersCatalog

Vec3i = Tuple[int, int, int]

NEIGHBOR_OFFSETS: Tuple[Vec3i, ...] = (
    (1, 0, 0),
    (-1, 0, 0),
    (0, 1, 0),
    (0, -1, 0),
    (0, 0, 1),
    (0, 0, -1),
)

SYMMETRIC_FULL_CUBE_SUBTYPES: Set[str] = {
    "LargeBlockArmorBlock",
    "LargeHeavyBlockArmorBlock",
    "SmallBlockArmorBlock",
    "SmallHeavyBlockArmorBlock",
}


def _block_occupied_cells(block: BlockInstance) -> List[Vec3i]:
    return block.cells()


def _adjacent_border_cells(cells: Iterable[Vec3i]) -> Set[Vec3i]:
    cell_set = set(cells)
    border: Set[Vec3i] = set()
    for cx, cy, cz in cell_set:
        for dx, dy, dz in NEIGHBOR_OFFSETS:
            nb = (cx + dx, cy + dy, cz + dz)
            if nb not in cell_set:
                border.add(nb)
    return border


def _block_build_priority_tuple(block: BlockInstance, index_hint: int) -> Tuple[int, int, int, int, int]:
    """Ordering heuristic within the currently buildable connected frontier:
    1. Prefer structural spine / functional internal blocks BEFORE enclosing outer slopes/thrusters
       so the character doesn't seal off interior bays or block lines of sight prematurely.
    2. Build from lower Y (keel/floor) upward, and from centerline (|X|, |Z|) outward.
    """
    tid = block.type_id
    sub = block.subtype_name
    if tid in ("LandingGear", "Cockpit", "RemoteControl"):
        role_rank = 0
    elif tid in (
        "BatteryBlock",
        "Reactor",
        "Gyro",
        "OxygenTank",
        "HydrogenEngine",
        "OxygenGenerator",
        "CargoContainer",
        "Conveyor",
        "ConveyorConnector",
        "MyProgrammableBlock",
        "TimerBlock",
        "Projector",
    ):
        role_rank = 1
    elif tid == "CubeBlock" and ("BlockArmorBlock" in sub):
        role_rank = 2
    elif tid in ("Thrust", "Wheel", "MotorSuspension", "MotorStator", "ExtendedPistonBase"):
        role_rank = 4
    else:
        role_rank = 3

    mx, my, mz = block.min_pos
    radial = abs(mx) + abs(mz)
    return (role_rank, my, radial, abs(mx), index_hint)


def plan_connected_build_order(
    grid_model: CubeGridModel,
    existing_live_cells: Optional[Set[Vec3i]] = None,
    anchor_pos: Optional[Vec3i] = None,
) -> Dict[str, Any]:
    """Compute a structurally connected block-by-block placement sequence via priority BFS.

    Every block in `ordered_blocks` (after block 0 when starting a new grid) is guaranteed to share
    at least one face-adjacent neighbor cell with an already-placed block, unless the input blueprint
    itself contains disconnected floating islands (reported in `disconnected_blocks`).
    """
    blocks = list(grid_model.blocks)
    if not blocks:
        return {"ordered_blocks": [], "disconnected_blocks": [], "is_single_connected_component": True}

    n = len(blocks)
    b_cells: List[Set[Vec3i]] = [set(_block_occupied_cells(b)) for b in blocks]
    b_borders: List[Set[Vec3i]] = [_adjacent_border_cells(c) for c in b_cells]

    cell_owner: Dict[Vec3i, int] = {}
    for idx, cells in enumerate(b_cells):
        for c in cells:
            cell_owner[c] = idx

    adj: List[Set[int]] = [set() for _ in range(n)]
    for idx, border in enumerate(b_borders):
        for bc in border:
            nb_idx = cell_owner.get(bc)
            if nb_idx is not None and nb_idx != idx:
                adj[idx].add(nb_idx)
                adj[nb_idx].add(idx)

    live_cells = set(existing_live_cells or set())
    visited: Set[int] = set()
    heap: List[Tuple[Tuple[int, int, int, int, int], int]] = []

    # Already-occupied cells on the live grid unlock any blueprint block touching or overlapping them
    if live_cells:
        for idx in range(n):
            if (b_cells[idx] & live_cells) or (b_borders[idx] & live_cells):
                visited.add(idx)
                heapq.heappush(heap, (_block_build_priority_tuple(blocks[idx], idx), idx))

    if not heap:
        # Choose seed block: explicit anchor_pos if matched, else lowest/central structural keel block
        seed_idx = 0
        if anchor_pos is not None and anchor_pos in cell_owner:
            seed_idx = cell_owner[anchor_pos]
        else:
            best_seed_key: Optional[Tuple[int, int, int, int]] = None
            for idx, b in enumerate(blocks):
                is_keel_pref = 0 if b.type_id in ("LandingGear", "CubeBlock", "Cockpit") else 1
                mx, my, mz = b.min_pos
                k = (is_keel_pref, abs(mx), my, abs(mz))
                if best_seed_key is None or k < best_seed_key:
                    best_seed_key = k
                    seed_idx = idx
        visited.add(seed_idx)
        heapq.heappush(heap, ((0, 0, 0, 0, seed_idx), seed_idx))

    ordered: List[BlockInstance] = []
    while heap:
        _, cur_idx = heapq.heappop(heap)
        ordered.append(blocks[cur_idx])
        for nb_idx in adj[cur_idx]:
            if nb_idx not in visited:
                visited.add(nb_idx)
                heapq.heappush(heap, (_block_build_priority_tuple(blocks[nb_idx], nb_idx), nb_idx))

    disconnected: List[BlockInstance] = [blocks[i] for i in range(n) if i not in visited]
    return {
        "ordered_blocks": ordered,
        "disconnected_blocks": disconnected,
        "is_single_connected_component": len(disconnected) == 0,
    }


def _blocks_match(expected: BlockInstance, live_entry: Dict[str, Any]) -> Tuple[bool, str]:
    """Check whether a live block at `expected.min_pos` matches subtype and orientation."""
    exp_sub = expected.subtype_name or ""
    live_sub = live_entry.get("subtype_name") or ""
    exp_type = expected.type_id
    live_type = live_entry.get("type_id") or ""

    if exp_sub:
        if exp_sub.lower() != live_sub.lower():
            return False, f"subtype mismatch (expected '{exp_sub}', found '{live_sub}')"
    else:
        if exp_type.lower() != live_type.lower() or live_sub != "":
            return False, f"type mismatch (expected '{exp_type}/', found '{live_type}/{live_sub}')"

    if exp_sub in SYMMETRIC_FULL_CUBE_SUBTYPES:
        return True, "ok"

    live_fwd = live_entry.get("forward", "Forward")
    live_up = live_entry.get("up", "Up")
    if live_fwd != expected.forward or live_up != expected.up:
        return (
            False,
            f"orientation mismatch (expected Forward={expected.forward}, Up={expected.up}; "
            f"found Forward={live_fwd}, Up={live_up})",
        )
    return True, "ok"


def verify_grid_against_blueprint(
    doc: BlueprintDocument,
    live_state: Dict[str, Any],
    catalog: SpaceEngineersCatalog,
) -> Dict[str, Any]:
    """Compare a live grid's per-block inspection against `doc.primary_grid`."""
    expected_blocks = list(doc.primary_grid.blocks)
    live_blocks: List[Dict[str, Any]] = live_state.get("blocks", [])

    live_by_min: Dict[Vec3i, Dict[str, Any]] = {}
    live_cell_to_block: Dict[Vec3i, Dict[str, Any]] = {}
    for lb in live_blocks:
        lmin = tuple(int(v) for v in lb["min"])
        lmax = tuple(int(v) for v in lb["max"])
        live_by_min[lmin] = lb  # type: ignore[index]
        for x in range(lmin[0], lmax[0] + 1):
            for y in range(lmin[1], lmax[1] + 1):
                for z in range(lmin[2], lmax[2] + 1):
                    live_cell_to_block[(x, y, z)] = lb

    matched_live_mins: Set[Vec3i] = set()
    complete_blocks: List[Dict[str, Any]] = []
    incomplete_blocks: List[Dict[str, Any]] = []
    mismatched_blocks: List[Dict[str, Any]] = []
    missing_blocks_models: List[BlockInstance] = []

    remaining_components: Dict[str, int] = {}
    integrity_ratio_sum = 0.0

    def _add_full_block_components(blk: BlockInstance) -> None:
        spec = catalog.get_block(blk.key)
        if spec is not None:
            for comp_entry in spec.components:
                if isinstance(comp_entry, tuple):
                    c_sub, c_cnt = comp_entry[0], int(comp_entry[1])
                else:
                    c_sub, c_cnt = comp_entry.subtype, int(comp_entry.count)
                remaining_components[c_sub] = remaining_components.get(c_sub, 0) + c_cnt

    for eb in expected_blocks:
        emin = eb.min_pos
        eb_cells = _block_occupied_cells(eb)
        lb = live_by_min.get(emin)

        if lb is not None:
            ok, reason = _blocks_match(eb, lb)
            if ok:
                matched_live_mins.add(emin)
                ir = float(lb.get("integrity_ratio", 1.0))
                integrity_ratio_sum += min(1.0, max(0.0, ir))
                if lb.get("is_full_integrity", False):
                    complete_blocks.append(
                        {
                            "min": list(emin),
                            "key": eb.key,
                            "custom_name": lb.get("custom_name"),
                        }
                    )
                else:
                    miss = lb.get("missing_components", {}) or {}
                    for ck, cv in miss.items():
                        remaining_components[ck] = remaining_components.get(ck, 0) + int(cv)
                    incomplete_blocks.append(
                        {
                            "min": list(emin),
                            "key": eb.key,
                            "build_ratio": lb.get("build_ratio", 0.0),
                            "integrity_ratio": ir,
                            "missing_components": miss,
                        }
                    )
                continue
            else:
                mismatched_blocks.append(
                    {
                        "expected_min": list(emin),
                        "expected_key": eb.key,
                        "expected_forward": eb.forward,
                        "expected_up": eb.up,
                        "conflicting_min": lb["min"],
                        "conflicting_key": lb["key"],
                        "reason": reason,
                    }
                )
                _add_full_block_components(eb)
                continue

        # Check if any cell of `eb` is currently blocked by another misplaced multi-cell block on the live grid
        conflicts: List[Dict[str, Any]] = []
        seen_cmins: Set[Vec3i] = set()
        for cell in eb_cells:
            occ = live_cell_to_block.get(cell)
            if occ is not None:
                cmin = tuple(int(v) for v in occ["min"])
                if cmin not in seen_cmins:
                    seen_cmins.add(cmin)  # type: ignore[arg-type]
                    conflicts.append(occ)

        _add_full_block_components(eb)

        if conflicts:
            c0 = conflicts[0]
            mismatched_blocks.append(
                {
                    "expected_min": list(emin),
                    "expected_key": eb.key,
                    "expected_forward": eb.forward,
                    "expected_up": eb.up,
                    "conflicting_min": c0["min"],
                    "conflicting_key": c0["key"],
                    "reason": f"cells overlapped by {c0['key']} at {c0['min']}",
                }
            )
        else:
            missing_blocks_models.append(eb)

    # Identify which missing blocks are immediately buildable (adjacent to existing live cells)
    live_occupied_set = set(live_cell_to_block.keys())
    buildable_now: List[Dict[str, Any]] = []
    waiting_on_neighbors: List[Dict[str, Any]] = []
    for idx, mb in enumerate(missing_blocks_models):
        mb_cells = _block_occupied_cells(mb)
        border = _adjacent_border_cells(mb_cells)
        if not live_occupied_set and idx == 0:
            is_buildable = True
        else:
            is_buildable = bool(border & live_occupied_set)
        entry = {
            "min": list(mb.min_pos),
            "key": mb.key,
            "subtype_name": mb.subtype_name,
            "forward": mb.forward,
            "up": mb.up,
        }
        if is_buildable:
            buildable_now.append(entry)
        else:
            waiting_on_neighbors.append(entry)

    extra_blocks = [
        {"min": lb["min"], "key": lb["key"], "is_full_integrity": lb.get("is_full_integrity", True)}
        for lmin, lb in live_by_min.items()
        if lmin not in matched_live_mins
        and not any(tuple(int(v) for v in m["conflicting_min"]) == lmin for m in mismatched_blocks)
    ]

    total_expected = len(expected_blocks)
    placed_correct = len(complete_blocks) + len(incomplete_blocks)
    placement_pct = round(100.0 * placed_correct / max(1, total_expected), 2) if total_expected > 0 else 100.0
    weld_pct = round(100.0 * integrity_ratio_sum / max(1, total_expected), 2) if total_expected > 0 else 100.0

    verified_complete = (
        total_expected > 0
        and len(complete_blocks) == total_expected
        and len(incomplete_blocks) == 0
        and len(missing_blocks_models) == 0
        and len(mismatched_blocks) == 0
    )

    return {
        "blueprint_name": doc.name,
        "grid_id": live_state.get("grid_id"),
        "grid_name": live_state.get("display_name"),
        "verified_complete": verified_complete,
        "expected_block_count": total_expected,
        "live_total_block_count": live_state.get("total_blocks", len(live_blocks)),
        "placed_correct_count": placed_correct,
        "fully_welded_count": len(complete_blocks),
        "incomplete_weld_count": len(incomplete_blocks),
        "missing_block_count": len(missing_blocks_models),
        "mismatched_block_count": len(mismatched_blocks),
        "extra_unexpected_block_count": len(extra_blocks),
        "placement_progress_percent": placement_pct,
        "weld_completion_percent": weld_pct,
        "remaining_missing_components": remaining_components,
        "incomplete_blocks": incomplete_blocks[:100],
        "mismatched_blocks": mismatched_blocks[:50],
        "next_buildable_missing_blocks": buildable_now[:100],
        "deferred_missing_blocks_count": len(waiting_on_neighbors),
        "extra_unexpected_blocks": extra_blocks[:50],
    }
