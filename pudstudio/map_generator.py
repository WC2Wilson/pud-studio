from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
import math
import random
from typing import Callable, Iterable, Optional

from .pud_core import MAX_MAP_DIMENSION, MIN_MAP_DIMENSION, UnitRecord
from .game_assets import GameTileset, MASK_TO_SHAPE, PAIR_TO_TRANSITION, TRANSITION_PAIRS
from .map_tools import (
    GOLD_MINE_TYPE,
    OIL_PATCH_TYPE,
    TOWN_HALL_TYPES,
    hall_mine_clearance_issue,
    line_cells,
    tile_alignment_issue,
)
from .playability import StartPlayability, audit_playability
from .terrain_autotile import (
    invalid_lattice_tiles,
    lattice_from_material_grid,
    legalize_lattice,
    material_distance,
    material_path,
    spaced_material_distance,
    spaced_material_path,
)


LAND_MATERIALS = {"light_ground", "dark_ground"}
WATER_MATERIALS = {"light_water", "dark_water"}
COAST_MATERIALS = {"light_coast", "dark_coast"}
BLOCKING_MATERIALS = WATER_MATERIALS | COAST_MATERIALS | {"forest", "mountains", "human_wall", "orc_wall"}


@dataclass(frozen=True)
class MapGenerationOptions:
    seed: int = 1
    base_material: str = "light_ground"
    water_percent: float = 12.0
    water_blob_size: int = 12
    forest_percent: float = 28.0
    forest_blob_size: int = 9
    minimum_forest_tiles_per_player: int = 32
    starting_forest_distance: int = 12
    mountain_percent: float = 4.0
    mountain_blob_size: int = 7
    dark_ground_percent: float = 6.0
    dark_ground_blob_size: int = 8
    player_count: int = 2
    start_layout: str = "Ring"
    start_margin: int = 10
    clear_radius: int = 7
    connect_paths: bool = True
    path_width: int = 2
    race_mode: str = "Alternating"
    add_start_locations: bool = True
    add_starting_halls: bool = False
    workers_per_player: int = 0
    mines_per_player: int = 1
    neutral_mines: int = 2
    gold_per_mine: int = 60000
    mine_distance: int = 9
    oil_patches: int = 0
    oil_per_water_body: int = 0
    minimum_water_body_size: int = 24
    oil_per_patch: int = 30000
    oil_placement_mode: str = "Deep water preferred"
    oil_min_shore_distance: int = 3
    oil_min_spacing: int = 8
    critters: int = 0
    natural_tile_variants: bool = True
    generation_style: str = "Asymmetric natural"
    asymmetry_strength: int = 65
    terrain_roughness: int = 55
    path_style: str = "Winding network"
    extra_path_loops: int = 1
    guarantee_connected_starts: bool = True
    fairness_mode: str = "Balanced"
    quality_attempts: int = 1
    starting_base_style: str = "None"
    starting_combat_units: int = 0
    resource_variance_percent: int = 0
    neutral_landmarks: int = 0
    ruin_clusters: int = 0
    river_count: int = 0
    river_width: int = 2
    river_meander: int = 65
    world_realism: int = 85
    biome_cohesion: int = 82
    natural_clearings: int = 3
    compact_shores: bool = True
    playable_bases: bool = True
    classic_battlefield: bool = False


@dataclass(frozen=True)
class MapGenerationResult:
    terrain: tuple[int, ...]
    materials: tuple[str, ...]
    units: tuple[UnitRecord, ...]
    starts: tuple[tuple[int, int], ...]
    races: tuple[int, ...]
    seed: int
    counts: dict[str, int]
    quality_score: float = 0.0
    asymmetry_percent: float = 0.0
    player_metrics: tuple[tuple[int, int, int], ...] = ()
    warnings: tuple[str, ...] = ()
    selected_attempt: int = 0
    playability: tuple[StartPlayability, ...] = ()
    critical_issues: int = 0


class ProceduralMapGenerator:
    """Generate a playable Warcraft II map using material blobs and real game tiles."""

    FALLBACK_TILES = {
        "light_water": 0x10,
        "dark_water": 0x20,
        "light_coast": 0x30,
        "dark_coast": 0x40,
        "light_ground": 0x50,
        "dark_ground": 0x60,
        "forest": 0x70,
        "mountains": 0x80,
        "human_wall": 0x90,
        "orc_wall": 0xA0,
    }

    def __init__(
        self,
        width: int,
        height: int,
        options: MapGenerationOptions,
        atlas=None,
        footprint_for: Optional[Callable[[int], tuple[int, int]]] = None,
        existing_units: Optional[Iterable[UnitRecord]] = None,
        movement_for: Optional[Callable[[int], int]] = None,
    ):
        if not (MIN_MAP_DIMENSION <= width <= MAX_MAP_DIMENSION):
            raise ValueError(
                f"Generated map width must be from {MIN_MAP_DIMENSION} to {MAX_MAP_DIMENSION} tiles."
            )
        if not (MIN_MAP_DIMENSION <= height <= MAX_MAP_DIMENSION):
            raise ValueError(
                f"Generated map height must be from {MIN_MAP_DIMENSION} to {MAX_MAP_DIMENSION} tiles."
            )
        if not 1 <= options.player_count <= 8:
            raise ValueError("Player count must be between 1 and 8.")
        self.width = int(width)
        self.height = int(height)
        self.options = options
        self.atlas = atlas
        self.rng = random.Random(int(options.seed))
        self.footprint_for = footprint_for or (lambda _type_id: (1, 1))
        self.grid = [options.base_material] * (self.width * self.height)
        self.occupancy = [False] * (self.width * self.height)
        self._placed_halls: list[tuple[int, int, int]] = []
        self._placed_gold_mines: list[tuple[int, int, int]] = []
        # Cells reserved for walking access around starting halls and between each
        # hall and its nearby gold mine. Generated buildings, units, critters, and
        # neutral decorations are forbidden from occupying these cells.
        self.protected_access: set[int] = set()
        # Terrain cells reserved for preserved UNIT records. Normalization must
        # not allow expanded shore bands or feature edges to creep back under them.
        self.protected_terrain: dict[int, str] = {}
        self.existing_units = tuple(existing_units or ())
        self.movement_for = movement_for or (lambda _type_id: 0)
        for unit in self.existing_units:
            self._occupy(unit.x, unit.y, unit.type_id)
        self._asymmetry_anchors: dict[str, list[tuple[int, int]]] = {}
        self._oil_depths: list[int] = []
        self._starting_forest_counts: list[int] = []
        self._style = options.generation_style.strip().lower()
        self._asymmetry = max(0.0, min(1.0, int(options.asymmetry_strength) / 100.0))
        self._roughness = max(0.0, min(1.0, int(options.terrain_roughness) / 100.0))

    def _index(self, x: int, y: int) -> int:
        return y * self.width + x

    def _inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def _distance_sq(self, a: tuple[int, int], b: tuple[int, int]) -> int:
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2

    def _start_positions(self) -> list[tuple[int, int]]:
        count = self.options.player_count
        margin = max(5, min(self.options.start_margin, min(self.width, self.height) // 3))
        cx = (self.width - 1) / 2.0
        cy = (self.height - 1) / 2.0
        layout = self.options.start_layout

        if layout == "Corners / edges":
            normalized = [
                (0.16, 0.16), (0.84, 0.84), (0.84, 0.16), (0.16, 0.84),
                (0.50, 0.12), (0.50, 0.88), (0.12, 0.50), (0.88, 0.50),
            ]
            points = [(round(x * (self.width - 1)), round(y * (self.height - 1))) for x, y in normalized[:count]]
            if self.options.classic_battlefield and count>=5:
                rng=random.Random(int(self.options.seed)^0x63D4A123)
                jitter=max(1,min(self.width,self.height)//18)
                points=[(x+rng.randint(-jitter,jitter),y+rng.randint(-jitter,jitter)) for x,y in points]
        elif layout == "Horizontal teams":
            left_count = (count + 1) // 2
            right_count = count - left_count
            points = []
            for i in range(left_count):
                y = margin + round((self.height - 1 - 2 * margin) * (i + 1) / (left_count + 1))
                points.append((margin, y))
            for i in range(right_count):
                y = margin + round((self.height - 1 - 2 * margin) * (i + 1) / (right_count + 1))
                points.append((self.width - 1 - margin, y))
        elif layout == "Vertical teams":
            top_count = (count + 1) // 2
            bottom_count = count - top_count
            points = []
            for i in range(top_count):
                x = margin + round((self.width - 1 - 2 * margin) * (i + 1) / (top_count + 1))
                points.append((x, margin))
            for i in range(bottom_count):
                x = margin + round((self.width - 1 - 2 * margin) * (i + 1) / (bottom_count + 1))
                points.append((x, self.height - 1 - margin))
        elif layout in {"Random balanced", "Asymmetric random"}:
            points = self._random_start_positions(count, margin, asymmetric=(layout == "Asymmetric random"))
            if len(points) < count:
                return self._ring_positions(count, margin, cx, cy)
        else:
            points = self._ring_positions(count, margin, cx, cy)

        return [
            (max(margin, min(self.width - 1 - margin, x)), max(margin, min(self.height - 1 - margin, y)))
            for x, y in points
        ]


    def _random_start_positions(self, count: int, margin: int, asymmetric: bool) -> list[tuple[int, int]]:
        """Poisson-like starts; asymmetric mode rewards uneven radii/angles without unfair clustering."""
        minimum = max(self.options.clear_radius * 2 + 6, min(self.width, self.height) // max(3, count))
        best: list[tuple[int, int]] = []
        best_score = float("-inf")
        trials = 100 if asymmetric else 70
        # Avoid hundreds of impossible placement searches on small maps.
        minimum = min(minimum, max(4, int(math.sqrt(max(1,self.width-2*margin)*max(1,self.height-2*margin)/count)*0.85)))
        cx = (self.width - 1) / 2.0
        cy = (self.height - 1) / 2.0
        max_radius = max(1.0, math.hypot(self.width, self.height) / 2.0)
        for _ in range(trials):
            points: list[tuple[int, int]] = []
            attempts = 0
            while len(points) < count and attempts < 2500:
                attempts += 1
                point = (
                    self.rng.randint(margin, max(margin, self.width - 1 - margin)),
                    self.rng.randint(margin, max(margin, self.height - 1 - margin)),
                )
                if all(self._distance_sq(point, other) >= minimum * minimum for other in points):
                    points.append(point)
            if len(points) != count:
                continue
            distances = [math.sqrt(self._distance_sq(a, b)) for i, a in enumerate(points) for b in points[i + 1:]]
            separation = min(distances) if distances else max_radius
            radii = [math.hypot(x - cx, y - cy) / max_radius for x, y in points]
            radial_spread = (max(radii) - min(radii)) if len(radii) > 1 else 0.0
            mirror_matches = 0
            tolerance_sq = max(16, (minimum // 3) ** 2)
            for x, y in points:
                reflected = (round(2 * cx - x), round(2 * cy - y))
                if any(self._distance_sq(reflected, other) <= tolerance_sq for other in points if other != (x, y)):
                    mirror_matches += 1
            symmetry_penalty = mirror_matches / max(1, count)
            irregularity = radial_spread * 35.0 - symmetry_penalty * 22.0
            score = separation + (irregularity * self._asymmetry if asymmetric else -radial_spread * 5.0)
            if score > best_score:
                best_score, best = score, points
        return best

    def _ring_positions(self, count: int, margin: int, cx: float, cy: float) -> list[tuple[int, int]]:
        rx = max(1.0, (self.width - 1) / 2.0 - margin)
        ry = max(1.0, (self.height - 1) / 2.0 - margin)
        offset = -math.pi / 2.0
        if count == 1:
            return [(round(cx),round(cy))]
        if count == 2:
            offset = math.pi
        return [
            (round(cx + rx * math.cos(offset + 2 * math.pi * i / count)),
             round(cy + ry * math.sin(offset + 2 * math.pi * i / count)))
            for i in range(count)
        ]

    def _reserved(self, x: int, y: int, starts: Iterable[tuple[int, int]], extra: int = 0) -> bool:
        radius = max(0, self.options.clear_radius + extra)
        limit = radius * radius
        return any(self._distance_sq((x, y), start) <= limit for start in starts)

    def _material_anchors(self, material: str) -> list[tuple[int, int]]:
        anchors = self._asymmetry_anchors.get(material)
        if anchors is not None:
            return anchors
        if "wild" in self._style:
            count = self.rng.randint(1, 3)
        else:
            count = 1 if self._asymmetry >= 0.45 else 2
        border = max(2, min(self.width, self.height) // 16)
        anchors = [
            (
                self.rng.randint(border, max(border, self.width - 1 - border)),
                self.rng.randint(border, max(border, self.height - 1 - border)),
            )
            for _ in range(count)
        ]
        self._asymmetry_anchors[material] = anchors
        return anchors

    def _blob_center(self, material: str) -> tuple[int, int]:
        if "asymmetric" not in self._style or self.rng.random() > self._asymmetry:
            return self.rng.randrange(self.width), self.rng.randrange(self.height)
        anchor = self.rng.choice(self._material_anchors(material))
        spread = (0.10 + (1.0 - self._asymmetry) * 0.28) * min(self.width, self.height)
        if "wild" in self._style:
            spread *= 1.35
        return (
            max(0, min(self.width - 1, round(self.rng.gauss(anchor[0], spread)))),
            max(0, min(self.height - 1, round(self.rng.gauss(anchor[1], spread)))),
        )

    def _paint_blobs(
        self,
        material: str,
        percent: float,
        radius: int,
        starts: list[tuple[int, int]],
        allowed: set[str],
    ) -> None:
        target = max(0, round(self.width * self.height * max(0.0, min(100.0, percent)) / 100.0))
        if target <= 0:
            return
        radius = max(1, int(radius))
        painted = 0
        attempts = 0
        max_attempts = max(200, target * 12)
        while painted < target and attempts < max_attempts:
            attempts += 1
            cx, cy = self._blob_center(material)
            if self._reserved(cx, cy, starts, extra=2):
                continue
            shape_variation = 0.45 + self._roughness * 0.95
            rx = max(1.0, radius * self.rng.uniform(max(0.30, 1.0 - shape_variation), 1.0 + shape_variation))
            ry = max(1.0, radius * self.rng.uniform(max(0.30, 1.0 - shape_variation), 1.0 + shape_variation))
            if "wild" in self._style:
                if self.rng.random() < 0.5:
                    rx *= self.rng.uniform(1.2, 2.2)
                else:
                    ry *= self.rng.uniform(1.2, 2.2)
            theta = self.rng.random() * math.tau
            cos_t, sin_t = math.cos(theta), math.sin(theta)
            extent = max(rx, ry) + 2
            left = max(0, math.floor(cx - extent))
            right = min(self.width - 1, math.ceil(cx + extent))
            top = max(0, math.floor(cy - extent))
            bottom = min(self.height - 1, math.ceil(cy + extent))
            candidates: list[tuple[float, int, int]] = []
            noise = 0.08 + self._roughness * 0.34
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    idx = self._index(x, y)
                    if self.grid[idx] not in allowed or self._reserved(x, y, starts, extra=1):
                        continue
                    dx, dy = x - cx, y - cy
                    u = (dx * cos_t + dy * sin_t) / rx
                    v = (-dx * sin_t + dy * cos_t) / ry
                    distance = u * u + v * v
                    edge_wave = math.sin((x + y) * 0.41 + theta) * noise * 0.22
                    jitter = self.rng.uniform(-noise, noise)
                    score = distance + jitter + edge_wave
                    if score <= 1.0:
                        candidates.append((score, x, y))
            candidates.sort()
            for _score, x, y in candidates:
                if painted >= target:
                    break
                idx = self._index(x, y)
                if self.grid[idx] in allowed:
                    self.grid[idx] = material
                    painted += 1

    def _neighbors8(self, x: int, y: int) -> Iterable[tuple[int, int]]:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if not dx and not dy:
                    continue
                nx, ny = x + dx, y + dy
                if self._inside(nx, ny):
                    yield nx, ny


    def _edge_point(self, edge: int) -> tuple[int, int]:
        margin = max(1, min(self.width, self.height) // 20)
        if edge == 0:
            return self.rng.randint(margin, max(margin, self.width - 1 - margin)), 0
        if edge == 1:
            return self.width - 1, self.rng.randint(margin, max(margin, self.height - 1 - margin))
        if edge == 2:
            return self.rng.randint(margin, max(margin, self.width - 1 - margin)), self.height - 1
        return 0, self.rng.randint(margin, max(margin, self.height - 1 - margin))

    def _draw_river_segment(
        self,
        a: tuple[int, int],
        b: tuple[int, int],
        width: int,
        starts: list[tuple[int, int]],
    ) -> None:
        x0, y0 = a
        x1, y1 = b
        dx = x1 - x0
        dy = y1 - y0
        steps = max(abs(dx), abs(dy), 1)
        radius = max(0, int(width) // 2)
        for step in range(steps + 1):
            t = step / steps
            x = round(x0 + dx * t)
            y = round(y0 + dy * t)
            for oy in range(-radius, radius + 1):
                for ox in range(-radius, radius + 1):
                    nx, ny = x + ox, y + oy
                    if not self._inside(nx, ny):
                        continue
                    if ox * ox + oy * oy > (radius + 0.65) ** 2:
                        continue
                    if self._reserved(nx, ny, starts, extra=4):
                        continue
                    idx = self._index(nx, ny)
                    if idx in self.protected_terrain or idx in self.protected_access:
                        continue
                    if self.grid[idx] in LAND_MATERIALS:
                        self.grid[idx] = "dark_water"

    def _paint_rivers(self, starts: list[tuple[int, int]]) -> int:
        count = max(0, min(6, int(self.options.river_count)))
        if not count:
            return 0
        width = max(1, min(8, int(self.options.river_width)))
        meander = max(0.0, min(1.0, int(self.options.river_meander) / 100.0))
        painted_before = sum(value in WATER_MATERIALS for value in self.grid)
        for _ in range(count):
            first_edge = self.rng.randrange(4)
            opposite = (first_edge + 2) % 4
            second_edge = opposite if self.rng.random() < 0.78 else self.rng.choice([e for e in range(4) if e != first_edge])
            start = self._edge_point(first_edge)
            end = self._edge_point(second_edge)
            points = [start]
            segments = self.rng.randint(4, 7)
            nx = -(end[1] - start[1])
            ny = end[0] - start[0]
            length = max(1.0, math.hypot(nx, ny))
            nx, ny = nx / length, ny / length
            amplitude = min(self.width, self.height) * (0.04 + 0.16 * meander)
            phase = self.rng.random() * math.tau
            for i in range(1, segments):
                t = i / segments
                bx = start[0] + (end[0] - start[0]) * t
                by = start[1] + (end[1] - start[1]) * t
                wave = math.sin(t * math.tau * self.rng.uniform(0.8, 1.8) + phase)
                jitter = self.rng.uniform(-0.35, 0.35)
                offset = amplitude * (wave + jitter * meander)
                points.append((
                    max(0, min(self.width - 1, round(bx + nx * offset))),
                    max(0, min(self.height - 1, round(by + ny * offset))),
                ))
            points.append(end)
            for a, b in zip(points, points[1:]):
                self._draw_river_segment(a, b, width, starts)
        painted_after = sum(value in WATER_MATERIALS for value in self.grid)
        return max(0, painted_after - painted_before)

    def _build_water_bands(self) -> None:
        core = {i for i, material in enumerate(self.grid) if material == "dark_water"}
        if not core:
            return
        inside_edge: set[int] = set()
        outside1: set[int] = set()
        for idx in core:
            x, y = idx % self.width, idx // self.width
            for nx, ny in self._neighbors8(x, y):
                nidx = self._index(nx, ny)
                if nidx not in core:
                    inside_edge.add(idx)
                    if self.grid[nidx] in LAND_MATERIALS:
                        outside1.add(nidx)
        for idx in inside_edge:
            self.grid[idx] = "light_water"
        for idx in outside1:
            self.grid[idx] = "dark_coast"
        outside2: set[int] = set()
        for idx in outside1:
            x, y = idx % self.width, idx // self.width
            for nx, ny in self._neighbors8(x, y):
                nidx = self._index(nx, ny)
                if self.grid[nidx] in LAND_MATERIALS:
                    outside2.add(nidx)
        for idx in outside2:
            self.grid[idx] = "light_coast"

    def _draw_disk(self, cx: int, cy: int, radius: int, material: str) -> None:
        radius = max(0, radius)
        for y in range(max(0, cy - radius), min(self.height, cy + radius + 1)):
            for x in range(max(0, cx - radius), min(self.width, cx + radius + 1)):
                if (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius:
                    self.grid[self._index(x, y)] = material

    def _draw_line(self, a: tuple[int, int], b: tuple[int, int], width: int, material: str) -> None:
        radius = max(0, width - 1)
        for x, y in line_cells(a, b):
            self._draw_disk(x, y, radius, material)

    def _network_edges(self, starts: list[tuple[int, int]]) -> list[tuple[int, int]]:
        count = len(starts)
        if count < 2:
            return []
        visited = {0}
        edges: list[tuple[int, int]] = []
        while len(visited) < count:
            best = None
            for a in visited:
                for b in range(count):
                    if b in visited:
                        continue
                    candidate = (self._distance_sq(starts[a], starts[b]), a, b)
                    if best is None or candidate < best:
                        best = candidate
            assert best is not None
            _, a, b = best
            visited.add(b)
            edges.append((a, b))
        requested_loops = max(0, min(count, int(self.options.extra_path_loops)))
        existing = {frozenset(edge) for edge in edges}
        remaining = [
            (self._distance_sq(starts[a], starts[b]), a, b)
            for a in range(count)
            for b in range(a + 1, count)
            if frozenset((a, b)) not in existing
        ]
        remaining.sort()
        if "winding" in self.options.path_style.lower() or "asymmetric" in self._style:
            window = remaining[:max(requested_loops * 3, requested_loops)]
            self.rng.shuffle(window)
            remaining = window + remaining[len(window):]
        edges.extend((a, b) for _distance, a, b in remaining[:requested_loops])
        return edges

    def _draw_winding_line(self, a: tuple[int, int], b: tuple[int, int], width: int, material: str) -> None:
        distance = max(1.0, math.sqrt(self._distance_sq(a, b)))
        dx, dy = b[0] - a[0], b[1] - a[1]
        nx, ny = -dy / distance, dx / distance
        bend = distance * (0.08 + 0.22 * self._asymmetry)
        if "wild" in self._style:
            bend *= 1.55
        offset1 = self.rng.uniform(-bend, bend)
        offset2 = self.rng.uniform(-bend, bend)
        p1 = (
            max(0, min(self.width - 1, round(a[0] + dx * 0.34 + nx * offset1))),
            max(0, min(self.height - 1, round(a[1] + dy * 0.34 + ny * offset1))),
        )
        p2 = (
            max(0, min(self.width - 1, round(a[0] + dx * 0.67 + nx * offset2))),
            max(0, min(self.height - 1, round(a[1] + dy * 0.67 + ny * offset2))),
        )
        self._draw_line(a, p1, width, material)
        self._draw_line(p1, p2, width, material)
        self._draw_line(p2, b, width, material)

    def _connect_starts(self, starts: list[tuple[int, int]], width: Optional[int] = None) -> None:
        if len(starts) < 2 or (not self.options.connect_paths and width is None):
            return
        width = max(1, int(width if width is not None else self.options.path_width))
        if self.options.playable_bases and self.options.fairness_mode != 'Wild':
            width = max(3,width)
        style = self.options.path_style.lower()
        if "center" in style:
            center = (self.width // 2, self.height // 2)
            for start in starts:
                self._draw_line(start, center, width, self.options.base_material)
            return
        for a, b in self._network_edges(starts):
            if "winding" in style:
                self._draw_winding_line(starts[a], starts[b], width, self.options.base_material)
            else:
                self._draw_line(starts[a], starts[b], width, self.options.base_material)

    def _reachable_land(self, start: tuple[int, int]) -> set[int]:
        if not self._inside(*start) or self.grid[self._index(*start)] not in LAND_MATERIALS:
            return set()
        from collections import deque
        seen = {self._index(*start)}
        queue = deque([start])
        while queue:
            x, y = queue.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if not self._inside(nx, ny):
                    continue
                idx = self._index(nx, ny)
                if idx not in seen and self.grid[idx] in LAND_MATERIALS:
                    seen.add(idx)
                    queue.append((nx, ny))
        return seen

    def _all_starts_connected(self, starts: list[tuple[int, int]]) -> bool:
        if len(starts) < 2:
            return True
        reachable = self._reachable_land(starts[0])
        return all(self._index(*start) in reachable for start in starts[1:])

    def _final_tile_connectivity(self, terrain: list[int], starts: list[tuple[int, int]]) -> bool:
        # Audit the emitted MTXM, not the pre-autotile center grid. A forest
        # edge can make an otherwise green-looking square unwalkable.
        from collections import deque
        if not starts:
            return True
        walkable = {i for i, t in enumerate(terrain)
                    if GameTileset.movement_values_for_tile(t)[0] == 0x0001}
        targets = {self._index(*p) for p in starts if self._inside(*p)}
        if len(targets) != len(set(starts)) or not targets <= walkable:
            return False
        root = self._index(*starts[0])
        seen = {root}
        queue = deque([root])
        while queue and not targets <= seen:
            i = queue.popleft()
            x, y = i % self.width, i // self.width
            for nx, ny in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if self._inside(nx,ny):
                    n = self._index(nx,ny)
                    if n in walkable and n not in seen:
                        seen.add(n)
                        queue.append(n)
        return targets <= seen

    def _reserve_land_route_network(self, starts: list[tuple[int, int]]) -> None:
        """Reserve a real walkable route tree between every connected start.

        Forest fairness repairs run late in generation. Marking the currently
        reachable shortest paths prevents those new trees—or later neutral
        objects—from sealing the only attack route between player bases.
        """
        if len(starts) < 2 or not self._inside(*starts[0]):
            return
        if self.options.classic_battlefield:
            ground={(i%self.width,i//self.width) for i,v in enumerate(self.grid) if v in LAND_MATERIALS}
            for path in self._classic_route_paths(ground,starts):
                for x,y in path:
                    for dx,dy in ((0,0),(1,0),(-1,0),(0,1),(0,-1)):
                        nx,ny=x+dx,y+dy
                        if self._inside(nx,ny) and not self.occupancy[self._index(nx,ny)]:
                            self.protected_access.add(self._index(nx,ny))
        from collections import deque
        root = self._index(*starts[0])
        if self.grid[root] not in LAND_MATERIALS:
            return
        parent: dict[int, int | None] = {root: None}
        queue = deque([root])
        targets = {self._index(*start) for start in starts[1:] if self._inside(*start)}
        remaining = set(targets)
        while queue and remaining:
            idx = queue.popleft()
            x, y = idx % self.width, idx // self.width
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if not self._inside(nx, ny):
                    continue
                nidx = self._index(nx, ny)
                if nidx in parent or self.grid[nidx] not in LAND_MATERIALS:
                    continue
                parent[nidx] = idx
                queue.append(nidx)
                remaining.discard(nidx)

        for target in targets:
            if target not in parent:
                continue
            idx: int | None = target
            while idx is not None:
                x, y = idx % self.width, idx // self.width
                for oy in (-1, 0, 1):
                    for ox in (-1, 0, 1):
                        nx, ny = x + ox, y + oy
                        if self._inside(nx, ny) and not self.occupancy[self._index(nx, ny)]:
                            self.protected_access.add(self._index(nx, ny))
                idx = parent[idx]

    def _effective_clear_radius(self) -> int:
        bonus = 3 if self.options.fairness_mode == "Competitive" else 1 if self.options.fairness_mode == "Balanced" else 0
        style = self.options.starting_base_style.strip().lower()
        if style == "full base":
            bonus += 4
        elif style in {"economy", "skirmish", "random"}:
            bonus += 2
        elif style == "hall only" or self.options.add_starting_halls:
            bonus += 1
        if self.options.playable_bases and self.options.fairness_mode != 'Wild':
            bonus += 2
        return max(2, self.options.clear_radius + bonus)

    def _repair_connectivity(self, starts: list[tuple[int, int]]) -> None:
        if not self.options.guarantee_connected_starts or self._all_starts_connected(starts):
            return
        # Warcraft II shorelines consume several cells. Widen the route until a
        # genuine ground corridor survives the coast bands.
        for extra in (2, 4, 6):
            self._connect_starts(starts, width=max(2, self.options.path_width + extra))
            for start in starts:
                self._draw_disk(start[0], start[1], self._effective_clear_radius(), self.options.base_material)
            self._normalize_feature_edges()
            if self._all_starts_connected(starts):
                return

    def _near_any_start(self, x: int, y: int, starts: list[tuple[int, int]], extra: int = 0) -> bool:
        radius = self._effective_clear_radius() + max(0, int(extra))
        limit = radius * radius
        return any(self._distance_sq((x, y), start) <= limit for start in starts)

    def _world_realism_pass(self, starts: list[tuple[int, int]]) -> dict[str, int]:
        """Shape noisy blobs into coherent, Warcraft-playable natural geography.

        This deliberately works on semantic materials before final autotiling. It
        never edits water/coast bands or protected start clearings directly; the
        normal feature-edge/legalization pass still owns final Warcraft tile
        transitions and movement correctness.
        """
        realism = max(0, min(100, int(self.options.world_realism)))
        cohesion = max(0, min(100, int(self.options.biome_cohesion)))
        requested_clearings = max(0, min(24, int(self.options.natural_clearings)))
        if realism <= 0:
            return {"realism_edits": 0, "natural_clearings": 0}

        edits = 0
        passes = 1 + realism // 35
        grow_probability = 0.16 + (cohesion / 100.0) * 0.42
        removable = {"forest", "mountains", "dark_ground", "light_ground"}

        for _pass in range(passes):
            source = list(self.grid)
            changes: dict[int, str] = {}
            for y in range(1, self.height - 1):
                for x in range(1, self.width - 1):
                    if self._near_any_start(x, y, starts, 3):
                        continue
                    idx = self._index(x, y)
                    current = source[idx]
                    if current not in removable:
                        continue
                    neighbors = [
                        source[self._index(nx, ny)]
                        for ny in range(y - 1, y + 2)
                        for nx in range(x - 1, x + 2)
                        if not (nx == x and ny == y)
                    ]
                    counts: dict[str, int] = {}
                    for material in neighbors:
                        counts[material] = counts.get(material, 0) + 1

                    # Remove single-cell confetti left by rough blob edges.
                    if current in {"forest", "mountains", "dark_ground"}:
                        same = counts.get(current, 0)
                        ground_votes = counts.get("light_ground", 0) + counts.get("dark_ground", 0)
                        if same <= 1 and ground_votes >= 5:
                            changes[idx] = self.options.base_material
                            continue

                    # Fill small holes inside established forest/rock masses.
                    if current in LAND_MATERIALS:
                        forest_votes = counts.get("forest", 0)
                        rock_votes = counts.get("mountains", 0)
                        if forest_votes >= 5 and self.rng.random() < grow_probability:
                            changes[idx] = "forest"
                        elif rock_votes >= 5 and self.rng.random() < grow_probability * 0.72:
                            changes[idx] = "mountains"
            for idx, material in changes.items():
                if self.grid[idx] != material:
                    self.grid[idx] = material
                    edits += 1

        # Organic darker/lighter ground skirts visually break up hard feature
        # edges without changing the blocking feature itself.
        source = list(self.grid)
        accent = "dark_ground" if self.options.base_material != "dark_ground" else "light_ground"
        skirt_probability = 0.05 + (realism / 100.0) * (cohesion / 100.0) * 0.24
        for y in range(1, self.height - 1):
            for x in range(1, self.width - 1):
                if self._near_any_start(x, y, starts, 2):
                    continue
                idx = self._index(x, y)
                if source[idx] not in LAND_MATERIALS:
                    continue
                neighbors = {
                    source[self._index(nx, ny)]
                    for ny in range(y - 1, y + 2)
                    for nx in range(x - 1, x + 2)
                    if not (nx == x and ny == y)
                }
                if neighbors & {"forest", "mountains"} and self.rng.random() < skirt_probability:
                    if self.grid[idx] != accent:
                        self.grid[idx] = accent
                        edits += 1

        # Carve irregular clearings only inside mature forest interiors and away
        # from starts/access corridors. These create landmarks and tactical pockets
        # instead of uniformly solid tree blobs.
        clearings_done = 0
        candidates = []
        source = list(self.grid)
        for y in range(2, self.height - 2):
            for x in range(2, self.width - 2):
                if source[self._index(x, y)] != "forest" or self._near_any_start(x, y, starts, 6):
                    continue
                forest_neighbors = sum(
                    source[self._index(nx, ny)] == "forest"
                    for ny in range(y - 2, y + 3)
                    for nx in range(x - 2, x + 3)
                )
                if forest_neighbors >= 18:
                    candidates.append((x, y))
        self.rng.shuffle(candidates)
        min_clear_spacing_sq = max(36, (min(self.width, self.height) // 10) ** 2)
        chosen: list[tuple[int, int]] = []
        for cx, cy in candidates:
            if clearings_done >= requested_clearings:
                break
            if any(self._distance_sq((cx, cy), other) < min_clear_spacing_sq for other in chosen):
                continue
            radius = 1 + (1 if realism >= 70 and self.rng.random() < 0.6 else 0)
            changed = 0
            for y in range(max(1, cy - radius - 1), min(self.height - 1, cy + radius + 2)):
                for x in range(max(1, cx - radius - 1), min(self.width - 1, cx + radius + 2)):
                    idx = self._index(x, y)
                    if self.grid[idx] != "forest":
                        continue
                    distance = math.hypot(x - cx, y - cy)
                    if distance <= radius + self.rng.uniform(-0.25, 0.65):
                        self.grid[idx] = self.options.base_material
                        edits += 1
                        changed += 1
            if changed:
                chosen.append((cx, cy))
                clearings_done += 1

        return {"realism_edits": edits, "natural_clearings": clearings_done}

    def _races(self) -> list[int]:
        mode = self.options.race_mode
        if mode == "All Human":
            return [0] * self.options.player_count
        if mode == "All Orc":
            return [1] * self.options.player_count
        if mode == "Random":
            return [self.rng.randrange(2) for _ in range(self.options.player_count)]
        return [i % 2 for i in range(self.options.player_count)]

    def _starting_base_plan(self, race: int) -> tuple[str, list[int]]:
        style = self.options.starting_base_style.strip() or "None"
        if style == "None" and self.options.add_starting_halls:
            style = "Hall only"
        if style == "Random":
            choices = ["Hall only", "Economy", "Skirmish", "Full base"]
            style = self.rng.choice(choices)
        human = race == 0
        hall = 0x4A if human else 0x4B
        farm = 0x3A if human else 0x3B
        barracks = 0x3C if human else 0x3D
        lumber = 0x4C if human else 0x4D
        smith = 0x52 if human else 0x53
        tower = 0x40 if human else 0x41
        plans = {
            "None": [],
            "Hall only": [hall],
            "Economy": [hall, farm, lumber],
            "Skirmish": [hall, farm, barracks, tower],
            "Full base": [hall, farm, farm, barracks, lumber, smith, tower],
        }
        return style, list(plans.get(style, []))

    def _place_starting_hall(
        self, start: tuple[int, int], race: int, player: int, units: list[UnitRecord]
    ) -> tuple[Optional[UnitRecord], list[int]]:
        """Place only the town hall and return the remaining base plan.

        Mines and protected walking lanes are created before the other buildings,
        workers, or combat units. That ordering prevents a randomly placed farm or
        unit from sealing the hall exits or the route to the starting mine.
        """
        _style, plan = self._starting_base_plan(race)
        if not plan:
            return None, []
        type_id = plan[0]
        fw, fh = self.footprint_for(type_id)
        x, y = start[0] - max(1, fw) // 2, start[1] - max(1, fh) // 2
        if (
            not self._can_place(x, y, type_id)
            and self.options.fairness_mode != "Wild"
            and self._meets_placement_rules(x, y, type_id)
        ):
            self._draw_disk(
                start[0], start[1],
                max(self._effective_clear_radius(), max(fw, fh) + 4),
                self.options.base_material,
            )
            self._normalize_feature_edges()
        hall: Optional[UnitRecord] = None
        if self._can_place(x, y, type_id):
            self._occupy(x, y, type_id)
            hall = UnitRecord(x, y, type_id, player, 0)
            units.append(hall)
        return hall, list(plan[1:])

    def _place_starting_support_buildings(
        self,
        start: tuple[int, int],
        plan: Iterable[int],
        player: int,
        units: list[UnitRecord],
    ) -> None:
        for type_id in plan:
            placed = self._place_near(start, type_id, player, 0, 4, 14)
            if placed is None and self.options.fairness_mode != "Wild":
                placed = self._force_land_place_near(start, type_id, player, 0, 4, 18)
            if placed is not None:
                units.append(placed)

    def _place_starting_base(
        self, start: tuple[int, int], race: int, player: int, units: list[UnitRecord]
    ) -> Optional[UnitRecord]:
        """Compatibility wrapper used by older callers and tests."""
        hall, remaining = self._place_starting_hall(start, race, player, units)
        self._place_starting_support_buildings(start, remaining, player, units)
        return hall

    def _place_starting_combat_units(
        self, center: tuple[int, int], race: int, player: int, units: list[UnitRecord]
    ) -> None:
        count = max(0, int(self.options.starting_combat_units))
        roster = (0x00, 0x08, 0x06) if race == 0 else (0x01, 0x09, 0x07)
        for index in range(count):
            type_id = roster[index % len(roster)] if self.options.fairness_mode == "Competitive" else self.rng.choice(roster)
            placed = self._place_near(center, type_id, player, 0, 2, 10)
            if placed is not None:
                units.append(placed)

    def _varied_resource_data(self, amount: int) -> int:
        variance = max(0, min(100, int(self.options.resource_variance_percent)))
        if variance <= 0 or amount <= 0:
            return self._resource_data(amount)
        lower = amount * (1.0 - variance / 100.0)
        upper = amount * (1.0 + variance / 100.0)
        factor = self.rng.uniform(1.0 - variance / 100.0, 1.0 + variance / 100.0)
        varied = round((amount * factor) / 2500) * 2500
        minimum_step = math.ceil(lower / 2500) * 2500
        maximum_step = math.floor(upper / 2500) * 2500
        varied = max(minimum_step, min(maximum_step, varied))
        varied = max(0, min(163837500, varied))
        return self._resource_data(varied)

    def _place_landmarks_and_ruins(self, units: list[UnitRecord]) -> None:
        for _ in range(max(0, int(self.options.neutral_landmarks))):
            type_id = self.rng.choice((0x64, 0x65, 0x66))
            placed = self._place_random(type_id, 15, 0)
            if placed is not None:
                units.append(placed)
        for _ in range(max(0, int(self.options.ruin_clusters))):
            anchor = (self.rng.randrange(self.width), self.rng.randrange(self.height))
            for _piece in range(self.rng.randint(2, 6)):
                type_id = self.rng.choice((0x6A, 0x6B, 0x6C, 0x6D))
                placed = self._place_near(anchor, type_id, 15, 0, 0, 7)
                if placed is not None:
                    units.append(placed)

    @staticmethod
    def _line_cells(a: tuple[int, int], b: tuple[int, int]) -> list[tuple[int, int]]:
        """Integer Bresenham line used for protected base-access corridors."""
        return list(line_cells(a, b))

    def _rect_access_point(self, unit: UnitRecord, toward: tuple[int, int]) -> tuple[int, int]:
        fw, fh = self.footprint_for(unit.type_id)
        fw, fh = max(1, fw), max(1, fh)
        cx = unit.x + (fw - 1) / 2.0
        cy = unit.y + (fh - 1) / 2.0
        dx = toward[0] - cx
        dy = toward[1] - cy
        if abs(dx) >= abs(dy):
            return (
                unit.x + fw if dx >= 0 else unit.x - 1,
                max(unit.y, min(unit.y + fh - 1, round(cy))),
            )
        return (
            max(unit.x, min(unit.x + fw - 1, round(cx))),
            unit.y + fh if dy >= 0 else unit.y - 1,
        )

    def _reserve_object_halo(self, unit: UnitRecord, padding: int) -> None:
        fw, fh = self.footprint_for(unit.type_id)
        fw, fh = max(1, fw), max(1, fh)
        for y in range(max(0, unit.y - padding), min(self.height, unit.y + fh + padding)):
            for x in range(max(0, unit.x - padding), min(self.width, unit.x + fw + padding)):
                if unit.x <= x < unit.x + fw and unit.y <= y < unit.y + fh:
                    continue
                self.protected_access.add(self._index(x, y))

    def _reserve_player_access(
        self,
        start: tuple[int, int],
        hall: Optional[UnitRecord],
        mines: Iterable[UnitRecord],
    ) -> None:
        """Reserve walkable hall exits and wide lanes to every starting mine."""
        mines = list(mines)
        if hall is not None:
            self._reserve_object_halo(hall, padding=2)
            hall_center = (
                hall.x + max(1, self.footprint_for(hall.type_id)[0]) // 2,
                hall.y + max(1, self.footprint_for(hall.type_id)[1]) // 2,
            )
        else:
            hall_center = start
            for y in range(max(0, start[1] - 2), min(self.height, start[1] + 3)):
                for x in range(max(0, start[0] - 2), min(self.width, start[0] + 3)):
                    self.protected_access.add(self._index(x, y))

        for mine in mines:
            self._reserve_object_halo(mine, padding=1)
            mine_center = (
                mine.x + max(1, self.footprint_for(mine.type_id)[0]) // 2,
                mine.y + max(1, self.footprint_for(mine.type_id)[1]) // 2,
            )
            route_start = self._rect_access_point(hall, mine_center) if hall is not None else hall_center
            route_end = self._rect_access_point(mine, hall_center)

            # Pick the least-obstructed of straight and two L-shaped routes. At
            # this phase only halls and mines are occupied, so later base objects
            # cannot steal the chosen path.
            route_candidates = [
                self._line_cells(route_start, route_end),
                self._line_cells(route_start, (route_end[0], route_start[1]))
                + self._line_cells((route_end[0], route_start[1]), route_end)[1:],
                self._line_cells(route_start, (route_start[0], route_end[1]))
                + self._line_cells((route_start[0], route_end[1]), route_end)[1:],
            ]
            route = min(
                route_candidates,
                key=lambda cells: sum(
                    10 for x, y in cells
                    if self._inside(x, y) and self.occupancy[self._index(x, y)]
                ) + len(cells) * 0.01,
            )

            # A nine-cell terrain cut leaves a safe center after Warcraft II's
            # multi-band shoreline reconstruction; the inner five cells are kept
            # clear of generated objects and units.
            for x, y in route:
                for dy in range(-4, 5):
                    for dx in range(-4, 5):
                        nx, ny = x + dx, y + dy
                        if self._inside(nx, ny):
                            self.grid[self._index(nx, ny)] = self.options.base_material
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        nx, ny = x + dx, y + dy
                        if self._inside(nx, ny) and not self.occupancy[self._index(nx, ny)]:
                            self.protected_access.add(self._index(nx, ny))

    def _meets_placement_rules(self, x: int, y: int, type_id: int) -> bool:
        if tile_alignment_issue(type_id, x, y):
            return False
        if type_id in TOWN_HALL_TYPES:
            neighbors = self._placed_gold_mines
        elif type_id == GOLD_MINE_TYPE:
            neighbors = self._placed_halls
        else:
            return True
        return all(hall_mine_clearance_issue(type_id, x, y, *other) is None for other in neighbors)

    def _can_place(
        self,
        x: int,
        y: int,
        type_id: int,
        require_water: bool = False,
        allow_protected_access: bool = False,
    ) -> bool:
        fw, fh = self.footprint_for(type_id)
        fw, fh = max(1, fw), max(1, fh)
        if x < 0 or y < 0 or x + fw > self.width or y + fh > self.height:
            return False
        if not self._meets_placement_rules(x, y, type_id):
            return False
        for yy in range(y, y + fh):
            for xx in range(x, x + fw):
                idx = self._index(xx, yy)
                if self.occupancy[idx]:
                    return False
                if idx in self.protected_access and not allow_protected_access:
                    return False
                material = self.grid[idx]
                if require_water:
                    if material not in WATER_MATERIALS:
                        return False
                elif material not in LAND_MATERIALS:
                    return False
        return True

    def _occupy(self, x: int, y: int, type_id: int) -> None:
        if type_id in TOWN_HALL_TYPES:
            self._placed_halls.append((type_id, x, y))
        elif type_id == GOLD_MINE_TYPE:
            self._placed_gold_mines.append((type_id, x, y))
        fw, fh = self.footprint_for(type_id)
        for yy in range(max(0, y), min(self.height, y + max(1, fh))):
            for xx in range(max(0, x), min(self.width, x + max(1, fw))):
                self.occupancy[self._index(xx, yy)] = True

    def _place_near(
        self,
        center: tuple[int, int],
        type_id: int,
        owner: int,
        data: int,
        min_radius: int,
        max_radius: int,
        require_water: bool = False,
        allow_protected_access: bool = False,
    ) -> Optional[UnitRecord]:
        fw, fh = self.footprint_for(type_id)
        for radius in range(max(0, min_radius), max(min_radius, max_radius) + 1):
            phase = self.rng.random() * math.tau
            samples = max(16, radius * 8)
            for i in range(samples):
                angle = phase + math.tau * i / samples
                x = round(center[0] + math.cos(angle) * radius - fw / 2)
                y = round(center[1] + math.sin(angle) * radius - fh / 2)
                if self._can_place(
                    x, y, type_id, require_water=require_water,
                    allow_protected_access=allow_protected_access,
                ):
                    self._occupy(x, y, type_id)
                    return UnitRecord(x, y, type_id, owner, data)
        return None

    def _place_random(self, type_id: int, owner: int, data: int, require_water: bool = False) -> Optional[UnitRecord]:
        fw, fh = self.footprint_for(type_id)
        for _ in range(5000):
            x = self.rng.randint(0, max(0, self.width - fw))
            y = self.rng.randint(0, max(0, self.height - fh))
            if self._can_place(x, y, type_id, require_water=require_water):
                self._occupy(x, y, type_id)
                return UnitRecord(x, y, type_id, owner, data)
        return None

    def _place_near_angle(
        self,
        center: tuple[int, int],
        type_id: int,
        owner: int,
        data: int,
        target_radius: int,
        target_angle: float,
        radius_slack: int = 4,
        angle_steps: int = 18,
    ) -> Optional[UnitRecord]:
        """Place an object near a requested ring slot, expanding symmetrically.

        This is used for starting gold so every player receives resources at
        comparable distances instead of whichever random annulus point happened
        to be tested first.
        """
        fw, fh = self.footprint_for(type_id)
        angle_offsets = [0.0]
        for step in range(1, max(1, angle_steps) + 1):
            delta = (math.pi / max(8, angle_steps)) * step
            angle_offsets.extend((delta, -delta))
        radius_offsets = [0]
        for delta in range(1, max(0, radius_slack) + 1):
            radius_offsets.extend((delta, -delta))
        for roff in radius_offsets:
            radius = max(3, target_radius + roff)
            for aoff in angle_offsets:
                angle = target_angle + aoff
                x = round(center[0] + math.cos(angle) * radius - fw / 2)
                y = round(center[1] + math.sin(angle) * radius - fh / 2)
                if self._can_place(x, y, type_id):
                    self._occupy(x, y, type_id)
                    return UnitRecord(x, y, type_id, owner, data)
        return None

    def _player_mine_angle(self, start: tuple[int, int], player: int, mine_index: int, count: int) -> float:
        cx = (self.width - 1) / 2.0
        cy = (self.height - 1) / 2.0
        # Put the first mine generally toward the playable interior, then spread
        # additional mines around the start at equal angular intervals.
        inward = math.atan2(cy - start[1], cx - start[0])
        if count <= 1:
            return inward
        phase = (player * 0.61803398875 % 1.0) * (math.pi / 8.0)
        return inward + phase + math.tau * mine_index / count

    def _place_player_mines(
        self,
        start: tuple[int, int],
        player: int,
        units: list[UnitRecord],
        player_mines: list[list[UnitRecord]],
    ) -> None:
        count = max(0, int(self.options.mines_per_player))
        for mine_index in range(count):
            target_radius = max(4, int(self.options.mine_distance) + mine_index * 4)
            mine_data = self._varied_resource_data(self.options.gold_per_mine)
            angle = self._player_mine_angle(start, player, mine_index, count)
            mine = self._place_near_angle(
                start, GOLD_MINE_TYPE, 15, mine_data, target_radius, angle,
                radius_slack=4 if self.options.fairness_mode == "Competitive" else 6,
            )
            if mine is None and self.options.fairness_mode != "Wild":
                # Create a legal land pocket, then retry the same fair ring slot.
                fw, fh = self.footprint_for(GOLD_MINE_TYPE)
                px = round(start[0] + math.cos(angle) * target_radius - fw / 2)
                py = round(start[1] + math.sin(angle) * target_radius - fh / 2)
                if (
                    2 <= px < self.width - fw - 2
                    and 2 <= py < self.height - fh - 2
                    and self._meets_placement_rules(px, py, GOLD_MINE_TYPE)
                ):
                    self._draw_disk(px + fw // 2, py + fh // 2, max(5, max(fw, fh) + 2), self.options.base_material)
                    self._normalize_feature_edges()
                    mine = self._place_near_angle(start, GOLD_MINE_TYPE, 15, mine_data, target_radius, angle, radius_slack=6)
            if mine is None and self.options.fairness_mode != "Wild":
                mine = self._force_land_place_near(start, GOLD_MINE_TYPE, 15, mine_data, target_radius - 2, target_radius + 12)
            if mine is not None:
                units.append(mine)
                player_mines[player].append(mine)

    def _place_expansion_mine(self, starts, units, reachable, region=None):
        # Favor contested neutral gold in open areas rather than randomly
        # scattering mines on remote islands or directly beside a base.
        fw,fh=self.footprint_for(GOLD_MINE_TYPE)
        fw,fh=max(1,fw),max(1,fh)
        candidates=[]
        hw,hh=self.footprint_for(0x4A)
        hw,hh=max(4,hw),max(4,hh)
        if region is not None:
            sx,sy=starts[region]
            reach=max(27,round(min(self.width,self.height)*.32))
            positions=[(x,y) for y in range(max(2,sy-reach),min(self.height-fh-1,sy+reach+1))
                       for x in range(max(2,sx-reach),min(self.width-fw-1,sx+reach+1))
                       if 12**2<=self._distance_sq((x+fw//2,y+fh//2),(sx,sy))<=reach**2
                       and region==min(range(len(starts)),key=lambda i:self._distance_sq(starts[i],(x+fw//2,y+fh//2)))]
        else:
            positions=[(self.rng.randrange(max(1,self.width-fw+1)),self.rng.randrange(max(1,self.height-fh+1))) for _ in range(min(3500,max(800,self.width*self.height//3)))]
        for x,y in positions:
            if not self._can_place(x,y,GOLD_MINE_TYPE):
                continue
            cx,cy=x+fw//2,y+fh//2
            if self._index(cx,cy) not in reachable:
                continue
            distances=[math.hypot(cx-sx,cy-sy) for sx,sy in starts]
            ds=sorted(distances)
            if region is not None and (distances[region]>ds[0]+0.01 or distances[region]>max(27,min(self.width,self.height)*.32)):
                continue
            if ds and ds[0]<max(12,self.options.mine_distance+4):
                continue
            ring=[(xx,yy) for yy in range(y-2,y+fh+2) for xx in range(x-2,x+fw+2)
                  if not(x<=xx<x+fw and y<=yy<y+fh)]
            clear=sum(self._inside(xx,yy) and self.grid[self._index(xx,yy)] in LAND_MATERIALS
                      and not self.occupancy[self._index(xx,yy)] for xx,yy in ring)
            if clear < len(ring)*0.7:
                continue
            separation=min((math.hypot(cx-m.x-fw//2,cy-m.y-fh//2) for m in units if m.type_id==GOLD_MINE_TYPE),default=100)
            if separation<9:
                continue
            pads=[]
            for px,py in ((x-fw-hw-3,y),(x+fw+3,y),(x,y-hh-3),(x,y+fh+3)):
                if px<2 or py<2 or px+hw+2>self.width or py+hh+2>self.height:continue
                cells=[self._index(xx,yy) for yy in range(py,py+hh) for xx in range(px,px+hw)]
                allowed=LAND_MATERIALS | ({"forest"} if region is not None else set())
                if any(self.occupancy[i] or i in self.protected_access or i in self.protected_terrain or self.grid[i] not in allowed for i in cells):continue
                buffer=[self._index(xx,yy) for yy in range(py-1,py+hh+1) for xx in range(px-1,px+hw+1)]
                if any(self.grid[i] not in allowed or (i in self.protected_terrain and self.protected_terrain[i] not in LAND_MATERIALS) for i in buffer):continue
                if not any(i in reachable for i in buffer):continue
                if sum(self.grid[i]=="forest" for i in buffer)>len(buffer)//2:continue
                if any(hall_mine_clearance_issue(0x4A,px,py,u.type_id,u.x,u.y) for u in units if u.type_id==GOLD_MINE_TYPE):continue
                pads.append((sum(self.grid[i]=='forest' for i in buffer),px,py,cells))
            if not pads:continue
            fairness=(ds[1]-ds[0]) if len(ds)>1 else 0
            ideal=max(16,min(self.width,self.height)*0.28)
            score=clear/len(ring)*25+min(separation,30)*0.7-fairness*0.7-abs(ds[0]-ideal)*0.6
            if region is not None:
                score += fairness*.95-abs(ds[0]-max(18,min(self.width,self.height)*.18))*1.4
            cut,px,py,cells=min(pads)
            candidates.append((score-cut*.5,x,y,(px,py,cells)))
        if not candidates:
            return None
        _,x,y,(px,py,cells)=max(candidates)
        for yy in range(py-1,py+hh+1):
            for xx in range(px-1,px+hw+1):
                i=self._index(xx,yy)
                self.grid[i]=self.options.base_material
                self.protected_terrain[i]=self.options.base_material
                if not self.occupancy[i]:self.protected_access.add(i)
        for i in cells:self.protected_access.add(i)
        self._expansion_pads=getattr(self,'_expansion_pads',[])+[(x,y,px,py,hw,hh)]
        self._occupy(x,y,GOLD_MINE_TYPE)
        self._reserve_object_halo(UnitRecord(x,y,GOLD_MINE_TYPE,15,0),1)
        return UnitRecord(x,y,GOLD_MINE_TYPE,15,self._varied_resource_data(self.options.gold_per_mine))

    def _nearby_forest_count(self, start: tuple[int, int]) -> int:
        radius = max(
            int(self.options.starting_forest_distance) + 8,
            int(self.options.clear_radius) + 10,
        )
        radius_sq = radius * radius
        return sum(
            1
            for y in range(max(0, start[1] - radius), min(self.height, start[1] + radius + 1))
            for x in range(max(0, start[0] - radius), min(self.width, start[0] + radius + 1))
            if self._distance_sq(start, (x, y)) <= radius_sq
            and self.grid[self._index(x, y)] == "forest"
        )

    def _ensure_starting_forests(self, starts: list[tuple[int, int]]) -> None:
        """Guarantee a fair, reachable chopping area near every player start.

        The repair is deliberately performed against the *normalized* terrain.
        Candidate patches must be on land reachable from the player, clear of the
        hall/mine access reservation, and far enough from water or rock that the
        next shoreline/feature normalization pass cannot erase the forest core.
        Several deterministic repair passes are allowed because a legal Warcraft
        II forest edge consumes some of the raw cells around every patch.
        """
        required = max(0, int(self.options.minimum_forest_tiles_per_player))
        if required <= 0 or not starts:
            self._starting_forest_counts = [self._nearby_forest_count(start) for start in starts]
            return

        minimum_start_radius = max(3, int(self.options.clear_radius) + 3)
        target_distance = max(minimum_start_radius + 2, int(self.options.starting_forest_distance))
        nearby_radius = max(target_distance + 8, minimum_start_radius + 10)
        cx = (self.width - 1) / 2.0
        cy = (self.height - 1) / 2.0

        # Re-normalize after each pass. This makes the measured guarantee describe
        # actual chop-ready forest tiles in the saved map rather than temporary raw
        # paint that later disappears into a coast/light-ground separator.
        for repair_pass in range(7):
            counts = [self._nearby_forest_count(start) for start in starts]
            target = max(required,min(required*2,round(max(counts,default=0)*.65))) if self.options.playable_bases and self.options.fairness_mode!='Wild' else required
            if all(count >= target for count in counts):
                break

            access_distance = (
                self._distance_to_mask(set(self.protected_access))
                if self.protected_access else [999] * (self.width * self.height)
            )
            changed = False
            for player, start in enumerate(starts):
                current = self._nearby_forest_count(start)
                if current >= target:
                    continue
                missing = target - current
                reachable = self._reachable_land(start)
                if not reachable:
                    continue

                # Later passes broaden the legal search ring but never enter the
                # starting clearing or the protected route to the gold mine.
                max_radius = min(nearby_radius + repair_pass * 2, nearby_radius + 10)
                center_candidates: list[tuple[float, int, int]] = []
                outward = math.atan2(start[1] - cy, start[0] - cx)
                for y in range(max(1, start[1] - max_radius), min(self.height - 1, start[1] + max_radius + 1)):
                    for x in range(max(1, start[0] - max_radius), min(self.width - 1, start[0] + max_radius + 1)):
                        idx = self._index(x, y)
                        distance = math.sqrt(self._distance_sq(start, (x, y)))
                        if distance < minimum_start_radius or distance > max_radius:
                            continue
                        if idx not in reachable or idx in self.protected_access or access_distance[idx] < 3:
                            continue
                        if idx in self.protected_terrain or self.occupancy[idx]:
                            continue
                        if self.grid[idx] not in LAND_MATERIALS | {"forest"}:
                            continue

                        # Require a land cushion around the candidate center. A
                        # two-cell cushion is enough for forest/light-ground edges
                        # and prevents water/rock normalization from consuming it.
                        usable = 0
                        hostile = 0
                        for ny in range(max(0, y - 3), min(self.height, y + 4)):
                            for nx in range(max(0, x - 3), min(self.width, x + 4)):
                                nidx = self._index(nx, ny)
                                if (nx - x) ** 2 + (ny - y) ** 2 > 10:
                                    continue
                                if (
                                    nidx in reachable
                                    and nidx not in self.protected_access
                                    and access_distance[nidx] >= 2
                                    and nidx not in self.protected_terrain
                                    and not self.occupancy[nidx]
                                    and self.grid[nidx] in LAND_MATERIALS | {"forest"}
                                ):
                                    usable += 1
                                elif self.grid[nidx] in WATER_MATERIALS | COAST_MATERIALS | {"mountains"}:
                                    hostile += 1
                        if usable < 18:
                            continue
                        angle = math.atan2(y - start[1], x - start[0])
                        # Prefer the outward side (opposite the usual inward mine)
                        # but allow any reachable side when islands or map edges
                        # make that impossible.
                        alignment = math.cos(angle - outward)
                        score = (
                            usable * 8.0
                            - hostile * 18.0
                            - abs(distance - target_distance) * 2.0
                            + alignment * 7.0
                            + (((idx * 1103515245 + int(self.options.seed)) & 0xFFFF) / 65535.0)
                        )
                        center_candidates.append((score, x, y))

                center_candidates.sort(reverse=True)
                placed_for_player = False
                for _score, pcx, pcy in center_candidates[:80]:
                    patch_radius = max(3, min(8, math.ceil(math.sqrt((missing + 18) / math.pi)) + repair_pass // 3))
                    cells: list[int] = []
                    for y in range(max(0, pcy - patch_radius), min(self.height, pcy + patch_radius + 1)):
                        for x in range(max(0, pcx - patch_radius), min(self.width, pcx + patch_radius + 1)):
                            if (x - pcx) ** 2 + (y - pcy) ** 2 > patch_radius * patch_radius:
                                continue
                            idx = self._index(x, y)
                            distance_from_start = math.sqrt(self._distance_sq(start, (x, y)))
                            if distance_from_start < minimum_start_radius or distance_from_start > max_radius + 2:
                                continue
                            if idx not in reachable or idx in self.protected_access or access_distance[idx] < 2:
                                continue
                            if idx in self.protected_terrain or self.occupancy[idx]:
                                continue
                            if self.grid[idx] not in LAND_MATERIALS | {"forest"}:
                                continue
                            cells.append(idx)
                    if len(cells) < max(8, min(missing, 18)):
                        continue
                    desired = min(len(cells), max(missing + 14, round(missing * 1.55)))
                    cells.sort(key=lambda idx: (
                        self._distance_sq((idx % self.width, idx // self.width), (pcx, pcy)),
                        ((idx * 1103515245 + int(self.options.seed) + player * 977) & 0x7FFFFFFF),
                    ))
                    for idx in cells[:desired]:
                        self.grid[idx] = "forest"
                    changed = True
                    placed_for_player = True
                    break

                # Emergency fallback: use the best individual reachable land cells
                # in the ring. They are grouped by distance to avoid a noisy scatter.
                if not placed_for_player:
                    fallback: list[tuple[float, int]] = []
                    for idx in reachable:
                        x, y = idx % self.width, idx // self.width
                        distance = math.sqrt(self._distance_sq(start, (x, y)))
                        if not (minimum_start_radius <= distance <= max_radius):
                            continue
                        if idx in self.protected_access or access_distance[idx] < 2:
                            continue
                        if idx in self.protected_terrain or self.occupancy[idx]:
                            continue
                        if self.grid[idx] not in LAND_MATERIALS | {"forest"}:
                            continue
                        fallback.append((abs(distance - target_distance), idx))
                    fallback.sort(key=lambda item: (item[0], item[1]))
                    for _distance, idx in fallback[:missing + 24]:
                        self.grid[idx] = "forest"
                        changed = True

            if not changed:
                break
            self._normalize_feature_edges()

        # If a start sits on a narrow island or between large feature bands, the
        # legal-edge filters may leave no natural patch large enough. Expand a
        # compact lumber pocket and reserve a walkable approach rather than
        # silently accepting an unfair zero-tree start.
        for player, start in enumerate(starts):
            for emergency_pass in range(3):
                current = self._nearby_forest_count(start)
                if current >= required:
                    break
                missing = required - current
                forest_radius = max(4, min(7, math.ceil(math.sqrt((missing + 12) / math.pi))))
                land_radius = forest_radius + 7
                candidates: list[tuple[float, int, int]] = []
                outward = math.atan2(start[1] - cy, start[0] - cx)
                search_radius = nearby_radius + 6 + emergency_pass * 3
                for y in range(land_radius, self.height - land_radius):
                    for x in range(land_radius, self.width - land_radius):
                        distance = math.sqrt(self._distance_sq(start, (x, y)))
                        if not (minimum_start_radius + 2 <= distance <= search_radius):
                            continue
                        blocked = 0
                        existing_inner_forest = 0
                        for ny in range(y - forest_radius, y + forest_radius + 1):
                            for nx in range(x - forest_radius, x + forest_radius + 1):
                                if (nx - x) ** 2 + (ny - y) ** 2 > forest_radius * forest_radius:
                                    continue
                                idx = self._index(nx, ny)
                                if idx in self.protected_terrain or self.occupancy[idx]:
                                    blocked += 1
                                if self.grid[idx] == "forest":
                                    existing_inner_forest += 1
                        if blocked:
                            continue
                        angle = math.atan2(y - start[1], x - start[0])
                        alignment = math.cos(angle - outward)
                        # Later emergency passes must create a second grove rather
                        # than repeatedly selecting the already-filled first one.
                        score = (
                            -abs(distance - target_distance) * 2.0
                            + alignment * 5.0
                            - existing_inner_forest * 12.0
                        )
                        candidates.append((score, x, y))
                if not candidates:
                    break
                candidates.sort(reverse=True)
                _score, pcx, pcy = candidates[0]

                # Build a large ground cushion so the full water/coast chain can
                # fit outside the forest instead of deleting it during repair.
                for y in range(pcy - land_radius, pcy + land_radius + 1):
                    for x in range(pcx - land_radius, pcx + land_radius + 1):
                        if (x - pcx) ** 2 + (y - pcy) ** 2 > land_radius * land_radius:
                            continue
                        idx = self._index(x, y)
                        if idx not in self.protected_terrain and not self.occupancy[idx]:
                            self.grid[idx] = self.options.base_material

                # Reserve a two-tile-wide route ending at the edge of the patch.
                dx, dy = pcx - start[0], pcy - start[1]
                length = max(1.0, math.hypot(dx, dy))
                approach = (
                    round(pcx - dx / length * (forest_radius + 1)),
                    round(pcy - dy / length * (forest_radius + 1)),
                )
                for rx, ry in self._line_cells(start, approach):
                    for oy in range(-2, 3):
                        for ox in range(-2, 3):
                            nx, ny = rx + ox, ry + oy
                            if self._inside(nx, ny):
                                idx = self._index(nx, ny)
                                if idx not in self.protected_terrain and not self.occupancy[idx]:
                                    self.grid[idx] = self.options.base_material
                                if abs(ox) <= 1 and abs(oy) <= 1 and not self.occupancy[idx]:
                                    self.protected_access.add(idx)

                forest_cells: list[int] = []
                for y in range(pcy - forest_radius, pcy + forest_radius + 1):
                    for x in range(pcx - forest_radius, pcx + forest_radius + 1):
                        if (x - pcx) ** 2 + (y - pcy) ** 2 > forest_radius * forest_radius:
                            continue
                        idx = self._index(x, y)
                        if idx in self.protected_access or idx in self.protected_terrain or self.occupancy[idx]:
                            continue
                        forest_cells.append(idx)
                forest_cells.sort(key=lambda idx: (
                    self._distance_sq((idx % self.width, idx // self.width), (pcx, pcy)),
                    ((idx * 1103515245 + int(self.options.seed) + player * 977) & 0x7FFFFFFF),
                ))
                for idx in forest_cells[:max(missing + 18, round(missing * 1.5))]:
                    self.grid[idx] = "forest"
                self._normalize_feature_edges()

        # Exact final top-up. At this point every emergency grove has a legal
        # ground cushion, so adding interior forest cells cannot create a
        # water/rock three-way edge. No later center-grid normalization runs.
        for player, start in enumerate(starts):
            current = self._nearby_forest_count(start)
            if current >= required:
                continue
            missing = required - current
            radius = max(
                int(self.options.starting_forest_distance) + 8,
                int(self.options.clear_radius) + 10,
            )
            reachable = self._reachable_land(start)
            candidates: list[tuple[int, int, int]] = []
            existing_forest = [
                idx for idx, material in enumerate(self.grid)
                if material == "forest" and self._distance_sq(start, (idx % self.width, idx // self.width)) <= radius * radius
            ]
            for y in range(max(1, start[1] - radius), min(self.height - 1, start[1] + radius + 1)):
                for x in range(max(1, start[0] - radius), min(self.width - 1, start[0] + radius + 1)):
                    idx = self._index(x, y)
                    distance_sq = self._distance_sq(start, (x, y))
                    if distance_sq > radius * radius or distance_sq < minimum_start_radius * minimum_start_radius:
                        continue
                    if idx not in reachable or idx in self.protected_access:
                        continue
                    if idx in self.protected_terrain or self.occupancy[idx]:
                        continue
                    if self.grid[idx] not in LAND_MATERIALS | {"forest"}:
                        continue
                    # Keep a ground approach on at least one orthogonal side.
                    orthogonal = [
                        self._index(nx, ny) for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                        if self._inside(nx, ny)
                    ]
                    if not any(self.grid[nidx] in LAND_MATERIALS and nidx not in self.protected_access for nidx in orthogonal):
                        continue
                    cluster_distance = min(
                        (self._distance_sq((x, y), (fidx % self.width, fidx // self.width)) for fidx in existing_forest),
                        default=distance_sq,
                    )
                    candidates.append((cluster_distance, distance_sq, idx))
            candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            for _cluster_distance, _distance_sq_value, idx in candidates[:missing]:
                self.grid[idx] = "forest"

        self._starting_forest_counts = [self._nearby_forest_count(start) for start in starts]

    def _water_components(self) -> list[set[int]]:
        remaining = {idx for idx, material in enumerate(self.grid) if material in WATER_MATERIALS}
        components: list[set[int]] = []
        while remaining:
            first = remaining.pop()
            component = {first}
            queue = [first]
            while queue:
                idx = queue.pop()
                x, y = idx % self.width, idx // self.width
                for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                    if not self._inside(nx, ny):
                        continue
                    nidx = self._index(nx, ny)
                    if nidx in remaining:
                        remaining.remove(nidx)
                        component.add(nidx)
                        queue.append(nidx)
            components.append(component)
        components.sort(key=len, reverse=True)
        return components

    def _water_component_depths(self, component: set[int]) -> list[int]:
        """Measure each water cell's distance from the nearest shoreline."""
        boundary: set[int] = set()
        for idx in component:
            x, y = idx % self.width, idx // self.width
            if x == 0 or y == 0 or x == self.width - 1 or y == self.height - 1:
                boundary.add(idx)
                continue
            if any(self._index(nx, ny) not in component for nx, ny in self._neighbors8(x, y)):
                boundary.add(idx)
        return self._distance_to_mask(boundary or component, restrict=component)

    def _place_oil_in_component(
        self, component: set[int], owner: int, data: int, existing: list[UnitRecord]
    ) -> Optional[UnitRecord]:
        """Place oil using real water depth instead of map-edge clearance.

        The old score used distance from the map border, so a shoreline cell near
        the center of the map could beat the middle of the lake.  This version
        scores candidates by distance from the component's own shore, then spreads
        additional patches through the deep basin.
        """
        fw, fh = self.footprint_for(OIL_PATCH_TYPE)
        depths = self._water_component_depths(component)
        mode = (self.options.oil_placement_mode or "Deep water preferred").strip().lower()
        requested_depth = max(0, int(self.options.oil_min_shore_distance))
        requested_spacing = max(0, int(self.options.oil_min_spacing))

        existing_centers: list[tuple[int, int]] = []
        for unit in existing:
            ux = unit.x + max(1, fw) // 2
            uy = unit.y + max(1, fh) // 2
            if self._inside(ux, uy) and self._index(ux, uy) in component:
                existing_centers.append((ux, uy))

        candidates = []
        relaxed = []
        for idx in component:
            x, y = idx % self.width, idx // self.width
            px = x - fw // 2
            py = y - fh // 2
            if not self._can_place(px, py, OIL_PATCH_TYPE, require_water=True):
                continue
            depth = depths[idx]
            nearest = min(
                (self._distance_sq((x, y), center) for center in existing_centers),
                default=self.width * self.width + self.height * self.height,
            )
            spacing_ok = not existing_centers or nearest >= requested_spacing * requested_spacing
            depth_ok = depth >= requested_depth
            random_tie = self.rng.random()

            if mode == "deep water only" and not depth_ok:
                continue
            if mode == "anywhere":
                score = (int(spacing_ok), nearest, depth, random_tie, px, py)
            elif mode == "mixed depths":
                # Alternate between deep and broadly spaced placements. The first
                # patch in each body is always driven toward its deepest basin.
                prefer_deep = len(existing_centers) % 2 == 0
                score = (
                    int(spacing_ok),
                    int(depth_ok) if prefer_deep else 1,
                    depth if prefer_deep else nearest,
                    nearest if prefer_deep else depth,
                    random_tie, px, py,
                )
            else:  # Deep water preferred
                score = (int(spacing_ok), int(depth_ok), nearest, depth, random_tie, px, py)
            relaxed.append((score, depth, px, py))
            if spacing_ok and (depth_ok or mode in {"anywhere", "mixed depths"}):
                candidates.append((score, depth, px, py))

        pool = candidates or relaxed
        if not pool:
            return None
        pool.sort(reverse=True)
        _score, depth, x, y = pool[0]
        self._occupy(x, y, OIL_PATCH_TYPE)
        self._oil_depths.append(int(depth))
        return UnitRecord(x, y, OIL_PATCH_TYPE, owner, data)

    def _naval_basin_usable(self, component: set[int]) -> bool:
        # A 3x3 oil patch needs more than a tiny puddle. Require a
        # connected cluster of even-aligned 2x2 open-water cells, with
        # sufficient room for several tankers and a fleet to maneuver.
        if len(component) < 64:
            return False
        cells = set()
        for i in component:
            x,y=i%self.width,i//self.width
            if x%2 or y%2 or x+1>=self.width or y+1>=self.height:
                continue
            if {i,i+1,i+self.width,i+self.width+1} <= component:
                cells.add((x,y))
        remaining=set(cells)
        while remaining:
            root=remaining.pop()
            stack=[root]
            size=1
            while stack:
                x,y=stack.pop()
                for n in ((x-2,y),(x+2,y),(x,y-2),(x,y+2)):
                    if n in remaining:
                        remaining.remove(n);stack.append(n);size+=1
            if size>=12:
                return True
        return False

    def _place_oil_patches(self, units: list[UnitRecord]) -> tuple[int, int]:
        components = [
            component for component in self._water_components()
            if len(component) >= max(4, int(self.options.minimum_water_body_size))
        ]
        minimum_each = max(0, int(self.options.oil_per_water_body))
        requested_total = max(0, int(self.options.oil_patches))
        # Automatic deposits should not make every decorative lake a
        # naval economy. Explicit global oil requests remain supported.
        if self.options.playable_bases and not requested_total:
            components = [c for c in components if self._naval_basin_usable(c)]
        placed: list[UnitRecord] = []

        # Guarantee the configured minimum in every meaningful body of water.
        for component in components:
            for _ in range(minimum_each):
                patch = self._place_oil_in_component(
                    component, 15, self._varied_resource_data(self.options.oil_per_patch), placed
                )
                if patch is None:
                    break
                placed.append(patch)
                units.append(patch)

        # The old Oil patches field remains a global minimum. Distribute extras
        # across bodies, favoring larger bodies while keeping patches spread out.
        target_total = max(requested_total, minimum_each * len(components))
        component_order = sorted(components, key=len, reverse=True)
        attempts = 0
        while len(placed) < target_total and component_order and attempts < target_total * max(4, len(component_order)):
            component = component_order[attempts % len(component_order)]
            patch = self._place_oil_in_component(
                component, 15, self._varied_resource_data(self.options.oil_per_patch), placed
            )
            attempts += 1
            if patch is not None:
                placed.append(patch)
                units.append(patch)

        # If oil was explicitly requested but the generator made no usable water,
        # Balanced/Competitive mode creates a small valid body rather than silently
        # dropping the resource request.
        if target_total and not placed and self.options.fairness_mode != "Wild":
            patch = self._force_oil_patch(15, self._varied_resource_data(self.options.oil_per_patch))
            if patch is not None:
                placed.append(patch)
                units.append(patch)
                components = self._water_components()

        bodies_with_oil = 0
        for component in components:
            if any(self._index(u.x + max(1, self.footprint_for(u.type_id)[0]) // 2, u.y + max(1, self.footprint_for(u.type_id)[1]) // 2) in component for u in placed):
                bodies_with_oil += 1
        return len(components), bodies_with_oil

    def _force_land_place_near(
        self,
        center: tuple[int, int],
        type_id: int,
        owner: int,
        data: int,
        min_radius: int,
        max_radius: int,
    ) -> Optional[UnitRecord]:
        fw, fh = self.footprint_for(type_id)
        for radius in range(max(0, min_radius), max(min_radius, max_radius) + 1):
            phase = self.rng.random() * math.tau
            for i in range(max(24, radius * 10)):
                angle = phase + math.tau * i / max(24, radius * 10)
                x = round(center[0] + math.cos(angle) * radius - fw / 2)
                y = round(center[1] + math.sin(angle) * radius - fh / 2)
                if x < 2 or y < 2 or x + fw + 2 >= self.width or y + fh + 2 >= self.height:
                    continue
                if not self._meets_placement_rules(x, y, type_id):
                    continue
                if any(
                    self.occupancy[self._index(xx, yy)]
                    for yy in range(y, y + max(1, fh))
                    for xx in range(x, x + max(1, fw))
                ):
                    continue
                padding = max(4, max(fw, fh) + 2)
                self._draw_disk(x + fw // 2, y + fh // 2, padding, self.options.base_material)
                self._normalize_feature_edges()
                if self._can_place(x, y, type_id):
                    self._occupy(x, y, type_id)
                    return UnitRecord(x, y, type_id, owner, data)
        return None

    def _force_oil_patch(self, owner: int, data: int) -> Optional[UnitRecord]:
        fw, fh = self.footprint_for(OIL_PATCH_TYPE)
        # Prefer room for shoreline on both sides. Narrow maps can use any
        # odd anchor whose footprint fits.
        xs = range(5, self.width - fw - 4, 2) or range(1, self.width - fw + 1, 2)
        ys = range(5, self.height - fh - 4, 2) or range(1, self.height - fh + 1, 2)
        if not xs or not ys:
            return None
        for _ in range(300):
            x, y = self.rng.choice(xs), self.rng.choice(ys)
            if any(
                self.occupancy[self._index(xx, yy)]
                for yy in range(y, y + max(1, fh))
                for xx in range(x, x + max(1, fw))
            ):
                continue
            self._draw_disk(x + fw // 2, y + fh // 2, max(5, max(fw, fh) + 3), "dark_water")
            self._normalize_feature_edges()
            if self._can_place(x, y, OIL_PATCH_TYPE, require_water=True):
                self._occupy(x, y, OIL_PATCH_TYPE)
                return UnitRecord(x, y, OIL_PATCH_TYPE, owner, data)
        return None

    def _asymmetry_percent(self) -> float:
        if not self.grid:
            return 0.0
        horizontal = 0
        vertical = 0
        comparisons = 0
        for y in range(self.height):
            for x in range(self.width):
                value = self.grid[self._index(x, y)]
                horizontal += value != self.grid[self._index(self.width - 1 - x, y)]
                vertical += value != self.grid[self._index(x, self.height - 1 - y)]
                comparisons += 2
        return round(100.0 * (horizontal + vertical) / max(1, comparisons), 1)

    def _buildable_area(self, start: tuple[int, int]) -> int:
        radius = max(5, self.options.clear_radius + 4)
        total = 0
        for y in range(max(0, start[1] - radius), min(self.height, start[1] + radius + 1)):
            for x in range(max(0, start[0] - radius), min(self.width, start[0] + radius + 1)):
                if self.grid[self._index(x, y)] in LAND_MATERIALS:
                    total += 1
        return total

    def _evaluate_quality(
        self,
        starts: list[tuple[int, int]],
        player_mines: list[list[UnitRecord]],
        connected: bool | None = None,
    ) -> tuple[float, tuple[tuple[int, int, int], ...], tuple[str, ...]]:
        if connected is None:
            connected = self._all_starts_connected(starts)
        metrics: list[tuple[int, int, int]] = []
        for player, start in enumerate(starts):
            mines = player_mines[player] if player < len(player_mines) else []
            mine_distances = []
            for mine in mines:
                fw, fh = self.footprint_for(mine.type_id)
                mine_center = (mine.x + max(1, fw) // 2, mine.y + max(1, fh) // 2)
                mine_distances.append(round(math.sqrt(self._distance_sq(start, mine_center))))
            nearest = min(mine_distances, default=-1)
            metrics.append((self._buildable_area(start), len(mines), nearest))

        warnings: list[str] = []
        if self.options.guarantee_connected_starts and not connected:
            warnings.append("One or more player starts are not connected by land.")
        expected_mines = max(0, self.options.mines_per_player)
        if any(metric[1] < expected_mines for metric in metrics):
            warnings.append("At least one player did not receive every requested nearby gold mine.")

        expected_forest = max(0, int(self.options.minimum_forest_tiles_per_player))
        forest_counts = [self._nearby_forest_count(start) for start in starts]
        if expected_forest and any(count < expected_forest for count in forest_counts):
            warnings.append("At least one player has fewer nearby chop-ready forest tiles than requested.")

        areas = [metric[0] for metric in metrics]
        area_ratio = min(areas) / max(areas) if areas and max(areas) else 1.0
        distances = [metric[2] for metric in metrics if metric[2] >= 0]
        distance_ratio = min(distances) / max(distances) if distances and max(distances) else 1.0
        if area_ratio < 0.72:
            warnings.append("Starting buildable-area sizes vary by more than 28%.")
        if expected_mines and len(distances) == len(starts) and distance_ratio < 0.72:
            warnings.append("Nearest starting-mine distances vary by more than 28%.")

        mine_completion = (
            sum(min(metric[1], expected_mines) for metric in metrics) / max(1, expected_mines * len(metrics))
            if expected_mines else 1.0
        )
        score = 0.0
        score += 35.0 if (connected or not self.options.guarantee_connected_starts) else 0.0
        score += 25.0 * mine_completion
        score += 15.0 * area_ratio
        score += 15.0 * distance_ratio
        if expected_forest:
            forest_completion = sum(min(count, expected_forest) for count in forest_counts) / max(
                1, expected_forest * len(forest_counts)
            )
            score -= 12.0 * (1.0 - forest_completion)
            if forest_counts and max(forest_counts):
                forest_ratio = min(forest_counts) / max(forest_counts)
                score -= 5.0 * max(0.0, 0.75 - forest_ratio)
        material_types = len(set(self.grid))
        score += min(5.0, material_types * 0.9)
        target_asym = max(20.0, self.options.asymmetry_strength * 0.72) if "asymmetric" in self._style else 20.0
        asymmetry = self._asymmetry_percent()
        score += 5.0 * min(1.0, asymmetry / target_asym)
        if self.options.fairness_mode == "Wild":
            # In wild mode, reward visual asymmetry more and do not over-penalize uneven starts.
            score += min(8.0, asymmetry / 12.5)
        return round(min(100.0, score), 1), tuple(metrics), tuple(warnings)

    @staticmethod
    def _resource_data(amount: int) -> int:
        if amount < 0 or amount % 2500:
            raise ValueError("Gold and oil amounts must be non-negative multiples of 2,500.")
        raw = amount // 2500
        if raw > 0xFFFF:
            raise ValueError("Resource amount exceeds the UNIT record limit.")
        return raw

    def _distance_to_mask(self, mask: set[int], restrict: Optional[set[int]] = None) -> list[int]:
        infinity = self.width + self.height + 100
        distances = [infinity] * (self.width * self.height)
        queue = deque()
        for idx in mask:
            if 0 <= idx < len(distances):
                distances[idx] = 0
                queue.append(idx)
        while queue:
            idx = queue.popleft()
            x, y = idx % self.width, idx // self.width
            next_distance = distances[idx] + 1
            for nx, ny in self._neighbors8(x, y):
                nidx = self._index(nx, ny)
                if restrict is not None and nidx not in restrict:
                    continue
                if next_distance < distances[nidx]:
                    distances[nidx] = next_distance
                    queue.append(nidx)
        return distances

    def _octile_distance_to_mask(self, mask: set[int]) -> list[int]:
        """Approximate Euclidean distance in tenths of a tile.

        A two-pass 10/14 chamfer transform is fast enough to run repeatedly while
        generating maps and produces rounded offsets around diagonal coastlines.
        The previous eight-neighbor BFS measured Chebyshev distance, whose equal-
        distance contours are squares—the exact artifact visible in dark mud.
        """
        infinity = (self.width + self.height + 100) * 14
        distances = [infinity] * (self.width * self.height)
        for idx in mask:
            if 0 <= idx < len(distances):
                distances[idx] = 0

        for y in range(self.height):
            for x in range(self.width):
                idx = self._index(x, y)
                value = distances[idx]
                if x > 0:
                    value = min(value, distances[idx - 1] + 10)
                if y > 0:
                    value = min(value, distances[idx - self.width] + 10)
                    if x > 0:
                        value = min(value, distances[idx - self.width - 1] + 14)
                    if x + 1 < self.width:
                        value = min(value, distances[idx - self.width + 1] + 14)
                distances[idx] = value

        for y in range(self.height - 1, -1, -1):
            for x in range(self.width - 1, -1, -1):
                idx = self._index(x, y)
                value = distances[idx]
                if x + 1 < self.width:
                    value = min(value, distances[idx + 1] + 10)
                if y + 1 < self.height:
                    value = min(value, distances[idx + self.width] + 10)
                    if x > 0:
                        value = min(value, distances[idx + self.width - 1] + 14)
                    if x + 1 < self.width:
                        value = min(value, distances[idx + self.width + 1] + 14)
                distances[idx] = value
        return distances

    def _protect_existing_objects(self) -> None:
        """Reserve valid terrain beneath UNIT records the user chose to preserve."""
        for unit in self.existing_units:
            fw, fh = self.footprint_for(unit.type_id)
            fw, fh = max(1, fw), max(1, fh)
            movement = self.movement_for(unit.type_id)
            requires_water = movement == 2 or unit.type_id == 0x5D
            material = "dark_water" if requires_water else self.options.base_material
            # Leave enough material around the full footprint for Warcraft II's
            # multi-cell coast/feature transition bands; otherwise a light-coast
            # ring can creep under the preserved building after normalization.
            # Beta 0.13 keeps a full solid light-water shelf and a full solid dark-coast
            # cell around the boundary, so preserved objects need the wider band.
            padding = 8 if requires_water else 7
            cx = unit.x + fw // 2
            cy = unit.y + fh // 2
            radius = max(fw, fh) // 2 + padding
            self._draw_disk(cx, cy, radius, material)
            radius_sq = radius * radius
            for y in range(max(0, cy - radius), min(self.height, cy + radius + 1)):
                for x in range(max(0, cx - radius), min(self.width, cx + radius + 1)):
                    if (x - cx) ** 2 + (y - cy) ** 2 <= radius_sq:
                        self.protected_terrain[self._index(x, y)] = material

    def _normalize_feature_edges(self) -> None:
        """Rebuild terrain with only transition combinations that exist in Warcraft II."""
        base = self.options.base_material
        raw = list(self.grid)
        water_mask = {idx for idx, value in enumerate(raw) if value in WATER_MATERIALS}
        forest_mask = {idx for idx, value in enumerate(raw) if value == "forest"}
        mountain_mask = {idx for idx, value in enumerate(raw) if value == "mountains"}
        dark_mask = {idx for idx, value in enumerate(raw) if value == "dark_ground"}

        result = [base] * len(raw)
        protected: set[int] = set(self.protected_terrain)
        for idx, material in self.protected_terrain.items():
            if 0 <= idx < len(result):
                result[idx] = material

        # Keep the water footprint stable across repeated repair passes. The
        # previous implementation treated its newly-created outer light-water
        # shelf as fresh water on the next pass, so every normalization expanded
        # the lake by one tile and could eventually flood a starting base.
        #
        # Two light-water layers are carved *inside* the existing water region.
        # The first outside dark-coast cell is only the required mixed boundary.
        # Do not follow it with a solid dark-mud strip: Warcraft II's normal
        # visible coast is light mud, so the full shoreline cell is light coast.
        water_cost = self._octile_distance_to_mask(water_mask) if water_mask else [9990] * len(raw)
        water_distance = [min(999, (cost + 13) // 14) for cost in water_cost]
        if water_mask:
            boundary = set()
            for idx in water_mask:
                x, y = idx % self.width, idx // self.width
                if any(self._index(nx, ny) not in water_mask for nx, ny in self._neighbors8(x, y)):
                    boundary.add(idx)
            inside_depth = self._distance_to_mask(boundary, restrict=water_mask) if boundary else [999] * len(raw)
            ground_tail = spaced_material_path("light_ground", base) or ("light_ground", base)
            outside_path = ("dark_coast", "light_coast", "light_coast") + tuple(ground_tail)
            for idx in range(len(result)):
                if idx in self.protected_terrain:
                    continue
                if idx in water_mask:
                    # Boundary plus one complete inner shelf remain light water.
                    result[idx] = "light_water" if inside_depth[idx] <= 1 else "dark_water"
                    protected.add(idx)
                else:
                    distance = water_distance[idx]
                    if 0 < distance <= len(outside_path):
                        result[idx] = outside_path[distance - 1]
                        if result[idx] in WATER_MATERIALS or result[idx] in COAST_MATERIALS:
                            protected.add(idx)

        def apply_feature(mask: set[int], material: str, blocked: set[int]) -> tuple[set[int], list[int]]:
            if not mask:
                return set(), [999] * len(raw)
            core = {idx for idx in mask if idx not in blocked}
            if not core:
                return set(), [999] * len(raw)
            distances = self._distance_to_mask(core)
            path = material_path(material, base) or (material, base)
            changed: set[int] = set()
            for idx, distance in enumerate(distances):
                if distance >= max(1, len(path) - 1) or idx in blocked:
                    continue
                result[idx] = path[distance]
                if result[idx] != base:
                    changed.add(idx)
            return changed, distances

        # Keep enough room between independent terrain families for every required
        # intermediate material. This prevents three-way/unsupported edge tiles.
        if mountain_mask:
            minimum = spaced_material_distance("mountains", "light_water")
            mountain_mask = {idx for idx in mountain_mask if water_cost[idx] >= minimum * 14}
        mountain_changed, mountain_distance = apply_feature(mountain_mask, "mountains", protected)
        protected |= mountain_changed

        if forest_mask:
            forest_mask = {
                idx for idx in forest_mask
                if water_cost[idx] >= spaced_material_distance("forest", "light_water") * 14
                and mountain_distance[idx] >= material_distance("forest", "mountains")
            }
        forest_changed, forest_distance = apply_feature(forest_mask, "forest", protected)
        protected |= forest_changed

        # Dark ground is a decorative ground family and is placed last. It receives
        # a light-ground separator wherever it approaches forest, rock, or coast.
        if base != "dark_ground" and dark_mask:
            dark_mask = {
                idx for idx in dark_mask
                if water_cost[idx] >= spaced_material_distance("dark_ground", "light_water") * 14
                and mountain_distance[idx] >= material_distance("dark_ground", "mountains")
                and forest_distance[idx] >= material_distance("dark_ground", "forest")
            }
            dark_changed, _ = apply_feature(dark_mask, "dark_ground", protected)
            protected |= dark_changed

        self.grid = result

    def _fallback_tile_for_corners(self, corners: tuple[str, str, str, str]) -> int:
        unique = set(corners)
        if len(unique) == 1:
            return self.FALLBACK_TILES.get("light_coast" if corners[0] == "dark_coast" else corners[0], 0x50)
        if len(unique) == 2:
            group = PAIR_TO_TRANSITION.get(frozenset(unique))
            if group is not None:
                first, second = TRANSITION_PAIRS[group]
                mask = 0
                for value, bit in zip(corners, (8, 4, 2, 1)):
                    if value == first:
                        mask |= bit
                shape = MASK_TO_SHAPE.get(mask)
                if shape is not None:
                    return (group << 8) | (shape << 4)
        dominant = max(sorted(unique), key=corners.count)
        return self.FALLBACK_TILES.get("light_coast" if dominant == "dark_coast" else dominant, 0x50)

    @staticmethod
    def _repair_generated_water_corners(lattice: list[list[str]]) -> None:
        # Forest/Winter HD 0x0160 and 0x0161 share artwork whose
        # dark/light corners do not match the three-dark-corner mask.
        # Avoid this shape in generated PUDs by adjusting the actual
        # shared corner lattice, not by substituting a mismatched tile.
        # Each edit only changes dark water into light water; both
        # have identical movement flags. No shoreline cells are changed.
        from collections import deque
        h, w = len(lattice), len(lattice[0])
        bad = ("dark_water", "dark_water", "dark_water", "light_water")
        pending = deque((x,y) for y in range(h-1) for x in range(w-1))
        while pending:
            x,y = pending.popleft()
            corners = (lattice[y][x],lattice[y][x+1],lattice[y+1][x],lattice[y+1][x+1])
            if corners != bad:
                continue
            # Remove either the upper-right or lower-left protrusion,
            # preferring the less-connected dark-water node.
            def support(p):
                cx,cy = p
                return sum(lattice[ny][nx]=="dark_water"
                           for ny in range(max(0,cy-1),min(h,cy+2))
                           for nx in range(max(0,cx-1),min(w,cx+2)))
            cx,cy = min(((x+1,y),(x,y+1)),key=support)
            lattice[cy][cx] = "light_water"
            for ny in range(max(0,cy-1),min(h-1,cy+1)):
                for nx in range(max(0,cx-1),min(w-1,cx+1)):
                    pending.append((nx,ny))

    def _remove_tiny_water_fragments(self) -> int:
        removed=0
        for component in self._water_components():
            if len(component)>=9 or any(i in self.protected_terrain or self.occupancy[i] for i in component):
                continue
            for i in component:
                self.grid[i]=self.options.base_material
            removed+=len(component)
        return removed

    def _classic_regional_layout(self, starts):
        cx,cy=(self.width-1)/2,(self.height-1)/2
        order=sorted(starts,key=lambda p:math.atan2(p[1]-cy,p[0]-cx))
        rng=random.Random(int(self.options.seed)^0x51A3E7)
        hubs=[]
        for x,y in order:
            scale=rng.uniform(.38,.56)
            hubs.append((round(cx+(x-cx)*scale),round(cy+(y-cy)*scale)))
        self._classic_links=[]
        radius=max(3,self.options.path_width)
        # An inner belt, a radial route from each base, and outer neighbor
        # routes make eight regions instead of a duel stretched to 8 players.
        for i,(start,hub) in enumerate(zip(order,hubs)):
            other=order[(i+1)%len(order)]
            next_hub=hubs[(i+1)%len(order)]
            self._classic_links.extend(((start,hub),(hub,next_hub),(start,other)))
            if self.options.connect_paths or self.options.guarantee_connected_starts:
                self._draw_winding_line(start,hub,radius,self.options.base_material)
                self._draw_winding_line(hub,next_hub,radius,self.options.base_material)
                self._draw_winding_line(start,other,radius,self.options.base_material)
        # Irregular rock islands between spokes rather than a single giant wall.
        for i,(x,y) in enumerate(hubs):
            nx,ny=hubs[(i+1)%len(hubs)]
            px=round(cx+((x+nx)/2-cx)*.58)
            py=round(cy+((y+ny)/2-cy)*.58)
            if i%2==0 and not self._near_any_start(px,py,starts,4):
                self._draw_disk(px,py,3+self.rng.randrange(3),"mountains")
        self._classic_flanks=[]
        # Lumber belongs just beyond the base clearing, not behind an
        # opponent's forest. Prefer outward/tangential groves.
        if self.options.minimum_forest_tiles_per_player:
            for sx,sy in starts:
                angle=math.atan2(sy-cy,sx-cx)
                distance=self._effective_clear_radius()+4
                for turn in (-.65,.65):
                    x=round(sx+math.cos(angle+turn)*distance)
                    y=round(sy+math.sin(angle+turn)*distance)
                    if not self._inside(x,y):continue
                    for yy in range(max(0,y-5),min(self.height,y+6)):
                        for xx in range(max(0,x-5),min(self.width,x+6)):
                            if (xx-x)**2+(yy-y)**2>25 or self._near_any_start(xx,yy,starts):continue
                            i=self._index(xx,yy)
                            if self.grid[i] in LAND_MATERIALS:self.grid[i]="forest"

    def _classic_battlefield_layout(self, starts):
        """Shape a central contested feature and side passages, not random blobs."""
        if len(starts)<2 or min(self.width,self.height)<48:
            return
        if len(starts)>=5:
            self._classic_regional_layout(starts)
            return
        cx,cy=self.width//2,self.height//2
        span=max(5,min(self.width,self.height)//9)
        # For a duel the feature lies across the axis between the bases.
        a,b=starts[0],starts[1]
        dx,dy=b[0]-a[0],b[1]-a[1]
        length=max(1,math.hypot(dx,dy))
        nx,ny=-dy/length,dx/length
        phase=self.rng.uniform(0,math.tau)
        for step in range(-span,span+1):
            u=step/max(1,span)
            bend=math.sin(u*2.8+phase)*span*.18
            x=round(cx+nx*step+dx/length*bend)
            y=round(cy+ny*step+dy/length*bend)
            if self._near_any_start(x,y,starts,extra=4):continue
            radius=max(2,round(span*.38*(1-.60*abs(u))*(1+.22*math.sin(step*.7+phase))))
            self._draw_disk(x,y,radius,"mountains")
        self._classic_flanks=[]
        if self.options.connect_paths or self.options.guarantee_connected_starts:
            for sign in (-1,1):
                flank=(max(2,min(self.width-3,round(cx+nx*sign*(span+7)))),
                       max(2,min(self.height-3,round(cy+ny*sign*(span+7)))))
                self._classic_flanks.append(flank)
                for start in starts:
                    self._draw_line(start,flank,max(4,self.options.path_width+1),self.options.base_material)

    def _classic_route_paths(self, ground, starts):
        """Route through opposite flanks and penalize reuse of the first corridor."""
        from heapq import heappush, heappop
        if not ground or len(starts)<2:return []
        def nearest(p):return p if p in ground else min(ground,key=lambda q:(self._distance_sq(p,q),q))
        used=set()
        def route(a,b):
            a,b=nearest(a),nearest(b)
            cost={a:0};parent={a:None};q=[(0,a)]
            while q:
                d,p=heappop(q)
                if d!=cost[p]:continue
                if p==b:
                    path=[]
                    while p is not None:path.append(p);p=parent[p]
                    return path[::-1]
                x,y=p
                for dx,dy in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(1,-1),(-1,1),(1,1)):
                    n=x+dx,y+dy
                    if n not in ground or (dx and dy and ((x+dx,y) not in ground or (x,y+dy) not in ground)):continue
                    extra=45 if n in used and min(self._distance_sq(n,a),self._distance_sq(n,b))>36 else 0
                    nd=d+(14 if dx and dy else 10)+extra
                    if nd<cost.get(n,10**12):
                        cost[n]=nd;parent[n]=p;heappush(q,(nd,n))
            return []
        paths=[]
        if getattr(self,'_classic_links',None):
            return [p for a,b in self._classic_links if (p:=route(a,b))]
        for flank in getattr(self,"_classic_flanks",[]):
            if len(starts)==2:
                left=route(starts[0],flank);right=route(flank,starts[1])
                branch=left+right[1:] if left and right else []
                if branch:
                    paths.append(branch)
                    used.update((x+dx,y+dy) for x,y in branch for dx in range(-2,3) for dy in range(-2,3))
            else:
                for start in starts:
                    branch=route(start,flank)
                    if branch:paths.append(branch)
        if not paths:
            paths=[route(starts[0],p) for p in starts[1:]]
        return [p for p in paths if p]

    def _classic_dirt_routes(self, lattice, starts):
        """Add deliberate mud clearings and branching tracks on safe ground only."""
        if not starts:return
        h,w=len(lattice),len(lattice[0])
        # Keep a light-ground buffer next to forest/dark ground and preserve
        # the audited water and rock transitions. Mud is walkable in MTXM.
        old=[r[:] for r in lattice]
        def safe(x,y):
            return all(old[yy][xx]=="light_ground"
                       for yy in range(max(0,y-1),min(h,y+2))
                       for xx in range(max(0,x-1),min(w,x+2)))
        paint=set()
        def disk(cx,cy,r):
            for y in range(max(0,cy-r),min(h,cy+r+1)):
                for x in range(max(0,cx-r),min(w,cx+r+1)):
                    if (x-cx)**2+(y-cy)**2<=r*r and safe(x,y):
                        paint.add((x,y))
        for sx,sy in starts:
            disk(sx,sy,5)
        # Follow actual walkable ground, routing around the central ridge.
        from collections import deque
        ground={(x,y) for y,row in enumerate(old) for x,v in enumerate(row) if v=="light_ground"}
        for path in self._classic_route_paths(ground,starts):
            for x,y in path:
                disk(x,y,3 if math.sin(x*.28+y*.31)>0.2 else 2)
        # Uneven grassy pockets make the dirt less like a solid motorway.
        for x,y in tuple(paint):
            if math.sin(x*.81+y*.33)+math.cos(y*.73-x*.19)>1.85 and all((x+dx,y+dy) in paint for dx,dy in ((1,0),(-1,0),(0,1),(0,-1))):
                paint.discard((x,y))
        protected=set()
        for i,used in enumerate(self.occupancy):
            if used:
                x,y=i%self.width,i//self.width
                protected.update((x+dx,y+dy) for dx in (0,1) for dy in (0,1))
        for _,_,px,py,pw,ph in getattr(self,"_expansion_pads",[]):
            protected.update((x,y) for y in range(py,py+ph+1) for x in range(px,px+pw+1))
        for x,y in paint-protected:lattice[y][x]="light_coast"

    def _terrain(self, starts=None, units=()) -> list[int]:
        lattice = lattice_from_material_grid(self.grid, self.width, self.height, self.options.base_material)
        legalize_lattice(lattice)
        # The center-cell normalization alone cannot see partial/half-water tile
        # artwork. Rebuild and lock the complete shoreline chain on the corner
        # lattice before choosing tile IDs so dark mud never touches half-water.
        # Remove stale coast nodes before rebuilding. The old raw mud ring
        # may survive after the water core shrinks and produce a second ring.
        from .terrain_autotile import _octile_distances
        h,w=len(lattice),len(lattice[0])
        water={(x,y) for y,row in enumerate(lattice) for x,v in enumerate(row) if v in WATER_MATERIALS}
        rock={(x,y) for y,row in enumerate(lattice) for x,v in enumerate(row) if v=="mountains"}
        if water:
            # Rebuild from the entire water footprint, not only the dark
            # cores, so small independent lakes have their own contour.
            outside=_octile_distances(water,w,h,max_cost=56)
            rock_near=_octile_distances(rock,w,h,max_cost=28)
            for y,row in enumerate(lattice):
                for x,v in enumerate(row):
                    if v in WATER_MATERIALS:
                        continue
                    d=outside.get((x,y),9999)
                    if d<=14:
                        row[x]="dark_coast"
                    elif d<=28 or (not self.options.compact_shores and d<=42):
                        row[x]="light_coast"
                    elif d<=42 or (not self.options.compact_shores and d<=56):
                        row[x]="light_ground"
                    elif v in COAST_MATERIALS and (x,y) not in rock_near:
                        row[x]="light_ground"
            lock=set(water)|{p for p,d in outside.items() if d<=14}
            legalize_lattice(lattice,locked=lock,passes=8)
        if self.options.classic_battlefield:
            self._classic_dirt_routes(lattice,starts or [])
        if self.atlas is None or getattr(self.atlas, 'era', 0) in (0, 1):
            self._repair_generated_water_corners(lattice)
        from .terrain_autotile import paint_lattice_with_bands
        fixed={}
        required={}
        for u in units:
            fw,fh=self.footprint_for(u.type_id)
            if self.movement_for(u.type_id)==1 and u.type_id not in (GOLD_MINE_TYPE,OIL_PATCH_TYPE):continue
            water=u.type_id==OIL_PATCH_TYPE or self.movement_for(u.type_id)==2
            allowed=WATER_MATERIALS if water else LAND_MATERIALS
            for y in range(max(0,u.y),min(self.height,u.y+max(1,fh))+1):
                for x in range(max(0,u.x),min(self.width,u.x+max(1,fw))+1):
                    value=lattice[y][x]
                    required[x,y]=value if value in allowed else ("light_water" if water else "light_ground")
                    if value not in allowed:fixed[x,y]=required[x,y]
        for material in ("light_water","light_ground"):
            group={p for p,v in fixed.items() if v==material}
            if group:paint_lattice_with_bands(lattice,group,material,repair_shores=False)
        for (x,y),material in required.items():lattice[y][x]=material
        if fixed:legalize_lattice(lattice,locked=set(required),passes=4)

        result: list[int] = []
        for y in range(self.height):
            for x in range(self.width):
                corners = (lattice[y][x], lattice[y][x + 1], lattice[y + 1][x], lattice[y + 1][x + 1])
                # Stock PUDs connect group 0x02 water edges directly to
                # light mud (0x0030) or group 0x05 grass edges. The dark
                # intermediate is needed for the water-edge mask, not as
                # a second visible mud band. Keep that mask intact.
                if set(corners) <= COAST_MATERIALS:
                    corners = ("light_coast",) * 4
                if self.atlas is None:
                    tile = self._fallback_tile_for_corners(corners)
                else:
                    tile = self.atlas.choose_tile_for_corners(
                        corners, x, y, randomize=self.options.natural_tile_variants
                    )
                # Stock maps use all four ordinary water variants. Repeating
                # only variant zero creates a conspicuous tiled texture.
                # Keep decorative ice/debris variants out of generated seas.
                if self.options.natural_tile_variants and (0x10 <= tile <= 0x13 or 0x20 <= tile <= 0x23):
                    base = tile & 0xF0
                    variants = [base + i for i in range(4)
                                if self.atlas is None or self.atlas.can_decode(base + i)]
                    if variants:
                        n = (x * 73856093 ^ y * 19349663 ^ self.options.seed * 83492791) & 0xffffffff
                        n ^= n >> 16
                        n = (n * 0x45d9f3b) & 0xffffffff
                        n ^= n >> 16
                        tile = variants[n % len(variants)]
                # The second 0x0130 variant has the correct single-dark
                # lower-left corner in both affected HD tilesets.
                if tile == 0x130 and (self.atlas is None or getattr(self.atlas,"era",0) in (0,1)):
                    if self.atlas is None or self.atlas.can_decode(0x131):
                        tile = 0x131
                if 0x40 <= tile <= 0x4F or tile >> 8 == 3:
                    tile = self.atlas.choose_solid("light_coast", x, y, False) if self.atlas else 0x30
                result.append(tile)
        return result

    def generate(self, progress: Optional[Callable[[int, int], None]] = None) -> MapGenerationResult:
        attempts = max(1, min(12, int(self.options.quality_attempts)))
        if attempts == 1:
            if progress:
                progress(1, 1)
            return self._generate_once()
        best: Optional[MapGenerationResult] = None
        best_attempt = 0
        source_seed = int(self.options.seed)
        for attempt in range(attempts):
            if progress:
                progress(attempt + 1, attempts)
            derived_seed = source_seed if attempt == 0 else (
                source_seed + 0x9E3779B1 * attempt + 0x85EBCA6B
            ) & 0x7FFFFFFF
            attempt_options = replace(self.options, seed=derived_seed, quality_attempts=1)
            candidate = ProceduralMapGenerator(
                self.width,
                self.height,
                attempt_options,
                atlas=self.atlas,
                footprint_for=self.footprint_for,
                existing_units=self.existing_units,
                movement_for=self.movement_for,
            )._generate_once()
            if best is None or (-candidate.critical_issues, candidate.quality_score) > (-best.critical_issues, best.quality_score):
                best = candidate
                best_attempt = attempt
        assert best is not None
        note = f"Quality pass {best_attempt + 1} of {attempts} selected."
        return replace(
            best,
            seed=source_seed,
            selected_attempt=best_attempt,
            warnings=best.warnings + ((note,) if attempts > 1 else ()),
        )

    def _generate_once(self) -> MapGenerationResult:
        starts = self._start_positions()
        base = self.options.base_material

        self._paint_blobs("dark_water", self.options.water_percent, self.options.water_blob_size, starts, LAND_MATERIALS)
        river_tiles = self._paint_rivers(starts)
        self._build_water_bands()
        self._paint_blobs("forest", self.options.forest_percent, self.options.forest_blob_size, starts, LAND_MATERIALS)
        self._paint_blobs("mountains", self.options.mountain_percent, self.options.mountain_blob_size, starts, LAND_MATERIALS)
        self._paint_blobs("dark_ground", self.options.dark_ground_percent, self.options.dark_ground_blob_size, starts, {base, "light_ground"})
        realism_stats = self._world_realism_pass(starts)
        if self.options.classic_battlefield:
            self._classic_battlefield_layout(starts)
        self._protect_existing_objects()

        self._connect_starts(starts)
        for start in starts:
            self._draw_disk(start[0], start[1], self._effective_clear_radius(), base)

        # Paths and start clearings are applied before this pass so shorelines,
        # forest cuts, and rock cuts are rebuilt instead of leaving raw square edges.
        self._normalize_feature_edges()
        self._repair_connectivity(starts)

        races = self._races()
        units: list[UnitRecord] = []
        player_mines: list[list[UnitRecord]] = [[] for _ in starts]
        player_contexts: list[tuple[tuple[int, int], int, int, Optional[UnitRecord], list[int]]] = []

        # Phase 1: place start markers and halls only.
        for player, (start, race) in enumerate(zip(starts, races)):
            if self.options.add_start_locations:
                units.append(UnitRecord(start[0], start[1], 0x5E if race == 0 else 0x5F, player, 0))
            hall, remaining_plan = self._place_starting_hall(start, race, player, units)
            player_contexts.append((start, race, player, hall, remaining_plan))

        # Phase 2: deliver the fair starting mines before any support building or
        # unit can consume the intended ring slot.
        for start, _race, player, _hall, _plan in player_contexts:
            self._place_player_mines(start, player, units, player_mines)

        # Phase 3: carve and reserve walkable space around each hall and from the
        # hall to every assigned mine. Rebuild feature edges once after all lanes
        # are cut so water/forest/rock boundaries remain valid.
        for start, _race, player, hall, _plan in player_contexts:
            self._reserve_player_access(start, hall, player_mines[player])
        self._normalize_feature_edges()
        self._repair_connectivity(starts)
        self._reserve_land_route_network(starts)

        # Phase 3b: guarantee a comparable lumber source near each start. The
        # patches are placed after hall/mine lanes exist, so they cannot block
        # the Town Hall or the route to gold.
        self._ensure_starting_forests(starts)
        # _ensure_starting_forests performs its own normalize/verify passes. A
        # second unconditional normalization here used to consume the guaranteed
        # forest core on narrow islands after it had already passed validation.
        self._starting_forest_counts = [self._nearby_forest_count(start) for start in starts]

        # Phase 4: support buildings and units must honor the protected lanes.
        for start, race, player, hall, remaining_plan in player_contexts:
            self._place_starting_support_buildings(start, remaining_plan, player, units)
            worker_type = 0x02 if race == 0 else 0x03
            worker_center = start if hall is None else (
                hall.x + max(1, self.footprint_for(hall.type_id)[0]) // 2,
                hall.y + max(1, self.footprint_for(hall.type_id)[1]) // 2,
            )
            for _ in range(max(0, self.options.workers_per_player)):
                worker = self._place_near(worker_center, worker_type, player, 0, 3, 8)
                if worker is None:
                    # Mobile workers may start on a reserved lane as a last
                    # resort; unlike buildings or forests they can immediately
                    # move and do not permanently seal the route.
                    worker = self._place_near(
                        worker_center, worker_type, player, 0, 2, 10,
                        allow_protected_access=True,
                    )
                if worker:
                    units.append(worker)
            self._place_starting_combat_units(worker_center, race, player, units)

        expansions = []
        expansion_land = set().union(*(self._reachable_land(p) for p in starts)) if self.options.playable_bases and self.options.neutral_mines else set()
        for index in range(max(0, self.options.neutral_mines)):
            region=index if self.options.classic_battlefield and len(starts)>=5 and index<len(starts) else None
            mine = self._place_expansion_mine(starts,units,expansion_land,region) if self.options.playable_bases else None
            if mine is None and region is not None:
                mine=self._place_expansion_mine(starts,units,expansion_land)
            if mine is None:
                mine = self._place_random(GOLD_MINE_TYPE, 15, self._varied_resource_data(self.options.gold_per_mine))
            if mine:
                units.append(mine)
                expansions.append(mine)
        if self._remove_tiny_water_fragments() or (self.options.classic_battlefield and len(starts)>=5 and expansions):
            self._normalize_feature_edges()
        water_body_count, water_bodies_with_oil = self._place_oil_patches(units)
        for _ in range(max(0, self.options.critters)):
            critter = self._place_random(0x39, 15, 0)
            if critter:
                units.append(critter)
        self._place_landmarks_and_ruins(units)

        self._repair_connectivity(starts)
        self._reserve_land_route_network(starts)
        self._ensure_starting_forests(starts)
        terrain = self._terrain(starts,tuple(self.existing_units)+tuple(units))
        from .map_tools import generated_terrain_issue
        illegal=[issue for u in units if (issue:=generated_terrain_issue(u,self.width,self.height,terrain,self.footprint_for,self.movement_for))]
        if illegal:
            raise ValueError("Generated object on illegal terrain: "+illegal[0])
        connected = self._final_tile_connectivity(terrain, starts)
        score, player_metrics, warnings = self._evaluate_quality(starts, player_mines, connected)
        playability = audit_playability(self.width,self.height,terrain,starts,
                                        list(self.existing_units)+units,player_mines,self.footprint_for,
                                        radius=max(12,self.options.clear_radius+7))
        critical = 0
        pads=getattr(self,"_expansion_pads",[])
        usable_pads=sum(all(GameTileset.movement_values_for_tile(terrain[self._index(xx,yy)])[0]==1
                            and not self.occupancy[self._index(xx,yy)]
                            for yy in range(py,py+hh) for xx in range(px,px+hw))
                        and not any(hall_mine_clearance_issue(0x4A,px,py,u.type_id,u.x,u.y)
                                    for u in units if u.type_id==GOLD_MINE_TYPE)
                        for _,_,px,py,hw,hh in pads)
        regions=set()
        for mx,my,px,py,hw,hh in pads:
            if starts and all(GameTileset.movement_values_for_tile(terrain[self._index(xx,yy)])[0]==1 and not self.occupancy[self._index(xx,yy)] for yy in range(py,py+hh) for xx in range(px,px+hw)):
                regions.add(min(range(len(starts)),key=lambda i:self._distance_sq(starts[i],(mx+max(1,self.footprint_for(GOLD_MINE_TYPE)[0])//2,my+max(1,self.footprint_for(GOLD_MINE_TYPE)[1])//2))))
        if self.options.classic_battlefield and len(starts)>=5 and self.options.neutral_mines>=len(starts) and len(regions)<len(starts):
            critical += len(starts)-len(regions)
            warnings += (f"Only {len(regions)}/{len(starts)} start regions have a local expansion clearing.",)
        if self.options.playable_bases and usable_pads<len(expansions):
            critical += len(expansions)-usable_pads
            warnings += (f"Only {usable_pads}/{len(expansions)} expansion mines have a verified Town Hall-sized clearing.",)
        base_hall_sites=0
        hall_w,hall_h=self.footprint_for(0x4A)
        hall_w,hall_h=max(4,hall_w),max(4,hall_h)
        for player,(sx,sy) in enumerate(starts):
            if any(u.type_id in TOWN_HALL_TYPES and u.owner==player for u in units):
                base_hall_sites+=1
                continue
            possible=False
            for y in range(max(0,sy-5),min(self.height-hall_h+1,sy+3)):
                for x in range(max(0,sx-5),min(self.width-hall_w+1,sx+3)):
                    if any(hall_mine_clearance_issue(0x4A,x,y,m.type_id,m.x,m.y) for m in units if m.type_id==GOLD_MINE_TYPE):continue
                    if all(GameTileset.movement_values_for_tile(terrain[self._index(xx,yy)])[0]==1 and not self.occupancy[self._index(xx,yy)] for yy in range(y,y+hall_h) for xx in range(x,x+hall_w)):
                        possible=True;break
                if possible:break
            if possible:base_hall_sites+=1
            elif self.options.classic_battlefield:
                critical+=1;warnings+=(f"P{player+1}: no legal Town Hall-sized starting site.",)
        for player, row in enumerate(playability,1):
            if not row.exit_tiles:
                critical += 1; warnings += (f"P{player}: no usable base exit.",)
            if row.reachable_mines < self.options.mines_per_player:
                critical += 1; warnings += (f"P{player}: only {row.reachable_mines}/{self.options.mines_per_player} assigned mines reachable on foot.",)
            if self.options.guarantee_connected_starts and row.connected_players < len(starts):
                critical += 1; warnings += (f"P{player}: blocked land route to another base.",)
            if row.reachable_trees < self.options.minimum_forest_tiles_per_player:
                critical += 1; warnings += (f"P{player}: insufficient reachable lumber ({row.reachable_trees} tiles).",)
            if row.building_sites < 6:
                critical += 1; warnings += (f"P{player}: only {row.building_sites} free 3x3 construction sites.",)
        if self.options.playable_bases and expansions and any(r.reachable_expansions==0 for r in playability):
            warnings += ("At least one base has no reachable neutral expansion mine.",)
            if self.options.guarantee_connected_starts:
                critical += 1
        if self.options.playable_bases:
            connected = bool(playability) and all(r.connected_players == len(starts) for r in playability)
            player_metrics = tuple((r.free_tiles,r.reachable_mines,r.mine_walk) for r in playability)
            score = round(max(0,score-min(60,critical*9)),1)
            if playability:
                areas=[r.building_sites for r in playability]
                trees=[r.reachable_trees for r in playability]
                ratio=min(trees)/max(1,max(trees))
                score=round(max(0,score-10*(1-min(areas)/max(1,max(areas)))-12*(1-ratio)),1)
                if self.options.minimum_forest_tiles_per_player and ratio<.65:
                    warnings += ("Reachable lumber is uneven between starts.",)
        requested_oil = max(
            int(self.options.oil_patches),
            int(self.options.oil_per_water_body) * water_body_count,
        )
        if requested_oil and sum(unit.type_id == 0x5D for unit in units) < requested_oil:
            warnings = warnings + ("Some requested oil patches could not be placed in valid water.",)
        if self.options.oil_per_water_body and water_bodies_with_oil < water_body_count:
            warnings = warnings + ("At least one significant water body could not receive its minimum oil patches.",)
        requested_oil_depth = max(0, int(self.options.oil_min_shore_distance))
        shallow_oil = sum(1 for depth in self._oil_depths if depth < requested_oil_depth)
        if (
            requested_oil_depth
            and shallow_oil
            and (self.options.oil_placement_mode or "").strip().lower() != "anywhere"
        ):
            warnings = warnings + (
                f"{shallow_oil} oil patch(es) used shallower fallback positions because their water bodies were too narrow or crowded.",
            )
        asymmetry = self._asymmetry_percent()
        counts: dict[str, int] = {}
        for material in self.grid:
            counts[material] = counts.get(material, 0) + 1
        counts.update({
            "units": len(units),
            "gold_mines": sum(1 for unit in units if unit.type_id == 0x5C),
            "oil_patches": sum(1 for unit in units if unit.type_id == 0x5D),
            "water_bodies": water_body_count,
            "water_bodies_with_oil": water_bodies_with_oil,
            "deep_water_oil_patches": sum(
                1 for depth in self._oil_depths
                if depth >= max(0, int(self.options.oil_min_shore_distance))
            ),
            "minimum_oil_shore_distance": min(self._oil_depths, default=0),
            "average_oil_shore_distance": (
                round(sum(self._oil_depths) / len(self._oil_depths)) if self._oil_depths else 0
            ),
            "start_locations": sum(1 for unit in units if unit.type_id in (0x5E, 0x5F)),
            "landmarks": sum(1 for unit in units if unit.type_id in (0x64, 0x65, 0x66)),
            "ruins": sum(1 for unit in units if unit.type_id in (0x6A, 0x6B, 0x6C, 0x6D)),
            "connected_starts": int(connected),
            "critical_playability_issues": critical,
            "expansion_mines": len(expansions),
            "reserved_expansion_pads": usable_pads,
            "regional_expansion_coverage": len(regions),
            "verified_starting_hall_sites": base_hall_sites,
            "minimum_reachable_expansions": min((r.reachable_expansions for r in playability),default=0),
            "minimum_building_sites": min((r.building_sites for r in playability),default=0),
            "protected_access_tiles": len(self.protected_access),
            "minimum_starting_forest_tiles": min(self._starting_forest_counts, default=0),
            "river_tiles": river_tiles,
            "rivers_requested": max(0, int(self.options.river_count)),
            "realism_edits": realism_stats.get("realism_edits", 0),
            "natural_clearings": realism_stats.get("natural_clearings", 0),
            "world_realism": max(0, min(100, int(self.options.world_realism))),
            "biome_cohesion": max(0, min(100, int(self.options.biome_cohesion))),
            "average_starting_forest_tiles": (
                round(sum(self._starting_forest_counts) / len(self._starting_forest_counts))
                if self._starting_forest_counts else 0
            ),
        })
        return MapGenerationResult(
            terrain=tuple(terrain),
            materials=tuple(self.grid),
            units=tuple(units),
            starts=tuple(starts),
            races=tuple(races),
            seed=int(self.options.seed),
            counts=counts,
            quality_score=score,
            asymmetry_percent=asymmetry,
            player_metrics=player_metrics,
            warnings=warnings,
            playability=playability,
            critical_issues=critical,
        )

