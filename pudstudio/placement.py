from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from typing import Iterable, Mapping, Sequence

from .map_tools import GOLD_MINE_TYPE, TOWN_HALL_TYPES, hall_mine_clearance_issue, tile_alignment_issue
from .pud_core import MAX_MAP_DIMENSION, MIN_MAP_DIMENSION, PUDFile, PUDFormatError, UDTAData, UnitRecord


@dataclass(frozen=True)
class PlacementIssue:
    rule: str
    message: str


@dataclass(frozen=True)
class PlacementFinding:
    unit_index: int
    unit: UnitRecord
    message: str
    rule: str


def rectangles_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


class PlacementChecker:
    """Check placements against one map, optionally using a working list of units."""

    def __init__(
        self,
        pud: PUDFile,
        unit_names: Mapping[int, str],
        *,
        check_overlap: bool = True,
        check_terrain: bool = True,
        units: Sequence[UnitRecord] | None = None,
    ):
        self.pud = pud
        self.unit_names = unit_names
        self.check_overlap = check_overlap
        self.check_terrain = check_terrain
        self._provided_units = units
        self._footprints: dict[int, tuple[int, int]] = {}

    @cached_property
    def dimensions(self) -> tuple[int, int] | None:
        try:
            width, height = self.pud.dimensions
        except PUDFormatError:
            return None
        if MIN_MAP_DIMENSION <= width <= MAX_MAP_DIMENSION and MIN_MAP_DIMENSION <= height <= MAX_MAP_DIMENSION:
            return width, height
        return None

    @cached_property
    def units(self) -> Sequence[UnitRecord]:
        return self.pud.units if self._provided_units is None else self._provided_units

    @cached_property
    def _udta(self) -> UDTAData | None:
        try:
            return self.pud.udta
        except PUDFormatError:
            return None

    @cached_property
    def _regions(self) -> list[int]:
        return self.pud.grid_words("REGM", default=0x4000)

    def footprint(self, type_id: int) -> tuple[int, int]:
        size = self._footprints.get(type_id)
        if size is None:
            size = (1, 1)
            if 0 <= type_id < UDTAData.UNIT_COUNT and self._udta is not None:
                width, height = self._udta.get_pair("unit_size", type_id)
                size = (max(1, width), max(1, height))
            self._footprints[type_id] = size
        return size

    def _neighbor_issue(
        self,
        unit: UnitRecord,
        footprint: tuple[int, int],
        ignore_index: int | None,
        ignore_indices: set[int] | None,
    ) -> PlacementIssue | None:
        check_clearance = unit.type_id in TOWN_HALL_TYPES or unit.type_id == GOLD_MINE_TYPE
        if not self.check_overlap and not check_clearance:
            return None
        proposed = (unit.x, unit.y, *footprint)
        ignored = ignore_indices or ()
        for index, other in enumerate(self.units):
            if index == ignore_index or index in ignored:
                continue
            if check_clearance:
                issue = hall_mine_clearance_issue(unit.type_id, unit.x, unit.y, other.type_id, other.x, other.y)
                if issue:
                    return PlacementIssue("Clearance", issue)
            if self.check_overlap:
                # A same-owner start marker is metadata, not a physical
                # object. Generated prebuilt bases intentionally center it
                # inside their Town Hall. Do not flag that specific pair.
                if unit.owner == other.owner and (
                    (unit.type_id in (0x5E, 0x5F) and other.type_id in TOWN_HALL_TYPES)
                    or (other.type_id in (0x5E, 0x5F) and unit.type_id in TOWN_HALL_TYPES)
                ):
                    continue
                other_rect = (other.x, other.y, *self.footprint(other.type_id))
                if rectangles_overlap(proposed, other_rect):
                    name = self.unit_names.get(other.type_id, f"type 0x{other.type_id:02X}")
                    return PlacementIssue("Overlap", f"The footprint overlaps {name} at ({other.x}, {other.y}).")
        return None

    def _terrain_issue(
        self, unit: UnitRecord, footprint: tuple[int, int], map_width: int,
    ) -> PlacementIssue | None:
        if not self.check_terrain or not 0 <= unit.type_id < UDTAData.UNIT_COUNT or self._udta is None:
            return None
        movement = self._udta.get("movement_type", unit.type_id)
        if movement == 1:
            return None
        shore = self._udta.flag_enabled(unit.type_id, 16)
        width, height = footprint
        regions = self._regions
        water_cells = 0
        for row in range(unit.y, unit.y + height):
            start = row * map_width + unit.x
            water_cells += regions[start:start + width].count(0)
        land_cells = width * height - water_cells
        if shore:
            if not land_cells or not water_cells:
                return PlacementIssue("Terrain", "Shore buildings must touch both land and water movement cells.")
        elif movement == 2 and land_cells:
            return PlacementIssue("Terrain", "Naval objects must be placed entirely on water.")
        elif movement == 0 and water_cells:
            return PlacementIssue("Terrain", "Land objects must be placed entirely on land.")
        return None

    def issue_for(
        self,
        unit: UnitRecord,
        ignore_index: int | None = None,
        ignore_indices: set[int] | None = None,
    ) -> PlacementIssue | None:
        if self.dimensions is None:
            return PlacementIssue("Bounds", "The map does not have supported dimensions.")
        map_width, map_height = self.dimensions
        width, height = footprint = self.footprint(unit.type_id)
        if unit.x < 0 or unit.y < 0 or unit.x + width > map_width or unit.y + height > map_height:
            return PlacementIssue("Bounds", f"The {width}×{height} footprint would extend outside the {map_width}×{map_height} map.")
        issue = tile_alignment_issue(unit.type_id, unit.x, unit.y)
        if issue:
            return PlacementIssue("Grid alignment", issue)
        return self._neighbor_issue(unit, footprint, ignore_index, ignore_indices) or self._terrain_issue(unit, footprint, map_width)

    def findings(self, indices: Iterable[int] | None = None) -> list[PlacementFinding]:
        if self.dimensions is None:
            return []
        selected = set(indices) if indices is not None else None
        findings = []
        for index, unit in enumerate(self.units):
            if selected is not None and index not in selected:
                continue
            issue = self.issue_for(unit, ignore_index=index)
            if issue:
                findings.append(PlacementFinding(index, replace(unit), issue.message, issue.rule))
        return findings
