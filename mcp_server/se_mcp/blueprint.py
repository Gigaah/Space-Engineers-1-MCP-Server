"""Space Engineers .sbc Blueprint & CubeGrid model, occupancy validator, and XML serializer."""

from __future__ import annotations

import random
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .catalog import BlockSpec, SpaceEngineersCatalog
from .orientation import (
    Vec3i,
    block_max_pos,
    mirror_block_transform,
    occupied_cells,
    validate_orientation,
)

XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XSD_NS = "http://www.w3.org/2001/XMLSchema"
ET.register_namespace("xsi", XSI_NS)
ET.register_namespace("xsd", XSD_NS)

# Default Space Engineers armor grey ColorMaskHSV
DEFAULT_COLOR_HSV: Tuple[float, float, float] = (0.0, -0.8, 0.0)


def _new_entity_id() -> int:
    return random.randint(72057594037927936, 144115188075855871)


@dataclass
class BlockInstance:
    type_id: str
    subtype_name: str
    xsi_type: str
    min_pos: Vec3i
    forward: str = "Forward"
    up: str = "Up"
    size: Vec3i = (1, 1, 1)
    color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV
    skin_subtype: str = ""
    custom_name: Optional[str] = None
    custom_data: Optional[str] = None
    entity_id: int = field(default_factory=_new_entity_id)
    top_block_id: Optional[int] = None  # Links MechanicalConnectionBlock (Rotor/Piston/Hinge/Suspension) -> subgrid top block
    program_code: Optional[str] = None  # Programmable Block C# script
    extra_fields: Dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.type_id}/{self.subtype_name}"

    def cells(self) -> List[Vec3i]:
        return occupied_cells(self.min_pos, self.size, self.forward, self.up)

    def max_pos(self) -> Vec3i:
        return block_max_pos(self.min_pos, self.size, self.forward, self.up)

    def to_rpc_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "type_id": self.type_id,
            "subtype_name": self.subtype_name,
            "xsi_type": self.xsi_type,
            "min": list(self.min_pos),
            "forward": self.forward,
            "up": self.up,
            "color_hsv": list(self.color_hsv),
        }
        if self.skin_subtype:
            d["skin_subtype"] = self.skin_subtype
        if self.custom_name:
            d["custom_name"] = self.custom_name
        if self.custom_data:
            d["custom_data"] = self.custom_data
        if self.program_code:
            d["program_code"] = self.program_code
        if self.extra_fields:
            d["extra_fields"] = self.extra_fields
        return d


class CubeGridModel:
    """In-memory representation of a Space Engineers `MyObjectBuilder_CubeGrid` with cell collision tracking."""

    def __init__(
        self,
        display_name: str = "AI_Construct",
        grid_size: str = "Large",
        is_static: bool = False,
        position: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        forward_vec: Tuple[float, float, float] = (0.0, 0.0, -1.0),
        up_vec: Tuple[float, float, float] = (0.0, 1.0, 0.0),
        entity_id: Optional[int] = None,
    ) -> None:
        if grid_size not in ("Large", "Small"):
            raise ValueError(f"grid_size must be 'Large' or 'Small', got '{grid_size}'")
        self.display_name = display_name
        self.grid_size = grid_size
        self.is_static = is_static
        self.position = position
        self.forward_vec = forward_vec
        self.up_vec = up_vec
        self.entity_id = entity_id or _new_entity_id()
        self.blocks: List[BlockInstance] = []
        self._cell_to_block: Dict[Vec3i, BlockInstance] = {}
        self.block_groups: Dict[str, List[Vec3i]] = {}

    @property
    def cell_size_meters(self) -> float:
        return 2.5 if self.grid_size == "Large" else 0.5

    def is_cell_occupied(self, cell: Vec3i) -> bool:
        return cell in self._cell_to_block

    def get_block_at(self, cell: Vec3i) -> Optional[BlockInstance]:
        return self._cell_to_block.get(cell)

    def bounding_box(self) -> Tuple[Vec3i, Vec3i]:
        if not self._cell_to_block:
            return ((0, 0, 0), (0, 0, 0))
        xs = [c[0] for c in self._cell_to_block]
        ys = [c[1] for c in self._cell_to_block]
        zs = [c[2] for c in self._cell_to_block]
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def resolve_block_spec(
        self,
        catalog: SpaceEngineersCatalog,
        subtype_or_key: str,
        enforce_owned_dlc: bool = True,
    ) -> BlockSpec:
        spec = catalog.get_block(subtype_or_key)
        if spec is None:
            raise ValueError(
                f"Unknown Space Engineers block '{subtype_or_key}'. Use se_search_blocks to look up valid SubtypeName or TypeId/SubtypeName."
            )
        if spec.cube_size.lower() != self.grid_size.lower():
            raise ValueError(
                f"Grid size mismatch: block '{spec.key}' ({spec.display_name}) is for '{spec.cube_size}' grids, "
                f"but target grid '{self.display_name}' is '{self.grid_size}'."
            )
        if enforce_owned_dlc and not catalog.is_dlc_installed(spec.dlc):
            raise ValueError(
                f"Block '{spec.key}' requires uninstalled/unowned DLC '{spec.dlc}'. "
                f"Choose a vanilla/owned-DLC alternative or pass allow_unowned_dlc=True."
            )
        return spec

    def place_block(
        self,
        catalog: SpaceEngineersCatalog,
        subtype_or_key: str,
        min_pos: Vec3i,
        forward: str = "Forward",
        up: str = "Up",
        color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
        skin_subtype: str = "",
        custom_name: Optional[str] = None,
        custom_data: Optional[str] = None,
        overwrite: bool = False,
        enforce_owned_dlc: bool = True,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> BlockInstance:
        validate_orientation(forward, up)
        spec = self.resolve_block_spec(catalog, subtype_or_key, enforce_owned_dlc=enforce_owned_dlc)
        target_cells = occupied_cells(min_pos, spec.size, forward, up)

        conflicts = list(
            {id(self._cell_to_block[c]): self._cell_to_block[c] for c in target_cells if c in self._cell_to_block}.values()
        )
        if conflicts:
            if not overwrite:
                first_cell = next(c for c in target_cells if c in self._cell_to_block)
                existing = self._cell_to_block[first_cell]
                raise ValueError(
                    f"Cell collision at {first_cell}: cannot place '{spec.key}' at {min_pos} because '{existing.key}' "
                    f"(min={existing.min_pos}) already occupies that space."
                )
            for old_blk in conflicts:
                self._remove_instance(old_blk)

        inst = BlockInstance(
            type_id=spec.type_id,
            subtype_name=spec.subtype_name,
            xsi_type=spec.xsi_type,
            min_pos=tuple(int(v) for v in min_pos),  # type: ignore[arg-type]
            forward=forward,
            up=up,
            size=spec.size,
            color_hsv=(float(color_hsv[0]), float(color_hsv[1]), float(color_hsv[2])),
            skin_subtype=skin_subtype,
            custom_name=custom_name,
            custom_data=custom_data,
            extra_fields=dict(extra_fields) if extra_fields else {},
        )
        self.blocks.append(inst)
        for c in target_cells:
            self._cell_to_block[c] = inst
        return inst

    def add_raw_instance(self, inst: BlockInstance) -> None:
        self.blocks.append(inst)
        for c in inst.cells():
            self._cell_to_block[c] = inst

    def _remove_instance(self, inst: BlockInstance) -> None:
        for c in inst.cells():
            if self._cell_to_block.get(c) is inst:
                del self._cell_to_block[c]
        if inst in self.blocks:
            self.blocks.remove(inst)

    def remove_at(self, positions: Iterable[Vec3i]) -> int:
        to_remove: List[BlockInstance] = []
        seen: Set[int] = set()
        for pos in positions:
            blk = self._cell_to_block.get((int(pos[0]), int(pos[1]), int(pos[2])))
            if blk is not None and id(blk) not in seen:
                seen.add(id(blk))
                to_remove.append(blk)
        for blk in to_remove:
            self._remove_instance(blk)
        return len(to_remove)

    def remove_box(self, min_pos: Vec3i, max_pos: Vec3i, subtype_filter: Optional[str] = None) -> int:
        x0, x1 = sorted((int(min_pos[0]), int(max_pos[0])))
        y0, y1 = sorted((int(min_pos[1]), int(max_pos[1])))
        z0, z1 = sorted((int(min_pos[2]), int(max_pos[2])))
        targets: List[BlockInstance] = []
        seen: Set[int] = set()
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                for z in range(z0, z1 + 1):
                    blk = self._cell_to_block.get((x, y, z))
                    if blk is not None and id(blk) not in seen:
                        if subtype_filter and subtype_filter.lower() not in blk.key.lower():
                            continue
                        seen.add(id(blk))
                        targets.append(blk)
        for blk in targets:
            self._remove_instance(blk)
        return len(targets)

    def fill_box(
        self,
        catalog: SpaceEngineersCatalog,
        subtype_or_key: str,
        min_pos: Vec3i,
        max_pos: Vec3i,
        mode: str = "solid",  # "solid", "hollow", "frame"
        forward: str = "Forward",
        up: str = "Up",
        color_hsv: Tuple[float, float, float] = DEFAULT_COLOR_HSV,
        skin_subtype: str = "",
        overwrite: bool = False,
        skip_occupied: bool = True,
        enforce_owned_dlc: bool = True,
    ) -> List[BlockInstance]:
        x0, x1 = sorted((int(min_pos[0]), int(max_pos[0])))
        y0, y1 = sorted((int(min_pos[1]), int(max_pos[1])))
        z0, z1 = sorted((int(min_pos[2]), int(max_pos[2])))
        spec = self.resolve_block_spec(catalog, subtype_or_key, enforce_owned_dlc=enforce_owned_dlc)
        if spec.size != (1, 1, 1):
            raise ValueError(f"fill_box requires a 1x1x1 block, but '{spec.key}' has size {spec.size}.")

        placed: List[BlockInstance] = []
        for x in range(x0, x1 + 1):
            on_x = x in (x0, x1)
            for y in range(y0, y1 + 1):
                on_y = y in (y0, y1)
                for z in range(z0, z1 + 1):
                    on_z = z in (z0, z1)
                    boundary_count = int(on_x) + int(on_y) + int(on_z)
                    if mode == "hollow" and boundary_count == 0:
                        continue
                    if mode == "frame" and boundary_count < 2:
                        continue
                    if skip_occupied and not overwrite and self.is_cell_occupied((x, y, z)):
                        continue
                    inst = self.place_block(
                        catalog,
                        spec.key,
                        (x, y, z),
                        forward=forward,
                        up=up,
                        color_hsv=color_hsv,
                        skin_subtype=skin_subtype,
                        overwrite=overwrite,
                        enforce_owned_dlc=enforce_owned_dlc,
                    )
                    placed.append(inst)
        return placed

    def paint_region(
        self,
        min_pos: Vec3i,
        max_pos: Vec3i,
        color_hsv: Optional[Tuple[float, float, float]] = None,
        skin_subtype: Optional[str] = None,
    ) -> int:
        x0, x1 = sorted((int(min_pos[0]), int(max_pos[0])))
        y0, y1 = sorted((int(min_pos[1]), int(max_pos[1])))
        z0, z1 = sorted((int(min_pos[2]), int(max_pos[2])))
        painted: Set[int] = set()
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                for z in range(z0, z1 + 1):
                    blk = self._cell_to_block.get((x, y, z))
                    if blk is not None and id(blk) not in painted:
                        painted.add(id(blk))
                        if color_hsv is not None:
                            blk.color_hsv = (float(color_hsv[0]), float(color_hsv[1]), float(color_hsv[2]))
                        if skin_subtype is not None:
                            blk.skin_subtype = skin_subtype
        return len(painted)

    def mirror_region(
        self,
        catalog: SpaceEngineersCatalog,
        plane_axis: str,
        plane_coord: float,
        source_min: Optional[Vec3i] = None,
        source_max: Optional[Vec3i] = None,
        overwrite: bool = False,
    ) -> List[BlockInstance]:
        axis_up = plane_axis.upper()
        idx = {"X": 0, "Y": 1, "Z": 2}[axis_up]
        bb_min, bb_max = self.bounding_box()
        s_min = source_min or bb_min
        s_max = source_max or bb_max

        x0, x1 = sorted((int(s_min[0]), int(s_max[0])))
        y0, y1 = sorted((int(s_min[1]), int(s_max[1])))
        z0, z1 = sorted((int(s_min[2]), int(s_max[2])))

        candidates: List[BlockInstance] = []
        for blk in list(self.blocks):
            bx, by, bz = blk.min_pos
            if x0 <= bx <= x1 and y0 <= by <= y1 and z0 <= bz <= z1:
                candidates.append(blk)

        created: List[BlockInstance] = []
        for blk in candidates:
            spec = catalog.get_block(blk.key) or catalog.get_block(blk.subtype_name)
            mirror_sub = spec.mirroring_block if (spec and spec.mirroring_block) else blk.key
            mirror_mode: Optional[str] = None
            if spec:
                mirror_mode = {"X": spec.mirroring_x, "Y": spec.mirroring_y, "Z": spec.mirroring_z}[axis_up]

            new_min, new_f, new_u = mirror_block_transform(
                blk.min_pos,
                blk.size,
                blk.forward,
                blk.up,
                axis_up,
                plane_coord,
                mirror_mode=mirror_mode,
            )
            # Skip blocks lying identically on the mirror plane itself
            if new_min == blk.min_pos:
                continue
            target_spec = catalog.get_block(mirror_sub) or spec
            target_cells = occupied_cells(new_min, target_spec.size if target_spec else blk.size, new_f, new_u)
            if not overwrite and any(self.is_cell_occupied(c) for c in target_cells):
                continue

            inst = self.place_block(
                catalog,
                target_spec.key if target_spec else blk.key,
                new_min,
                forward=new_f,
                up=new_u,
                color_hsv=blk.color_hsv,
                skin_subtype=blk.skin_subtype,
                custom_name=f"{blk.custom_name} (Mirrored)" if blk.custom_name else None,
                custom_data=blk.custom_data,
                overwrite=overwrite,
                enforce_owned_dlc=False,
            )
            created.append(inst)
        return created

    def add_group(self, group_name: str, positions: Iterable[Vec3i]) -> None:
        existing = set(self.block_groups.get(group_name, []))
        for p in positions:
            existing.add((int(p[0]), int(p[1]), int(p[2])))
        self.block_groups[group_name] = sorted(existing)

    def summary(self) -> Dict[str, Any]:
        bb_min, bb_max = self.bounding_box()
        counts: Dict[str, int] = {}
        for b in self.blocks:
            counts[b.key] = counts.get(b.key, 0) + 1
        return {
            "display_name": self.display_name,
            "entity_id": self.entity_id,
            "grid_size": self.grid_size,
            "is_static": self.is_static,
            "block_count": len(self.blocks),
            "occupied_cells": len(self._cell_to_block),
            "bounding_box": {"min": list(bb_min), "max": list(bb_max)},
            "dimensions_blocks": [
                bb_max[0] - bb_min[0] + 1 if self.blocks else 0,
                bb_max[1] - bb_min[1] + 1 if self.blocks else 0,
                bb_max[2] - bb_min[2] + 1 if self.blocks else 0,
            ],
            "dimensions_meters": [
                round((bb_max[i] - bb_min[i] + 1) * self.cell_size_meters, 2) if self.blocks else 0.0
                for i in range(3)
            ],
            "groups": {k: len(v) for k, v in self.block_groups.items()},
            "block_types": dict(sorted(counts.items(), key=lambda kv: -kv[1])[:40]),
        }


class BlueprintDocument:
    """Multi-grid Space Engineers `.sbc` blueprint container (main grid + rotor/piston/wheel subgrids)."""

    def __init__(self, name: str = "AI_Blueprint", grids: Optional[List[CubeGridModel]] = None) -> None:
        self.name = name
        self.grids: List[CubeGridModel] = grids or []

    @property
    def primary_grid(self) -> CubeGridModel:
        if not self.grids:
            raise ValueError("BlueprintDocument contains no grids.")
        return self.grids[0]

    def to_xml_string(self, steam_user_id: int = 0, author_name: str = "SpaceEngineersMCP") -> str:
        defs = ET.Element("Definitions")
        sbs = ET.SubElement(defs, "ShipBlueprints")
        sb = ET.SubElement(sbs, "ShipBlueprint", {f"{{{XSI_NS}}}type": "MyObjectBuilder_ShipBlueprintDefinition"})

        id_el = ET.SubElement(sb, "Id", {"Type": "MyObjectBuilder_ShipBlueprintDefinition", "Subtype": self.name})
        _ = id_el
        ET.SubElement(sb, "DisplayName").text = author_name
        cube_grids_el = ET.SubElement(sb, "CubeGrids")

        for g in self.grids:
            cube_grids_el.append(_serialize_cube_grid(g))

        ET.SubElement(sb, "WorkshopId").text = "0"
        ET.SubElement(sb, "OwnerSteamId").text = str(steam_user_id)
        ET.SubElement(sb, "Points").text = "0"

        _indent_xml(defs)
        xml_body = ET.tostring(defs, encoding="unicode")
        return '<?xml version="1.0"?>\n' + xml_body

    def save_to_local_blueprints(self, blueprints_root: Path, folder_name: Optional[str] = None) -> Path:
        safe_name = re.sub(r'[<>:"/\\|?*]+', "_", (folder_name or self.name).strip()) or "AI_Blueprint"
        target_dir = blueprints_root / safe_name
        target_dir.mkdir(parents=True, exist_ok=True)
        bp_path = target_dir / "bp.sbc"
        bp_path.write_text(self.to_xml_string(), encoding="utf-8")
        # Remove stale binary cache bp.sbcB5 if overwriting an existing blueprint so SE reloads our XML!
        sbc_b5 = target_dir / "bp.sbcB5"
        if sbc_b5.exists():
            try:
                sbc_b5.unlink()
            except OSError:
                pass
        return bp_path

    @classmethod
    def load_from_sbc(cls, sbc_path: Path, catalog: Optional[SpaceEngineersCatalog] = None) -> "BlueprintDocument":
        root = ET.parse(sbc_path).getroot()
        # Handle ShipBlueprints, direct CubeGrids, or Prefabs
        bp_name = sbc_path.parent.name if sbc_path.name.lower() == "bp.sbc" else sbc_path.stem
        sb_id = root.find(".//ShipBlueprint/Id")
        if sb_id is not None and sb_id.attrib.get("Subtype"):
            bp_name = sb_id.attrib["Subtype"]

        grid_els = root.findall(".//CubeGrids/CubeGrid")
        grids: List[CubeGridModel] = []
        for g_el in grid_els:
            grids.append(_parse_cube_grid(g_el, catalog))

        return cls(name=bp_name, grids=grids)


def _serialize_cube_grid(grid: CubeGridModel) -> ET.Element:
    cg = ET.Element("CubeGrid")
    ET.SubElement(cg, "SubtypeName")
    ET.SubElement(cg, "EntityId").text = str(grid.entity_id)
    ET.SubElement(cg, "PersistentFlags").text = "CastShadows InScene"

    pao = ET.SubElement(cg, "PositionAndOrientation")
    ET.SubElement(
        pao,
        "Position",
        {"x": str(grid.position[0]), "y": str(grid.position[1]), "z": str(grid.position[2])},
    )
    ET.SubElement(
        pao,
        "Forward",
        {"x": str(grid.forward_vec[0]), "y": str(grid.forward_vec[1]), "z": str(grid.forward_vec[2])},
    )
    ET.SubElement(
        pao,
        "Up",
        {"x": str(grid.up_vec[0]), "y": str(grid.up_vec[1]), "z": str(grid.up_vec[2])},
    )
    ET.SubElement(cg, "LocalPositionAndOrientation", {f"{{{XSI_NS}}}nil": "true"})
    ET.SubElement(cg, "GridSizeEnum").text = grid.grid_size

    cbs = ET.SubElement(cg, "CubeBlocks")
    for blk in grid.blocks:
        b_el = ET.SubElement(cbs, "MyObjectBuilder_CubeBlock", {f"{{{XSI_NS}}}type": blk.xsi_type})
        sub_el = ET.SubElement(b_el, "SubtypeName")
        if blk.subtype_name:
            sub_el.text = blk.subtype_name
        ET.SubElement(b_el, "EntityId").text = str(blk.entity_id)
        ET.SubElement(
            b_el,
            "Min",
            {"x": str(blk.min_pos[0]), "y": str(blk.min_pos[1]), "z": str(blk.min_pos[2])},
        )
        ET.SubElement(b_el, "BlockOrientation", {"Forward": blk.forward, "Up": blk.up})
        ET.SubElement(
            b_el,
            "ColorMaskHSV",
            {"x": str(blk.color_hsv[0]), "y": str(blk.color_hsv[1]), "z": str(blk.color_hsv[2])},
        )
        if blk.skin_subtype:
            ET.SubElement(b_el, "SkinSubtypeId").text = blk.skin_subtype
        if blk.custom_name:
            ET.SubElement(b_el, "CustomName").text = blk.custom_name
        if blk.top_block_id is not None:
            ET.SubElement(b_el, "TopBlockId").text = str(blk.top_block_id)
        if blk.program_code is not None:
            ET.SubElement(b_el, "Program").text = blk.program_code
        if blk.custom_data:
            # CustomData in modern SE blueprints lives inside ComponentContainer -> MyModStorageComponent,
            # and we also preserve scalar extra_fields
            pass

        _TOOLBAR_XSI_TYPES = {
            "MyObjectBuilder_EventControllerBlock",
            "MyObjectBuilder_TimerBlock",
            "MyObjectBuilder_SensorBlock",
            "MyObjectBuilder_ButtonPanel",
            "MyObjectBuilder_TurretControlBlock",
            "MyObjectBuilder_TargetDummyBlock",
            "MyObjectBuilder_DefensiveCombatBlock",
            "MyObjectBuilder_OffensiveCombatBlock",
        }
        if blk.xsi_type in _TOOLBAR_XSI_TYPES and "Toolbar" not in blk.extra_fields:
            tb_el = ET.SubElement(b_el, "Toolbar")
            ET.SubElement(tb_el, "ToolbarType").text = "Character"
            ET.SubElement(tb_el, "SelectedSlot", {f"{{{XSI_NS}}}nil": "true"})
            ET.SubElement(tb_el, "Slots")

        # Creative/Survival spawn-readiness defaults for batteries & gas tanks
        if blk.type_id == "BatteryBlock" and "CurrentStoredPower" not in blk.extra_fields:
            ET.SubElement(b_el, "CurrentStoredPower").text = str(blk.extra_fields.get("CurrentStoredPower", 3.0))
        if blk.type_id == "OxygenTank" and "FilledRatio" not in blk.extra_fields:
            ET.SubElement(b_el, "FilledRatio").text = str(blk.extra_fields.get("FilledRatio", 1.0))

        for k, v in blk.extra_fields.items():
            if isinstance(v, bool):
                ET.SubElement(b_el, k).text = "true" if v else "false"
            else:
                ET.SubElement(b_el, k).text = str(v)

    ET.SubElement(cg, "IsStatic").text = "true" if grid.is_static else "false"
    ET.SubElement(cg, "DisplayName").text = grid.display_name
    ET.SubElement(cg, "DampenersEnabled").text = "true"
    ET.SubElement(cg, "CreatePhysics").text = "true"
    ET.SubElement(cg, "EnableSmallToLargeConnections").text = "true"

    if grid.block_groups:
        bgs = ET.SubElement(cg, "BlockGroups")
        for g_name, coords in grid.block_groups.items():
            bg = ET.SubElement(bgs, "MyObjectBuilder_BlockGroup")
            ET.SubElement(bg, "Name").text = g_name
            blks_el = ET.SubElement(bg, "Blocks")
            for cx, cy, cz in coords:
                vec_el = ET.SubElement(blks_el, "Vector3I")
                ET.SubElement(vec_el, "X").text = str(cx)
                ET.SubElement(vec_el, "Y").text = str(cy)
                ET.SubElement(vec_el, "Z").text = str(cz)

    return cg


def _parse_cube_grid(g_el: ET.Element, catalog: Optional[SpaceEngineersCatalog]) -> CubeGridModel:
    disp = (g_el.findtext("DisplayName") or g_el.findtext("Name") or "Grid").strip()
    g_size = (g_el.findtext("GridSizeEnum") or "Large").strip()
    is_static = (g_el.findtext("IsStatic") or "false").strip().lower() == "true"
    ent_id = int(g_el.findtext("EntityId") or _new_entity_id())

    pos = (0.0, 0.0, 0.0)
    fwd = (0.0, 0.0, -1.0)
    up_v = (0.0, 1.0, 0.0)
    pao = g_el.find("PositionAndOrientation")
    if pao is not None:
        p_el = pao.find("Position")
        f_el = pao.find("Forward")
        u_el = pao.find("Up")
        if p_el is not None:
            pos = (
                float(p_el.attrib.get("x", 0.0)),
                float(p_el.attrib.get("y", 0.0)),
                float(p_el.attrib.get("z", 0.0)),
            )
        if f_el is not None:
            fwd = (
                float(f_el.attrib.get("x", 0.0)),
                float(f_el.attrib.get("y", 0.0)),
                float(f_el.attrib.get("z", -1.0)),
            )
        if u_el is not None:
            up_v = (
                float(u_el.attrib.get("x", 0.0)),
                float(u_el.attrib.get("y", 1.0)),
                float(u_el.attrib.get("z", 0.0)),
            )

    grid = CubeGridModel(
        display_name=disp,
        grid_size=g_size,
        is_static=is_static,
        position=pos,
        forward_vec=fwd,
        up_vec=up_v,
        entity_id=ent_id,
    )

    cbs = g_el.find("CubeBlocks")
    if cbs is not None:
        for b_el in cbs.findall("MyObjectBuilder_CubeBlock"):
            xsi_t = b_el.attrib.get(f"{{{XSI_NS}}}type", "MyObjectBuilder_CubeBlock")
            type_id = xsi_t.replace("MyObjectBuilder_", "", 1)
            sub_name = (b_el.findtext("SubtypeName") or "").strip()

            min_el = b_el.find("Min")
            min_pos: Vec3i = (
                int(min_el.attrib.get("x", 0)) if min_el is not None else 0,
                int(min_el.attrib.get("y", 0)) if min_el is not None else 0,
                int(min_el.attrib.get("z", 0)) if min_el is not None else 0,
            )

            bo_el = b_el.find("BlockOrientation")
            b_fwd = bo_el.attrib.get("Forward", "Forward") if bo_el is not None else "Forward"
            b_up = bo_el.attrib.get("Up", "Up") if bo_el is not None else "Up"

            col_el = b_el.find("ColorMaskHSV")
            col_hsv = (
                float(col_el.attrib.get("x", 0.0)) if col_el is not None else 0.0,
                float(col_el.attrib.get("y", -0.8)) if col_el is not None else -0.8,
                float(col_el.attrib.get("z", 0.0)) if col_el is not None else 0.0,
            )

            b_size: Vec3i = (1, 1, 1)
            if catalog is not None:
                spec = catalog.get_block(f"{type_id}/{sub_name}") or (
                    catalog.get_block(sub_name) if sub_name else None
                )
                if spec is not None:
                    b_size = spec.size

            top_id_txt = b_el.findtext("TopBlockId")
            inst = BlockInstance(
                type_id=type_id,
                subtype_name=sub_name,
                xsi_type=xsi_t,
                min_pos=min_pos,
                forward=b_fwd,
                up=b_up,
                size=b_size,
                color_hsv=col_hsv,
                skin_subtype=(b_el.findtext("SkinSubtypeId") or "").strip(),
                custom_name=b_el.findtext("CustomName"),
                entity_id=int(b_el.findtext("EntityId") or _new_entity_id()),
                top_block_id=int(top_id_txt) if top_id_txt else None,
                program_code=b_el.findtext("Program"),
            )
            grid.add_raw_instance(inst)

    bgs = g_el.find("BlockGroups")
    if bgs is not None:
        for bg in bgs.findall("MyObjectBuilder_BlockGroup"):
            name = (bg.findtext("Name") or "").strip()
            coords: List[Vec3i] = []
            blks_el = bg.find("Blocks")
            if name and blks_el is not None:
                for v_el in blks_el.findall("Vector3I"):
                    coords.append(
                        (
                            int(v_el.findtext("X") or 0),
                            int(v_el.findtext("Y") or 0),
                            int(v_el.findtext("Z") or 0),
                        )
                    )
                grid.add_group(name, coords)

    return grid


def _indent_xml(elem: ET.Element, level: int = 0) -> None:
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        if not elem.tail or not elem.tail.strip():
            elem.tail = i
        for child in elem:
            _indent_xml(child, level + 1)
        if not child.tail or not child.tail.strip():  # type: ignore[possibly-undefined]
            child.tail = i  # type: ignore[possibly-undefined]
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = i
