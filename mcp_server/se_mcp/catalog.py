"""Space Engineers 1 SBC Catalog: Blocks, Components, Recipes, Localization, Installed DLCs, and Mods."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .config import MOD_CACHE_PATH, ServerConfig, detect_installed_dlc_app_ids

XSI_NS = "{http://www.w3.org/2001/XMLSchema-instance}"

# Block TypeIds in Space Engineers that natively expose conveyor ports for cargo/gas transfer
CONVEYOR_CAPABLE_TYPE_IDS: Set[str] = {
    "Conveyor",
    "ConveyorConnector",
    "ConveyorSorter",
    "CargoContainer",
    "Cockpit",
    "Refinery",
    "Assembler",
    "SurvivalKit",
    "OxygenGenerator",
    "OxygenTank",
    "HydrogenEngine",
    "Reactor",
    "Collector",
    "ShipConnector",
    "Connector",
    "Drill",
    "ShipGrinder",
    "ShipWelder",
    "SmallGatlingGun",
    "SmallMissileLauncher",
    "SmallMissileLauncherReload",
    "LargeGatlingTurret",
    "LargeMissileTurret",
    "InteriorTurret",
    "TurretBase",
    "AirVent",
    "MedicalRoom",
    "CryoChamber",
    "Parachute",
    "ExhaustBlock",
}


@dataclass
class DlcInfo:
    subtype_id: str
    app_id: int
    display_name: str
    is_installed: bool
    detected_by: List[str] = field(default_factory=list)


@dataclass
class ComponentInfo:
    subtype_id: str
    display_name: str
    mass: float
    volume: float
    max_integrity: float
    health: float
    ingot_recipe: Dict[str, float] = field(default_factory=dict)
    production_time_sec: float = 1.0


@dataclass
class MountPointInfo:
    side: str
    start_x: float
    start_y: float
    end_x: float
    end_y: float
    default: bool = False


@dataclass
class BlockSpec:
    type_id: str
    subtype_name: str
    xsi_type: str
    display_name: str
    description: str
    cube_size: str  # "Large" or "Small"
    size: Tuple[int, int, int] = (1, 1, 1)
    center: Tuple[int, int, int] = (0, 0, 0)
    dlc: Optional[str] = None
    is_modded: bool = False
    mod_name: Optional[str] = None
    gui_visible: bool = True
    public: bool = True
    pcu: int = 1
    build_time_seconds: float = 1.0
    is_airtight: Optional[bool] = None
    components: List[Tuple[str, int]] = field(default_factory=list)  # ordered stack
    critical_component: Tuple[str, int] = ("", 0)
    mass: float = 0.0
    max_integrity: float = 0.0
    mount_points: List[MountPointInfo] = field(default_factory=list)
    mirroring_x: Optional[str] = None
    mirroring_y: Optional[str] = None
    mirroring_z: Optional[str] = None
    mirroring_block: Optional[str] = None
    block_pair_name: Optional[str] = None
    top_part: Optional[str] = None
    rotor_part: Optional[str] = None

    # Propulsion / Thrusters
    thruster_type: Optional[str] = None  # Ion, Hydrogen, Atmospheric
    force_magnitude: float = 0.0  # Newtons (or Gyro torque)
    max_power_consumption: float = 0.0  # MW (or fuel power equivalent for H2 thruster)
    min_power_consumption: float = 0.0
    fuel_gas_subtype: Optional[str] = None  # "Hydrogen" when FuelConverter present
    fuel_efficiency: float = 1.0
    min_planetary_influence: float = 0.0
    max_planetary_influence: float = 1.0
    effectiveness_at_min_influence: float = 1.0
    effectiveness_at_max_influence: float = 1.0
    needs_atmosphere_for_influence: bool = False
    flame_damage_length_scale: float = 0.0
    flame_damage: float = 0.0

    # Power & Batteries
    max_power_output: float = 0.0  # MW
    required_power_input: float = 0.0  # MW
    operational_power_consumption: float = 0.0  # MW
    max_stored_power: float = 0.0  # MWh (Batteries)

    # Gas, Cargo & Wheels
    capacity: float = 0.0  # Liters (Gas tanks)
    stored_gas_subtype: Optional[str] = None  # "Hydrogen" or "Oxygen"
    ice_consumption_per_sec: float = 0.0
    inventory_max_volume: float = 0.0  # m^3
    propulsion_force: float = 0.0  # Wheel suspension force
    min_height: float = 0.0
    max_height: float = 0.0
    max_steer: float = 0.0
    has_conveyor: bool = False
    source_file: str = ""

    @property
    def key(self) -> str:
        return f"{self.type_id}/{self.subtype_name}"

    def component_totals(self) -> Dict[str, int]:
        totals: Dict[str, int] = {}
        for comp, cnt in self.components:
            totals[comp] = totals.get(comp, 0) + cnt
        return totals

    def to_dict(self, dlc_installed: bool = True) -> Dict[str, Any]:
        return {
            "type_id": self.type_id,
            "subtype_name": self.subtype_name,
            "xsi_type": self.xsi_type,
            "display_name": self.display_name,
            "cube_size": self.cube_size,
            "size": list(self.size),
            "center": list(self.center),
            "dlc": self.dlc,
            "is_dlc_installed": dlc_installed,
            "is_modded": self.is_modded,
            "mod_name": self.mod_name,
            "pcu": self.pcu,
            "mass_kg": round(self.mass, 2),
            "max_integrity": round(self.max_integrity, 2),
            "is_airtight": self.is_airtight,
            "has_conveyor": self.has_conveyor,
            "components": self.component_totals(),
            "mirroring": {
                "x": self.mirroring_x,
                "y": self.mirroring_y,
                "z": self.mirroring_z,
                "mirroring_block": self.mirroring_block,
            },
            "subpart": self.top_part or self.rotor_part,
            "thruster": (
                {
                    "thruster_type": self.thruster_type,
                    "force_newtons": self.force_magnitude,
                    "max_power_mw": 0.0 if self.fuel_gas_subtype else self.max_power_consumption,
                    "fuel_gas": self.fuel_gas_subtype,
                    "fuel_converter_mw": self.max_power_consumption if self.fuel_gas_subtype else 0.0,
                    "fuel_efficiency": self.fuel_efficiency,
                    "min_planetary_influence": self.min_planetary_influence,
                    "max_planetary_influence": self.max_planetary_influence,
                    "effectiveness_at_min_influence": self.effectiveness_at_min_influence,
                    "effectiveness_at_max_influence": self.effectiveness_at_max_influence,
                    "flame_damage": self.flame_damage,
                    "flame_damage_length_scale": self.flame_damage_length_scale,
                }
                if self.type_id == "Thrust"
                else None
            ),
            "power": {
                "max_output_mw": self.max_power_output,
                "required_input_mw": max(
                    self.required_power_input,
                    self.operational_power_consumption,
                    0.0 if self.fuel_gas_subtype else self.max_power_consumption,
                ),
                "max_stored_mwh": self.max_stored_power,
            },
            "storage": {
                "gas_capacity_liters": self.capacity,
                "stored_gas": self.stored_gas_subtype,
                "inventory_volume_m3": self.inventory_max_volume,
            },
        }


def _text(elem: Optional[ET.Element], tag: str, default: str = "") -> str:
    if elem is None:
        return default
    child = elem.find(tag)
    if child is not None and child.text is not None:
        return child.text.strip()
    return default


def _float(elem: Optional[ET.Element], tag: str, default: float = 0.0) -> float:
    val = _text(elem, tag, "")
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        return default


def _int(elem: Optional[ET.Element], tag: str, default: int = 0) -> int:
    val = _text(elem, tag, "")
    if not val:
        return default
    try:
        return int(float(val))
    except ValueError:
        return default


def _bool_opt(elem: Optional[ET.Element], tag: str) -> Optional[bool]:
    val = _text(elem, tag, "").lower()
    if val in ("true", "1"):
        return True
    if val in ("false", "0"):
        return False
    return None


def _vec3i(elem: Optional[ET.Element], tag: str, default: Tuple[int, int, int] = (1, 1, 1)) -> Tuple[int, int, int]:
    if elem is None:
        return default
    child = elem.find(tag)
    if child is None:
        return default
    if "x" in child.attrib or "X" in child.attrib:
        x = int(float(child.attrib.get("x", child.attrib.get("X", default[0]))))
        y = int(float(child.attrib.get("y", child.attrib.get("Y", default[1]))))
        z = int(float(child.attrib.get("z", child.attrib.get("Z", default[2]))))
        return (x, y, z)
    x = _int(child, "X", _int(child, "x", default[0]))
    y = _int(child, "Y", _int(child, "y", default[1]))
    z = _int(child, "Z", _int(child, "z", default[2]))
    return (x, y, z)


class SpaceEngineersCatalog:
    """Indexes local Space Engineers 1 definitions, DLC ownership, recipes, and synced Workshop mods."""

    def __init__(self, cfg: ServerConfig) -> None:
        self.cfg = cfg
        self.strings: Dict[str, str] = {}
        self.dlcs: Dict[str, DlcInfo] = {}
        self.dlcs_by_appid: Dict[int, DlcInfo] = {}
        self.components: Dict[str, ComponentInfo] = {}
        self.ore_to_ingot_yield: Dict[str, float] = {}  # Ingot subtype -> ingots per 1 kg ore
        self.gas_energy_density: Dict[str, float] = {"Hydrogen": 0.001556}
        # Primary lookup by subtype_name (note: very few SE blocks share empty SubtypeId across different TypeIds)
        self.blocks_by_subtype: Dict[str, BlockSpec] = {}
        self.blocks_by_key: Dict[str, BlockSpec] = {}  # "TypeId/SubtypeId" -> BlockSpec
        self._loaded = False

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.reload()

    def reload(self) -> None:
        data_dir = self.cfg.content_data_path
        self.strings.clear()
        self.dlcs.clear()
        self.dlcs_by_appid.clear()
        self.components.clear()
        self.ore_to_ingot_yield.clear()
        self.blocks_by_subtype.clear()
        self.blocks_by_key.clear()

        if data_dir.exists():
            self._load_localization(data_dir / "Localization" / "MyTexts.resx")
            self._load_gas_properties(data_dir / "GasProperties.sbc")
            self._load_dlcs(data_dir / "Game" / "DLCs.sbc")
            self._load_components(data_dir / "Components.sbc")
            self._load_blueprints_recipes(data_dir / "Blueprints.sbc")
            self._load_cube_blocks(data_dir / "CubeBlocks")

        self._load_mod_cache()
        self._loaded = True

    def localize(self, key: str) -> str:
        if not key:
            return ""
        return self.strings.get(key, key)

    def _load_localization(self, resx_path: Path) -> None:
        if not resx_path.exists():
            return
        try:
            root = ET.parse(resx_path).getroot()
            for data in root.findall("data"):
                name = data.attrib.get("name", "")
                val = _text(data, "value", "")
                if name and val:
                    self.strings[name] = val
        except Exception:
            pass

    def _load_gas_properties(self, gas_path: Path) -> None:
        if not gas_path.exists():
            return
        try:
            root = ET.parse(gas_path).getroot()
            for gas in root.findall(".//Gas"):
                sub = _text(gas.find("Id"), "SubtypeId", "")
                ed = _float(gas, "EnergyDensity", 0.0)
                if sub and ed > 0:
                    self.gas_energy_density[sub] = ed
        except Exception:
            pass

    def _load_dlcs(self, dlcs_path: Path) -> None:
        detected_sources = detect_installed_dlc_app_ids(self.cfg)
        all_installed_appids: Set[int] = set()
        for appids in detected_sources.values():
            all_installed_appids.update(appids)
        extra_owned = {s.lower() for s in self.cfg.extra_owned_dlc_subtypes}

        if not dlcs_path.exists():
            return
        root = ET.parse(dlcs_path).getroot()
        for dlc_el in root.findall(".//DLC"):
            sub = _text(dlc_el.find("Id"), "SubtypeId", "")
            app_id = _int(dlc_el, "AppId", 0)
            disp_key = _text(dlc_el, "DisplayNameStringId", sub)
            disp = self.localize(disp_key) or sub

            by_sources = [src for src, ids in detected_sources.items() if app_id in ids]
            if sub.lower() in extra_owned:
                by_sources.append("config_override")
            is_inst = len(by_sources) > 0

            info = DlcInfo(
                subtype_id=sub,
                app_id=app_id,
                display_name=disp,
                is_installed=is_inst,
                detected_by=by_sources,
            )
            self.dlcs[sub] = info
            if app_id:
                self.dlcs_by_appid[app_id] = info

    def refresh_dlc_status(self) -> List[DlcInfo]:
        self.ensure_loaded()
        self._load_dlcs(self.cfg.content_data_path / "Game" / "DLCs.sbc")
        return list(self.dlcs.values())

    def is_dlc_installed(self, dlc_subtype: Optional[str]) -> bool:
        if not dlc_subtype:
            return True
        info = self.dlcs.get(dlc_subtype)
        if info is not None:
            return info.is_installed
        return dlc_subtype.lower() in {s.lower() for s in self.cfg.extra_owned_dlc_subtypes}

    def _load_components(self, comp_path: Path) -> None:
        if not comp_path.exists():
            return
        root = ET.parse(comp_path).getroot()
        for comp_el in root.findall(".//Component"):
            sub = _text(comp_el.find("Id"), "SubtypeId", "")
            if not sub:
                continue
            disp = self.localize(_text(comp_el, "DisplayName", sub))
            self.components[sub] = ComponentInfo(
                subtype_id=sub,
                display_name=disp,
                mass=_float(comp_el, "Mass", 0.0),
                volume=_float(comp_el, "Volume", 0.0),
                max_integrity=_float(comp_el, "MaxIntegrity", 10.0),
                health=_float(comp_el, "Health", 10.0),
            )

    def _load_blueprints_recipes(self, bp_path: Path) -> None:
        if not bp_path.exists():
            return
        root = ET.parse(bp_path).getroot()
        for bp in root.findall(".//Blueprint"):
            sub_id = _text(bp.find("Id"), "SubtypeId", "")
            if "Deconstruction" in sub_id or "Scrap" in sub_id:
                continue
            prod_time = _float(bp, "BaseProductionTimeInSeconds", 1.0)

            # Collect results
            results: List[ET.Element] = []
            res_single = bp.find("Result")
            if res_single is not None:
                results.append(res_single)
            res_multi = bp.find("Results")
            if res_multi is not None:
                results.extend(res_multi.findall("Item"))

            prereqs_el = bp.find("Prerequisites")
            prereqs = prereqs_el.findall("Item") if prereqs_el is not None else []

            # Case 1: Component recipe (Prerequisites: Ingots -> Result: Component)
            if len(results) == 1 and results[0].attrib.get("TypeId") == "Component":
                comp_sub = results[0].attrib.get("SubtypeId", "")
                res_amt = float(results[0].attrib.get("Amount", "1") or "1")
                if comp_sub in self.components and res_amt > 0:
                    comp = self.components[comp_sub]
                    # Only take first/primary recipe
                    if not comp.ingot_recipe or _bool_opt(bp, "IsPrimary"):
                        recipe: Dict[str, float] = {}
                        for item in prereqs:
                            if item.attrib.get("TypeId") == "Ingot":
                                ing_sub = item.attrib.get("SubtypeId", "")
                                ing_amt = float(item.attrib.get("Amount", "0") or "0") / res_amt
                                recipe[ing_sub] = recipe.get(ing_sub, 0.0) + ing_amt
                        if recipe:
                            comp.ingot_recipe = recipe
                            comp.production_time_sec = prod_time / res_amt

            # Case 2: Single Ore -> Single Ingot refining yield (e.g. IronOreToIngot)
            if (
                len(prereqs) == 1
                and prereqs[0].attrib.get("TypeId") == "Ore"
                and len(results) == 1
                and results[0].attrib.get("TypeId") == "Ingot"
                and prereqs[0].attrib.get("SubtypeId") != "Stone"
            ):
                ing_sub = results[0].attrib.get("SubtypeId", "")
                ore_amt = float(prereqs[0].attrib.get("Amount", "1") or "1")
                ing_amt = float(results[0].attrib.get("Amount", "0") or "0")
                if ing_sub and ore_amt > 0 and ing_amt > 0 and ing_sub not in self.ore_to_ingot_yield:
                    self.ore_to_ingot_yield[ing_sub] = ing_amt / ore_amt

    def _load_cube_blocks(self, cubeblocks_dir: Path) -> None:
        if not cubeblocks_dir.exists():
            return
        for sbc_file in sorted(cubeblocks_dir.glob("*.sbc")):
            if sbc_file.name.lower() == "blockpositions.sbc":
                continue
            try:
                root = ET.parse(sbc_file).getroot()
            except Exception:
                continue
            for def_el in root.findall(".//CubeBlocks/Definition"):
                spec = self._parse_block_definition(def_el, sbc_file.name)
                if spec is not None:
                    self._register_block(spec)

    def _register_block(self, spec: BlockSpec) -> None:
        self.blocks_by_key[spec.key] = spec
        # Prefer block with explicit non-empty SubtypeId; if empty SubtypeId (e.g. LargeRailStraight etc.),
        # also allow lookup by SubtypeId if non-empty or TypeId if SubtypeId is empty
        lookup = spec.subtype_name if spec.subtype_name else spec.type_id
        if lookup not in self.blocks_by_subtype or spec.gui_visible:
            self.blocks_by_subtype[lookup] = spec

    def _parse_block_definition(self, def_el: ET.Element, source_file: str) -> Optional[BlockSpec]:
        id_el = def_el.find("Id")
        if id_el is None:
            return None
        type_id_raw = _text(id_el, "TypeId", "")
        subtype_name = _text(id_el, "SubtypeId", "")
        if not type_id_raw:
            return None

        type_id = type_id_raw[len("MyObjectBuilder_") :] if type_id_raw.startswith("MyObjectBuilder_") else type_id_raw
        xsi_type = f"MyObjectBuilder_{type_id}"
        disp_raw = _text(def_el, "DisplayName", subtype_name or type_id)
        desc_raw = _text(def_el, "Description", "")
        cube_size = _text(def_el, "CubeSize", "Large")
        size = _vec3i(def_el, "Size", (1, 1, 1))
        center = _vec3i(def_el, "Center", (0, 0, 0))
        dlc = _text(def_el, "DLC", "") or None

        gui_vis = _bool_opt(def_el, "GuiVisible")
        pub = _bool_opt(def_el, "Public")

        # Components, mass & integrity
        comp_list: List[Tuple[str, int]] = []
        total_mass = 0.0
        total_integrity = 0.0
        comps_el = def_el.find("Components")
        if comps_el is not None:
            for c in comps_el.findall("Component"):
                c_sub = c.attrib.get("Subtype", "")
                c_cnt = int(c.attrib.get("Count", "1") or "1")
                if c_sub:
                    comp_list.append((c_sub, c_cnt))
                    c_info = self.components.get(c_sub)
                    if c_info:
                        total_mass += c_info.mass * c_cnt
                        total_integrity += c_info.max_integrity * c_cnt

        crit_el = def_el.find("CriticalComponent")
        crit = (
            (crit_el.attrib.get("Subtype", ""), int(crit_el.attrib.get("Index", "0") or "0"))
            if crit_el is not None
            else ("", 0)
        )

        # Mount points
        mps: List[MountPointInfo] = []
        mps_el = def_el.find("MountPoints")
        if mps_el is not None:
            for mp in mps_el.findall("MountPoint"):
                mps.append(
                    MountPointInfo(
                        side=mp.attrib.get("Side", "Bottom"),
                        start_x=float(mp.attrib.get("StartX", "0") or "0"),
                        start_y=float(mp.attrib.get("StartY", "0") or "0"),
                        end_x=float(mp.attrib.get("EndX", "1") or "1"),
                        end_y=float(mp.attrib.get("EndY", "1") or "1"),
                        default=mp.attrib.get("Default", "false").lower() == "true",
                    )
                )

        # Airtightness heuristic matching Space Engineers rules:
        # Explicit <IsAirTight> wins; otherwise full CubeTopology Box blocks (like full armor cube) are airtight.
        is_airtight = _bool_opt(def_el, "IsAirTight")
        if is_airtight is None:
            cube_def = def_el.find("CubeDefinition")
            if cube_def is not None and _text(cube_def, "CubeTopology", "") == "Box":
                is_airtight = True
            elif not mps and _text(def_el, "BlockTopology", "") == "Cube":
                is_airtight = True

        # Fuel converter (Hydrogen thrusters)
        fuel_sub: Optional[str] = None
        fuel_eff = 1.0
        fc_el = def_el.find("FuelConverter")
        if fc_el is not None:
            fuel_id = fc_el.find("FuelId")
            fuel_sub = _text(fuel_id, "SubtypeId", "") or None
            fuel_eff = _float(fc_el, "Efficiency", 1.0) or 1.0

        # Stored gas (Gas tanks)
        stored_gas = _text(def_el.find("StoredGasId"), "SubtypeId", "") or None

        # Inventory volume
        inv_vol = _float(def_el, "InventoryMaxVolume", 0.0)
        if inv_vol <= 0.0:
            inv_sz = def_el.find("InventorySize")
            if inv_sz is not None:
                ix = _float(inv_sz, "X", 0.0)
                iy = _float(inv_sz, "Y", 0.0)
                iz = _float(inv_sz, "Z", 0.0)
                # Note: BatteryBlock also puts dummy InventorySize 1x1x1 in SBC despite having no cargo inventory
                if type_id not in ("BatteryBlock", "SolarPanel", "WindTurbine"):
                    inv_vol = ix * iy * iz

        has_conveyor = type_id in CONVEYOR_CAPABLE_TYPE_IDS or (
            type_id == "Thrust" and fuel_sub == "Hydrogen"
        )

        return BlockSpec(
            type_id=type_id,
            subtype_name=subtype_name,
            xsi_type=xsi_type,
            display_name=self.localize(disp_raw) or subtype_name or type_id,
            description=self.localize(desc_raw),
            cube_size=cube_size,
            size=size,
            center=center,
            dlc=dlc,
            gui_visible=True if gui_vis is None else gui_vis,
            public=True if pub is None else pub,
            pcu=_int(def_el, "PCU", 1),
            build_time_seconds=_float(def_el, "BuildTimeSeconds", 1.0),
            is_airtight=is_airtight,
            components=comp_list,
            critical_component=crit,
            mass=total_mass,
            max_integrity=total_integrity,
            mount_points=mps,
            mirroring_x=_text(def_el, "MirroringX", "") or None,
            mirroring_y=_text(def_el, "MirroringY", "") or None,
            mirroring_z=_text(def_el, "MirroringZ", "") or None,
            mirroring_block=_text(def_el, "MirroringBlock", "") or None,
            block_pair_name=_text(def_el, "BlockPairName", "") or None,
            top_part=_text(def_el, "TopPart", "") or None,
            rotor_part=_text(def_el, "RotorPart", "") or None,
            thruster_type=_text(def_el, "ThrusterType", "") or None,
            force_magnitude=_float(def_el, "ForceMagnitude", 0.0),
            max_power_consumption=_float(def_el, "MaxPowerConsumption", 0.0),
            min_power_consumption=_float(def_el, "MinPowerConsumption", 0.0),
            fuel_gas_subtype=fuel_sub,
            fuel_efficiency=fuel_eff,
            min_planetary_influence=_float(def_el, "MinPlanetaryInfluence", 0.0),
            max_planetary_influence=_float(def_el, "MaxPlanetaryInfluence", 1.0),
            effectiveness_at_min_influence=_float(def_el, "EffectivenessAtMinInfluence", 1.0),
            effectiveness_at_max_influence=_float(def_el, "EffectivenessAtMaxInfluence", 1.0),
            needs_atmosphere_for_influence=bool(_bool_opt(def_el, "NeedsAtmosphereForInfluence")),
            flame_damage_length_scale=_float(def_el, "FlameDamageLengthScale", 0.0),
            flame_damage=_float(def_el, "FlameDamage", 0.0),
            max_power_output=_float(def_el, "MaxPowerOutput", 0.0),
            required_power_input=_float(def_el, "RequiredPowerInput", 0.0),
            operational_power_consumption=_float(def_el, "OperationalPowerConsumption", 0.0),
            max_stored_power=_float(def_el, "MaxStoredPower", 0.0),
            capacity=_float(def_el, "Capacity", 0.0),
            stored_gas_subtype=stored_gas,
            ice_consumption_per_sec=_float(def_el, "IceConsumptionPerSecond", 0.0),
            inventory_max_volume=inv_vol,
            propulsion_force=_float(def_el, "PropulsionForce", 0.0),
            min_height=_float(def_el, "MinHeight", 0.0),
            max_height=_float(def_el, "MaxHeight", 0.0),
            max_steer=_float(def_el, "MaxSteer", 0.0),
            has_conveyor=has_conveyor,
            source_file=source_file,
        )

    def _load_mod_cache(self) -> None:
        if not MOD_CACHE_PATH.exists():
            return
        try:
            items = json.loads(MOD_CACHE_PATH.read_text(encoding="utf-8"))
            for entry in items:
                type_id = entry["type_id"]
                sub = entry["subtype_name"]
                key = f"{type_id}/{sub}"
                if key in self.blocks_by_key:
                    continue
                spec = BlockSpec(
                    type_id=type_id,
                    subtype_name=sub,
                    xsi_type=entry.get("xsi_type") or f"MyObjectBuilder_{type_id}",
                    display_name=entry.get("display_name") or sub or type_id,
                    description=entry.get("description") or "",
                    cube_size=entry.get("cube_size", "Large"),
                    size=tuple(entry.get("size", [1, 1, 1])),  # type: ignore[arg-type]
                    center=tuple(entry.get("center", [0, 0, 0])),  # type: ignore[arg-type]
                    dlc=entry.get("dlc"),
                    is_modded=True,
                    mod_name=entry.get("mod_name"),
                    pcu=int(entry.get("pcu", 1)),
                    mass=float(entry.get("mass", 0.0)),
                    max_integrity=float(entry.get("max_integrity", 100.0)),
                    is_airtight=entry.get("is_airtight"),
                    force_magnitude=float(entry.get("force_magnitude", 0.0)),
                    max_power_output=float(entry.get("max_power_output", 0.0)),
                    max_power_consumption=float(entry.get("max_power_consumption", 0.0)),
                    has_conveyor=bool(entry.get("has_conveyor", type_id in CONVEYOR_CAPABLE_TYPE_IDS)),
                    source_file=f"mod:{entry.get('mod_name', 'workshop')}",
                )
                self._register_block(spec)
        except Exception:
            pass

    def merge_live_mod_definitions(self, definitions: List[Dict[str, Any]]) -> int:
        self.ensure_loaded()
        MOD_CACHE_PATH.write_text(json.dumps(definitions, indent=2), encoding="utf-8")
        before = len(self.blocks_by_key)
        self._load_mod_cache()
        return len(self.blocks_by_key) - before

    def get_block(self, subtype_or_key: str) -> Optional[BlockSpec]:
        self.ensure_loaded()
        if "/" in subtype_or_key and subtype_or_key in self.blocks_by_key:
            return self.blocks_by_key[subtype_or_key]
        if subtype_or_key in self.blocks_by_subtype:
            return self.blocks_by_subtype[subtype_or_key]
        # Case-insensitive fallback
        target_low = subtype_or_key.lower()
        for k, v in self.blocks_by_subtype.items():
            if k.lower() == target_low:
                return v
        for k, v in self.blocks_by_key.items():
            if k.lower() == target_low:
                return v
        return None

    def search_blocks(
        self,
        query: str = "",
        cube_size: Optional[str] = None,
        type_id: Optional[str] = None,
        only_owned_dlc: bool = True,
        include_hidden: bool = False,
        limit: int = 40,
    ) -> List[Dict[str, Any]]:
        self.ensure_loaded()
        tokens = [t.lower() for t in query.strip().split() if t]
        size_filter = cube_size.lower() if cube_size else None
        type_filter = type_id.lower() if type_id else None

        scored: List[Tuple[int, BlockSpec]] = []
        for spec in self.blocks_by_key.values():
            if not include_hidden and (not spec.public):
                continue
            if size_filter and spec.cube_size.lower() != size_filter:
                continue
            if type_filter and type_filter not in spec.type_id.lower():
                continue
            dlc_ok = self.is_dlc_installed(spec.dlc)
            if only_owned_dlc and not dlc_ok:
                continue

            hay_sub = spec.subtype_name.lower()
            hay_disp = spec.display_name.lower()
            hay_type = spec.type_id.lower()
            hay_all = f"{hay_sub} {hay_disp} {hay_type} {(spec.thruster_type or '').lower()}"

            if tokens and not all(tok in hay_all for tok in tokens):
                continue

            score = 0
            if not tokens:
                score = 10
            else:
                joined = " ".join(tokens)
                if hay_sub == joined or hay_disp == joined:
                    score += 100
                if hay_disp.startswith(tokens[0]) or hay_sub.startswith(tokens[0]):
                    score += 40
                for tok in tokens:
                    if tok in hay_disp:
                        score += 20
                    if tok in hay_sub:
                        score += 15
                    if tok == hay_type:
                        score += 25
            if spec.gui_visible:
                score += 5
            if spec.dlc is None:
                score += 2
            scored.append((score, spec))

        scored.sort(key=lambda item: (-item[0], item[1].cube_size, item[1].display_name, item[1].subtype_name))
        results: List[Dict[str, Any]] = []
        for _, s in scored[: max(1, min(limit, 200))]:
            results.append(
                {
                    "type_id": s.type_id,
                    "subtype_name": s.subtype_name,
                    "key": s.key,
                    "display_name": s.display_name,
                    "cube_size": s.cube_size,
                    "size": list(s.size),
                    "dlc": s.dlc,
                    "is_dlc_installed": self.is_dlc_installed(s.dlc),
                    "is_modded": s.is_modded,
                    "mass_kg": round(s.mass, 1),
                    "pcu": s.pcu,
                    "has_conveyor": s.has_conveyor,
                    "is_airtight": s.is_airtight,
                }
            )
        return results
