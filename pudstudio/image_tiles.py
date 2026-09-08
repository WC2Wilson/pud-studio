from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
import math
from typing import Callable, Iterable, Optional

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

from .game_assets import GameTileset
from .terrain_autotile import lattice_from_material_grid, legalize_lattice, repair_water_ground_bands


SEMANTIC_MATERIALS = (
    "light_ground",
    "dark_ground",
    "forest",
    "mountains",
    "light_water",
    "dark_water",
)
COLOR_GUIDE_MATERIALS = SEMANTIC_MATERIALS + ("light_coast", "dark_coast")
GROUND_MATERIALS = {"light_ground", "dark_ground"}
WATER_MATERIALS = {"light_water", "dark_water", "light_coast", "dark_coast"}
BLOCKED_MATERIALS = {"forest", "mountains", "human_wall", "orc_wall"}

PLAYABILITY_PROFILES = {
    "Balanced playable": {
        "minimum_ground": 0.72,
        "minimum_buildable": 0.55,
        "maximum_water": 0.12,
        "shoreline_water_reserve": 0.01,
        "maximum_blocked": 0.18,
        "minimum_water_blob": 12,
        "minimum_blocked_blob": 6,
        "corridor_radius": 0,
    },
    "Very playable": {
        "minimum_ground": 0.84,
        "minimum_buildable": 0.70,
        "maximum_water": 0.07,
        "shoreline_water_reserve": 0.01,
        "maximum_blocked": 0.10,
        "minimum_water_blob": 20,
        "minimum_blocked_blob": 10,
        "corridor_radius": 1,
    },
    "Preserve picture": None,
}


@dataclass(frozen=True)
class TileVisualFeature:
    tile_id: int
    average: tuple[int, int, int]
    quadrants: tuple[int, ...]


@dataclass(frozen=True)
class GraphicTileResult:
    terrain: tuple[int, ...]
    changed_cells: tuple[tuple[int, int], ...]
    source_size: tuple[int, int]
    target_size: tuple[int, int]
    candidate_count: int
    gameplay_repairs: int = 0
    material_counts: tuple[tuple[str, int], ...] = ()
    gameplay_metrics: tuple[tuple[str, int], ...] = ()
    safety_profile: str = ""


class GraphicTileMatcher:
    """Approximate a raster graphic with decoded Warcraft II terrain tiles.

    The legacy path directly matches each source cell to an exact MTXM tile.
    The semantic path first learns the decoded color ranges of the current
    tileset, classifies source cells as ground/mud/forest/rock/water, repairs
    gameplay topology, and only then emits legal Warcraft II solid/transition
    tiles. This prevents isolated coast and transition records from being used
    as ordinary picture pixels.
    """

    FEATURE_PIXELS = 4
    SHORTLIST_SIZE = 28

    def __init__(self, atlas: GameTileset, candidate_ids: Iterable[int]):
        if Image is None:
            raise RuntimeError("Pillow is required for graphic-to-tile conversion.")
        self.atlas = atlas
        ids = tuple(dict.fromkeys(int(value) for value in candidate_ids if atlas.can_decode(int(value))))
        if not ids:
            raise ValueError("No decodable game tiles were selected for matching.")
        self.features = tuple(self._feature_for_tile(tile_id) for tile_id in ids)
        self._features_by_id = {feature.tile_id: feature for feature in self.features}
        self._shortlist_cache: dict[tuple[int, int, int], tuple[TileVisualFeature, ...]] = {}
        grouped: dict[str, list[TileVisualFeature]] = {}
        for feature in self.features:
            material = self._uniform_material(feature.tile_id)
            if material:
                grouped.setdefault(material, []).append(feature)
        self._features_by_material = {key: tuple(value) for key, value in grouped.items()}

    @staticmethod
    def candidates_for_mode(atlas: GameTileset, mode: str) -> list[int]:
        """Return the exact candidate pool for an image-to-PUD mode."""
        available = set(atlas.available_tile_ids())
        if mode in {
            "Playable terrain",
            "Buildable grass only",
            "Buildable grass only (recommended)",
        }:
            return [tile_id for tile_id in atlas.solid_variants("light_ground") if tile_id in available]
        if mode in {"Walkable ground", "Walkable ground (grass + mud)"}:
            wanted = atlas.solid_variants("light_ground") + atlas.solid_variants("dark_ground")
            return [tile_id for tile_id in wanted if tile_id in available]
        if mode in {
            "Playable color map (recommended)",
            "Color terrain (raw picture match)",
            "Color-aware terrain",
        }:
            wanted: list[int] = []
            for material in SEMANTIC_MATERIALS:
                wanted.extend(atlas.solid_variants(material))
            return [tile_id for tile_id in dict.fromkeys(wanted) if tile_id in available]
        if mode == "Solid terrain only":
            return [tile_id for tile_id in available if 0x10 <= tile_id <= 0x8F]
        if mode in {"Land terrain only", "All land terrain"}:
            wanted = []
            for material in ("light_ground", "dark_ground", "forest", "mountains"):
                wanted.extend(atlas.solid_variants(material))
            return [tile_id for tile_id in dict.fromkeys(wanted) if tile_id in available]
        return sorted(available)

    @classmethod
    def material_color_guide(cls, atlas: GameTileset) -> dict[str, tuple[int, int, int]]:
        """Learn a representative RGB swatch from decoded solid tile art."""
        result: dict[str, tuple[int, int, int]] = {}
        for material in COLOR_GUIDE_MATERIALS:
            colors: list[tuple[int, int, int]] = []
            for tile_id in atlas.solid_variants(material):
                if not atlas.can_decode(tile_id):
                    continue
                average, _quadrants, _alpha = cls._feature_from_rgba(atlas.tile(tile_id, 32).convert("RGBA"))
                colors.append(average)
            if colors:
                count = len(colors)
                result[material] = tuple(sum(color[channel] for color in colors) // count for channel in range(3))  # type: ignore[assignment]
        return result

    @staticmethod
    def gameplay_class(atlas: GameTileset, tile_id: int) -> str:
        """Classify a terrain tile for editor overlays and conversion reports."""
        corners = atlas.tile_corner_materials(int(tile_id))
        materials = set(corners)
        if materials == {"light_ground"}:
            return "buildable"
        if materials <= GROUND_MATERIALS:
            return "walkable"
        if materials <= {"light_water", "dark_water"}:
            return "water"
        if materials & WATER_MATERIALS:
            return "shore"
        if materials & BLOCKED_MATERIALS:
            return "blocked"
        return "other"

    def _uniform_material(self, tile_id: int) -> Optional[str]:
        try:
            corners = tuple(self.atlas.tile_corner_materials(int(tile_id)))
        except Exception:
            return None
        return corners[0] if corners and len(set(corners)) == 1 else None

    @staticmethod
    def _pixel_average(pixels: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int]:
        if not pixels:
            return (0, 0, 0, 0)
        count = len(pixels)
        return tuple(sum(pixel[channel] for pixel in pixels) // count for channel in range(4))  # type: ignore[return-value]

    @classmethod
    def _feature_from_pixels(cls, pixels: list[tuple[int, int, int, int]]) -> tuple[tuple[int, int, int], tuple[int, ...], int]:
        avg = cls._pixel_average(pixels)
        half = cls.FEATURE_PIXELS // 2
        quadrants: list[int] = []
        for qy in (0, half):
            for qx in (0, half):
                qp = [
                    pixels[y * cls.FEATURE_PIXELS + x]
                    for y in range(qy, qy + half)
                    for x in range(qx, qx + half)
                ]
                qavg = cls._pixel_average(qp)
                quadrants.extend(qavg[:3])
        return avg[:3], tuple(quadrants), avg[3]

    @classmethod
    def _feature_from_rgba(cls, image: Image.Image) -> tuple[tuple[int, int, int], tuple[int, ...], int]:
        sample = image.convert("RGBA").resize(
            (cls.FEATURE_PIXELS, cls.FEATURE_PIXELS),
            Image.Resampling.LANCZOS,
        )
        data = sample.get_flattened_data() if hasattr(sample, "get_flattened_data") else sample.getdata()
        return cls._feature_from_pixels(list(data))

    def _feature_for_tile(self, tile_id: int) -> TileVisualFeature:
        average, quadrants, _alpha = self._feature_from_rgba(self.atlas.tile(tile_id, 32).convert("RGBA"))
        return TileVisualFeature(tile_id, average, quadrants)

    @staticmethod
    def _color_distance(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
        dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
        return 3 * dr * dr + 5 * dg * dg + 2 * db * db

    def _shortlist(self, average: tuple[int, int, int]) -> tuple[TileVisualFeature, ...]:
        key = (average[0] >> 4, average[1] >> 4, average[2] >> 4)
        cached = self._shortlist_cache.get(key)
        if cached is not None:
            return cached
        center = tuple((component << 4) + 8 for component in key)
        ranked = sorted(self.features, key=lambda feature: self._color_distance(center, feature.average))
        shortlist = tuple(ranked[: min(self.SHORTLIST_SIZE, len(ranked))])
        self._shortlist_cache[key] = shortlist
        return shortlist

    @staticmethod
    def _full_distance(
        average: tuple[int, int, int],
        quadrants: tuple[int, ...],
        feature: TileVisualFeature,
    ) -> int:
        dr = average[0] - feature.average[0]
        dg = average[1] - feature.average[1]
        db = average[2] - feature.average[2]
        score = 12 * (3 * dr * dr + 5 * dg * dg + 2 * db * db)
        for index, (source, target) in enumerate(zip(quadrants, feature.quadrants)):
            channel_weight = (3, 5, 2)[index % 3]
            delta = source - target
            score += channel_weight * delta * delta
        return score

    @staticmethod
    def _fit_source(image: Image.Image, target_size: tuple[int, int], fit_mode: str) -> Image.Image:
        source = image.convert("RGBA")
        target_w, target_h = target_size
        if fit_mode == "Stretch to map":
            return source.resize(target_size, Image.Resampling.LANCZOS)

        source_w, source_h = source.size
        if source_w <= 0 or source_h <= 0:
            raise ValueError("The graphic has invalid dimensions.")
        scale = min(target_w / source_w, target_h / source_h)
        if fit_mode == "Fill and crop":
            scale = max(target_w / source_w, target_h / source_h)
        resized = source.resize(
            (max(1, round(source_w * scale)), max(1, round(source_h * scale))),
            Image.Resampling.LANCZOS,
        )
        if fit_mode == "Fill and crop":
            left = max(0, (resized.width - target_w) // 2)
            top = max(0, (resized.height - target_h) // 2)
            return resized.crop((left, top, left + target_w, top + target_h))

        canvas = Image.new("RGBA", target_size, (0, 0, 0, 0))
        canvas.alpha_composite(resized, ((target_w - resized.width) // 2, (target_h - resized.height) // 2))
        return canvas

    def _rank_features(
        self,
        average: tuple[int, int, int],
        quadrants: tuple[int, ...],
        features: Iterable[TileVisualFeature],
    ) -> list[tuple[int, TileVisualFeature]]:
        return sorted(
            ((self._full_distance(average, quadrants, feature), feature) for feature in features),
            key=lambda item: item[0],
        )

    def _select_ranked(
        self,
        ranked: list[tuple[int, TileVisualFeature]],
        x: int,
        y: int,
        natural_variants: bool,
    ) -> int:
        if not ranked:
            raise ValueError("No matching tile features are available.")
        best_score = ranked[0][0]
        close = [item for item in ranked[:6] if item[0] <= best_score * 1.08 + 64]
        if natural_variants and len(close) > 1:
            pick = ((x * 73856093) ^ (y * 19349663) ^ int(getattr(self.atlas, "era", 0))) % len(close)
            return close[pick][1].tile_id
        return ranked[0][1].tile_id

    def _source_samples(
        self,
        image: Image.Image,
        map_size: tuple[int, int],
        existing: list[int],
        fit_mode: str,
        preserve_transparency: bool,
        progress: Optional[Callable[[int, int], None]],
    ) -> tuple[list[tuple[tuple[int, int, int], tuple[int, ...], int]], set[int]]:
        map_w, map_h = map_size
        feature_size = (map_w * self.FEATURE_PIXELS, map_h * self.FEATURE_PIXELS)
        source = self._fit_source(image, feature_size, fit_mode)
        source_pixels = source.load()
        samples: list[tuple[tuple[int, int, int], tuple[int, ...], int]] = []
        fixed: set[int] = set()
        for y in range(map_h):
            for x in range(map_w):
                pixels = [
                    source_pixels[x * self.FEATURE_PIXELS + px, y * self.FEATURE_PIXELS + py]
                    for py in range(self.FEATURE_PIXELS)
                    for px in range(self.FEATURE_PIXELS)
                ]
                average, quadrants, alpha = self._feature_from_pixels(pixels)
                index = y * map_w + x
                if preserve_transparency and alpha < 16:
                    fixed.add(index)
                    current = self._features_by_id.get(existing[index])
                    if current is None:
                        current = self._feature_for_tile(existing[index])
                    samples.append((current.average, current.quadrants, 0))
                    continue
                if not preserve_transparency:
                    alpha = 255
                if alpha < 255:
                    current = self._features_by_id.get(existing[index])
                    if current is None:
                        current = self._feature_for_tile(existing[index])
                    blend = alpha / 255.0
                    average = tuple(round(average[i] * blend + current.average[i] * (1.0 - blend)) for i in range(3))
                    quadrants = tuple(
                        round(quadrants[i] * blend + current.quadrants[i] * (1.0 - blend))
                        for i in range(len(quadrants))
                    )
                samples.append((average, quadrants, alpha))
            if progress:
                progress(y + 1, map_h)
        return samples, fixed

    @staticmethod
    def _neighbors(index: int, width: int, height: int) -> Iterable[int]:
        x, y = index % width, index // width
        if x > 0:
            yield index - 1
        if x + 1 < width:
            yield index + 1
        if y > 0:
            yield index - width
        if y + 1 < height:
            yield index + width

    @classmethod
    def _components_for(cls, materials: list[str], width: int, height: int, allowed: set[str]) -> list[list[int]]:
        seen: set[int] = set()
        components: list[list[int]] = []
        for start, material in enumerate(materials):
            if start in seen or material not in allowed:
                continue
            seen.add(start)
            queue = deque([start])
            component: list[int] = []
            while queue:
                index = queue.popleft()
                component.append(index)
                for neighbor in cls._neighbors(index, width, height):
                    if neighbor not in seen and materials[neighbor] in allowed:
                        seen.add(neighbor)
                        queue.append(neighbor)
            components.append(component)
        return sorted(components, key=len, reverse=True)

    def _best_material_score(
        self,
        sample: tuple[tuple[int, int, int], tuple[int, ...], int],
        materials: Iterable[str],
    ) -> tuple[int, str]:
        average, quadrants, _alpha = sample
        best: tuple[int, str] | None = None
        for material in materials:
            features = self._features_by_material.get(material, ())
            if not features:
                continue
            score = min(self._full_distance(average, quadrants, feature) for feature in features)
            candidate = (score, material)
            if best is None or candidate < best:
                best = candidate
        if best is None:
            return (0, "light_ground")
        return best

    def _remove_small_features(
        self,
        materials: list[str],
        samples: list[tuple[tuple[int, int, int], tuple[int, ...], int]],
        width: int,
        height: int,
        fixed: set[int],
        allowed: set[str],
        minimum_size: int,
    ) -> int:
        changed = 0
        for component in self._components_for(materials, width, height, allowed):
            editable = [index for index in component if index not in fixed]
            if len(component) >= minimum_size or not editable:
                continue
            for index in editable:
                materials[index] = self._best_material_score(samples[index], GROUND_MATERIALS)[1]
                changed += 1
        return changed

    def _enforce_maximum(
        self,
        materials: list[str],
        samples: list[tuple[tuple[int, int, int], tuple[int, ...], int]],
        fixed: set[int],
        family: set[str],
        maximum_ratio: float,
    ) -> int:
        total = len(materials)
        current = sum(1 for material in materials if material in family)
        maximum = math.floor(total * maximum_ratio)
        excess = max(0, current - maximum)
        if excess <= 0:
            return 0
        candidates: list[tuple[int, int]] = []
        for index, material in enumerate(materials):
            if material not in family or index in fixed:
                continue
            ground_score, _ground = self._best_material_score(samples[index], GROUND_MATERIALS)
            family_score, _family = self._best_material_score(samples[index], family)
            candidates.append((ground_score - family_score, index))
        candidates.sort()
        for _penalty, index in candidates[:excess]:
            materials[index] = self._best_material_score(samples[index], GROUND_MATERIALS)[1]
        return min(excess, len(candidates))

    def _enforce_minimum_ground(
        self,
        materials: list[str],
        samples: list[tuple[tuple[int, int, int], tuple[int, ...], int]],
        fixed: set[int],
        minimum_ratio: float,
    ) -> int:
        target = math.ceil(len(materials) * minimum_ratio)
        current = sum(1 for material in materials if material in GROUND_MATERIALS)
        missing = max(0, target - current)
        if missing <= 0:
            return 0
        candidates: list[tuple[int, int]] = []
        for index, material in enumerate(materials):
            if material in GROUND_MATERIALS or index in fixed:
                continue
            ground_score, _ground = self._best_material_score(samples[index], GROUND_MATERIALS)
            current_score, _current = self._best_material_score(samples[index], (material,))
            candidates.append((ground_score - current_score, index))
        candidates.sort()
        for _penalty, index in candidates[:missing]:
            materials[index] = self._best_material_score(samples[index], GROUND_MATERIALS)[1]
        return min(missing, len(candidates))

    def _enforce_minimum_buildable(
        self,
        materials: list[str],
        samples: list[tuple[tuple[int, int, int], tuple[int, ...], int]],
        fixed: set[int],
        minimum_ratio: float,
    ) -> int:
        target = math.ceil(len(materials) * minimum_ratio)
        current = materials.count("light_ground")
        missing = max(0, target - current)
        if missing <= 0:
            return 0
        light_features = self._features_by_material.get("light_ground", ())
        if not light_features:
            return 0
        candidates: list[tuple[int, int]] = []
        for index, material in enumerate(materials):
            if material == "light_ground" or index in fixed:
                continue
            average, quadrants, _alpha = samples[index]
            light_score = min(self._full_distance(average, quadrants, feature) for feature in light_features)
            current_score, _current = self._best_material_score(samples[index], (material,))
            candidates.append((light_score - current_score, index))
        candidates.sort()
        for _penalty, index in candidates[:missing]:
            materials[index] = "light_ground"
        return min(missing, len(candidates))

    @staticmethod
    def _dsu_find(parent: list[int], value: int) -> int:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    @classmethod
    def _dsu_union(cls, parent: list[int], rank: list[int], a: int, b: int) -> bool:
        ra, rb = cls._dsu_find(parent, a), cls._dsu_find(parent, b)
        if ra == rb:
            return False
        if rank[ra] < rank[rb]:
            ra, rb = rb, ra
        parent[rb] = ra
        if rank[ra] == rank[rb]:
            rank[ra] += 1
        return True

    def _connect_ground_components(
        self,
        materials: list[str],
        width: int,
        height: int,
        fixed: set[int],
        corridor_radius: int,
    ) -> tuple[int, set[int]]:
        components = self._components_for(materials, width, height, GROUND_MATERIALS)
        if len(components) <= 1:
            return 0, set()

        owner = [-1] * len(materials)
        distance = [-1] * len(materials)
        previous = [-1] * len(materials)
        queue: deque[int] = deque()
        for component_id, component in enumerate(components):
            for index in component:
                owner[index] = component_id
                distance[index] = 0
                queue.append(index)

        edges: dict[tuple[int, int], tuple[int, int, int]] = {}
        while queue:
            index = queue.popleft()
            for neighbor in self._neighbors(index, width, height):
                if neighbor in fixed and materials[neighbor] not in GROUND_MATERIALS:
                    continue
                if owner[neighbor] == -1:
                    owner[neighbor] = owner[index]
                    distance[neighbor] = distance[index] + 1
                    previous[neighbor] = index
                    queue.append(neighbor)
                elif owner[neighbor] != owner[index]:
                    a, b = sorted((owner[index], owner[neighbor]))
                    cost = distance[index] + distance[neighbor] + 1
                    current = edges.get((a, b))
                    candidate = (cost, index, neighbor)
                    if current is None or candidate < current:
                        edges[(a, b)] = candidate

        parent = list(range(len(components)))
        rank = [0] * len(components)
        selected: list[tuple[int, int]] = []
        for (_a, _b), (cost, left, right) in sorted(edges.items(), key=lambda item: item[1][0]):
            if self._dsu_union(parent, rank, owner[left], owner[right]):
                selected.append((left, right))
                if len(selected) == len(components) - 1:
                    break

        carve: set[int] = set()
        for left, right in selected:
            for start in (left, right):
                index = start
                while index != -1:
                    carve.add(index)
                    index = previous[index]

        if corridor_radius > 0:
            expanded = set(carve)
            for index in tuple(carve):
                x, y = index % width, index // width
                for dy in range(-corridor_radius, corridor_radius + 1):
                    for dx in range(-corridor_radius, corridor_radius + 1):
                        nx, ny = x + dx, y + dy
                        if 0 <= nx < width and 0 <= ny < height:
                            expanded.add(ny * width + nx)
            carve = expanded

        changed = 0
        for index in carve:
            if index in fixed or materials[index] == "light_ground":
                continue
            materials[index] = "light_ground"
            changed += 1
        return changed, {index for index in carve if index not in fixed}

    def _repair_playability(
        self,
        materials: list[str],
        samples: list[tuple[tuple[int, int, int], tuple[int, ...], int]],
        width: int,
        height: int,
        fixed: set[int],
        protected_cells: Iterable[tuple[int, int]],
        profile_name: str,
    ) -> tuple[int, set[int]]:
        profile = PLAYABILITY_PROFILES.get(profile_name)
        if profile is None:
            return 0, set()
        changed = 0
        locked_ground: set[int] = set()
        for x, y in protected_cells:
            if not (0 <= x < width and 0 <= y < height):
                continue
            index = y * width + x
            if index in fixed:
                continue
            locked_ground.add(index)
            if materials[index] != "light_ground":
                materials[index] = "light_ground"
                changed += 1

        changed += self._remove_small_features(
            materials, samples, width, height, fixed,
            {"light_water", "dark_water"}, int(profile["minimum_water_blob"]),
        )
        changed += self._remove_small_features(
            materials, samples, width, height, fixed,
            {"forest", "mountains"}, int(profile["minimum_blocked_blob"]),
        )
        # Semantic water expands slightly when the mandatory light-water shelf
        # and coast transitions are emitted. Reserve a small part of the final
        # budget here so the completed PUD still respects the selected profile's
        # advertised maximum water coverage.
        raw_water_limit = max(
            0.0,
            float(profile["maximum_water"]) - float(profile.get("shoreline_water_reserve", 0.0)),
        )
        changed += self._enforce_maximum(
            materials, samples, fixed, {"light_water", "dark_water"}, raw_water_limit
        )
        changed += self._enforce_maximum(
            materials, samples, fixed, {"forest", "mountains"}, float(profile["maximum_blocked"])
        )
        changed += self._enforce_minimum_ground(
            materials, samples, fixed, float(profile["minimum_ground"])
        )
        changed += self._enforce_minimum_buildable(
            materials, samples, fixed, float(profile["minimum_buildable"])
        )
        corridor_changes, corridor_cells = self._connect_ground_components(
            materials, width, height, fixed, int(profile["corridor_radius"])
        )
        changed += corridor_changes
        locked_ground |= corridor_cells
        return changed, locked_ground

    def _semantic_convert(
        self,
        image: Image.Image,
        map_size: tuple[int, int],
        existing: list[int],
        fit_mode: str,
        preserve_transparency: bool,
        natural_variants: bool,
        progress: Optional[Callable[[int, int], None]],
        playability_profile: str,
        protected_cells: Iterable[tuple[int, int]],
    ) -> GraphicTileResult:
        map_w, map_h = map_size
        samples, fixed = self._source_samples(
            image, map_size, existing, fit_mode, preserve_transparency, progress
        )
        semantic_features = [
            feature
            for material in SEMANTIC_MATERIALS
            for feature in self._features_by_material.get(material, ())
        ]
        if not semantic_features:
            raise ValueError("The selected tile pool does not contain solid terrain classes for color-aware conversion.")

        materials: list[str] = []
        for index, sample in enumerate(samples):
            if index in fixed:
                try:
                    corners = tuple(self.atlas.tile_corner_materials(existing[index]))
                    material = Counter(corners).most_common(1)[0][0]
                except Exception:
                    material = "light_ground"
                materials.append(material)
                continue
            average, quadrants, _alpha = sample
            ranked = self._rank_features(average, quadrants, semantic_features)
            material = self._uniform_material(ranked[0][1].tile_id) or "light_ground"
            materials.append(material)

        repairs, locked_ground = self._repair_playability(
            materials,
            samples,
            map_w,
            map_h,
            fixed,
            protected_cells,
            playability_profile,
        )

        lattice = lattice_from_material_grid(materials, map_w, map_h, default="light_ground")
        locked_nodes: set[tuple[int, int]] = set()
        for index in locked_ground:
            x, y = index % map_w, index // map_w
            for node in ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)):
                locked_nodes.add(node)
                lattice[node[1]][node[0]] = "light_ground"
        legalize_lattice(lattice, locked=locked_nodes)
        if any(value in {"light_water", "dark_water"} for row in lattice for value in row):
            repair_water_ground_bands(lattice, locked=locked_nodes)
            legalize_lattice(lattice, locked=locked_nodes)

        result = existing[:]
        changed: list[tuple[int, int]] = []
        emitted_materials: list[str] = []
        for y in range(map_h):
            for x in range(map_w):
                index = y * map_w + x
                if index in fixed:
                    selected = existing[index]
                else:
                    corners = (
                        lattice[y][x], lattice[y][x + 1],
                        lattice[y + 1][x], lattice[y + 1][x + 1],
                    )
                    unique = set(corners)
                    if len(unique) == 1:
                        material = corners[0]
                        features = self._features_by_material.get(material, ())
                        chooser = getattr(self.atlas, "choose_tile_for_corners", None)
                        # Water/coast alternates are not uniformly safe across
                        # every era. Let GameTileset choose its canonical record.
                        if material in WATER_MATERIALS and chooser is not None:
                            selected = int(chooser(corners, x, y, natural_variants))
                        elif features:
                            average, quadrants, _alpha = samples[index]
                            selected = self._select_ranked(
                                self._rank_features(average, quadrants, features), x, y, natural_variants
                            )
                        elif chooser is not None:
                            selected = int(chooser(corners, x, y, natural_variants))
                        else:
                            average, quadrants, _alpha = samples[index]
                            selected = self._select_ranked(
                                self._rank_features(average, quadrants, semantic_features), x, y, natural_variants
                            )
                    else:
                        chooser = getattr(self.atlas, "choose_tile_for_corners", None)
                        if chooser is not None:
                            selected = int(chooser(corners, x, y, natural_variants))
                        else:
                            dominant = Counter(corners).most_common(1)[0][0]
                            features = self._features_by_material.get(dominant, semantic_features)
                            average, quadrants, _alpha = samples[index]
                            selected = self._select_ranked(
                                self._rank_features(average, quadrants, features), x, y, natural_variants
                            )
                result[index] = selected
                try:
                    corners = tuple(self.atlas.tile_corner_materials(selected))
                    emitted_materials.append(Counter(corners).most_common(1)[0][0])
                except Exception:
                    emitted_materials.append("light_ground")
                if selected != existing[index]:
                    changed.append((x, y))

        classes = [self.gameplay_class(self.atlas, tile_id) for tile_id in result]
        class_counts = Counter(classes)
        passable_materials = [
            "light_ground" if value == "buildable" else "dark_ground" if value == "walkable" else "blocked"
            for value in classes
        ]
        components = self._components_for(passable_materials, map_w, map_h, GROUND_MATERIALS)
        metrics = {
            "buildable": class_counts.get("buildable", 0),
            "walkable": class_counts.get("walkable", 0),
            "water": class_counts.get("water", 0),
            "shore": class_counts.get("shore", 0),
            "blocked": class_counts.get("blocked", 0),
            "walkable_components": len(components),
            "largest_walkable_component": len(components[0]) if components else 0,
        }
        return GraphicTileResult(
            terrain=tuple(result),
            changed_cells=tuple(changed),
            source_size=image.size,
            target_size=map_size,
            candidate_count=len(self.features),
            gameplay_repairs=repairs,
            material_counts=tuple(sorted(Counter(emitted_materials).items())),
            gameplay_metrics=tuple(sorted(metrics.items())),
            safety_profile=playability_profile,
        )

    def convert(
        self,
        image: Image.Image,
        map_size: tuple[int, int],
        existing_terrain: Iterable[int],
        fit_mode: str = "Fit inside map",
        preserve_transparency: bool = True,
        natural_variants: bool = True,
        progress: Optional[Callable[[int, int], None]] = None,
        semantic_materials: bool = False,
        playability_profile: str = "Preserve picture",
        protected_cells: Iterable[tuple[int, int]] = (),
    ) -> GraphicTileResult:
        map_w, map_h = map_size
        existing = list(existing_terrain)
        if len(existing) != map_w * map_h:
            raise ValueError("Existing terrain does not match the map dimensions.")

        if semantic_materials:
            return self._semantic_convert(
                image,
                map_size,
                existing,
                fit_mode,
                preserve_transparency,
                natural_variants,
                progress,
                playability_profile,
                protected_cells,
            )

        samples, fixed = self._source_samples(
            image, map_size, existing, fit_mode, preserve_transparency, progress
        )
        result = existing[:]
        changed: list[tuple[int, int]] = []
        for y in range(map_h):
            for x in range(map_w):
                index = y * map_w + x
                if index in fixed:
                    continue
                average, quadrants, _alpha = samples[index]
                selected = self._select_ranked(
                    self._rank_features(average, quadrants, self._shortlist(average)),
                    x,
                    y,
                    natural_variants,
                )
                if result[index] != selected:
                    result[index] = selected
                    changed.append((x, y))

        return GraphicTileResult(
            terrain=tuple(result),
            changed_cells=tuple(changed),
            source_size=image.size,
            target_size=map_size,
            candidate_count=len(self.features),
        )
