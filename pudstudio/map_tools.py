from __future__ import annotations

from collections import Counter, deque
from dataclasses import replace
from functools import cache
import math
from typing import Callable, Iterable, Iterator, Sequence

from .game_assets import GameTileset, GROUP_TO_MATERIAL
from .pud_core import UnitRecord


FALLBACK_MATERIAL_BY_GROUP = {0x0: "light_water", **GROUP_TO_MATERIAL}


GOLD_TYPES = {0x56, 0x5C}
OIL_TYPES = {0x57, 0x5D}
START_TYPES = {0x5E, 0x5F}
TOWN_HALL_TYPES = frozenset({0x4A, 0x4B, 0x58, 0x59, 0x5A, 0x5B})
GOLD_MINE_TYPE = 0x5C
OIL_PATCH_TYPE = 0x5D
_EVEN_GRID_TYPES = frozenset(range(0x1A, 0x22)) | {
    0x26, 0x27,  # Other ships
    0x23, 0x28, 0x29, 0x2A, 0x2B, 0x2D, 0x38,  # Flyers
}


def tile_alignment_issue(type_id: int, x: int, y: int) -> str | None:
    """Check the top-left coordinates against the stock object's placement grid."""
    if type_id in _EVEN_GRID_TYPES and (x % 2 or y % 2):
        return "Flying units and ships must start on even columns and rows."
    if type_id == OIL_PATCH_TYPE and not (x % 2 and y % 2):
        return "Oil patches must start on odd columns and rows."
    return None


def hall_mine_clearance_issue(
    type_id: int, x: int, y: int, other_type_id: int, other_x: int, other_y: int,
) -> str | None:
    """Check separation in either placement direction using the stock footprints."""
    if type_id in TOWN_HALL_TYPES and other_type_id == GOLD_MINE_TYPE:
        hall_x, hall_y, mine_x, mine_y = x, y, other_x, other_y
        neighbor = "gold mine"
    elif type_id == GOLD_MINE_TYPE and other_type_id in TOWN_HALL_TYPES:
        hall_x, hall_y, mine_x, mine_y = other_x, other_y, x, y
        neighbor = "Town Hall-class building"
    else:
        return None
    gap = max(
        mine_x - (hall_x + 4), hall_x - (mine_x + 3),
        mine_y - (hall_y + 4), hall_y - (mine_y + 3),
    )
    if gap < 3:
        return f"Needs 3 tiles of clearance from the {neighbor} at ({other_x}, {other_y})."
    return None


def dominant_tile_material(atlas, tile_id: int) -> str:
    tile_id = int(tile_id)
    if atlas is not None:
        try:
            corners = tuple(atlas.tile_corner_materials(tile_id))
            if corners:
                return GameTileset.dominant_material(corners)
        except Exception:
            pass
    if 0 <= tile_id <= 0xFF:
        return FALLBACK_MATERIAL_BY_GROUP.get(tile_id >> 4, "unknown")
    corners = GameTileset.known_tile_corner_materials(tile_id)
    return GameTileset.dominant_material(corners) if corners else "unknown"


def material_grid(terrain: Iterable[int], atlas=None) -> list[str]:
    classify = cache(lambda tile_id: dominant_tile_material(atlas, tile_id))
    return [classify(tile_id) for tile_id in terrain]


def connected_region_sizes(
    materials: list[str],
    width: int,
    height: int,
    passable: set[str] | None = None,
) -> list[int]:
    passable = passable or {"light_ground", "dark_ground"}
    seen: set[int] = set()
    sizes: list[int] = []
    for start, material in enumerate(materials):
        if start in seen or material not in passable:
            continue
        seen.add(start)
        queue = deque([start])
        size = 0
        while queue:
            idx = queue.popleft()
            size += 1
            x, y = idx % width, idx // width
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if not (0 <= nx < width and 0 <= ny < height):
                    continue
                nidx = ny * width + nx
                if nidx not in seen and materials[nidx] in passable:
                    seen.add(nidx)
                    queue.append(nidx)
        sizes.append(size)
    return sorted(sizes, reverse=True)


def matching_unit_indices(
    units: Iterable[UnitRecord],
    *,
    owner: int | None = None,
    type_id: int | None = None,
    resources_only: bool = False,
) -> list[int]:
    result: list[int] = []
    for index, unit in enumerate(units):
        if owner is not None and unit.owner != owner:
            continue
        if type_id is not None and unit.type_id != type_id:
            continue
        if resources_only and not unit.is_resource_node:
            continue
        result.append(index)
    return result


def resource_totals(units: Iterable[UnitRecord]) -> dict[str, int]:
    totals = {"gold": 0, "oil": 0, "resource_nodes": 0}
    for unit in units:
        if not unit.is_resource_node:
            continue
        totals["resource_nodes"] += 1
        amount = unit.resource_amount or 0
        if unit.type_id in GOLD_TYPES:
            totals["gold"] += amount
        elif unit.type_id in OIL_TYPES:
            totals["oil"] += amount
    return totals


def _anchor_offset(old_size: int, new_size: int, mode: str) -> int:
    if mode in {"left", "top"}:
        return 0
    if mode in {"right", "bottom"}:
        return new_size - old_size
    return (new_size - old_size) // 2


def resize_grid_anchored(
    values: Sequence[int],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
    *,
    fill: int,
    anchor: str = "Center",
) -> tuple[list[int], int, int]:
    """Resize/crop a grid while pinning the old map to a 3x3 anchor.

    Returns ``(new_values, dx, dy)`` where ``dx``/``dy`` are the coordinate
    shifts that must also be applied to UNIT records.
    """
    if len(values) != old_width * old_height:
        raise ValueError("Source grid size does not match its dimensions.")
    if new_width <= 0 or new_height <= 0:
        raise ValueError("New dimensions must be positive.")
    key = anchor.strip().lower().replace("-", " ")
    horizontal = "left" if "left" in key else "right" if "right" in key else "center"
    vertical = "top" if "top" in key else "bottom" if "bottom" in key else "center"
    dx = _anchor_offset(old_width, new_width, horizontal)
    dy = _anchor_offset(old_height, new_height, vertical)
    result = [int(fill)] * (new_width * new_height)
    for old_y in range(old_height):
        new_y = old_y + dy
        if not 0 <= new_y < new_height:
            continue
        for old_x in range(old_width):
            new_x = old_x + dx
            if 0 <= new_x < new_width:
                result[new_y * new_width + new_x] = int(values[old_y * old_width + old_x])
    return result, dx, dy


def resize_units_anchored(
    units: Iterable[UnitRecord],
    dx: int,
    dy: int,
    new_width: int,
    new_height: int,
    footprint_for: Callable[[int], tuple[int, int]] | None = None,
    *,
    outside: str = "Drop",
) -> tuple[list[UnitRecord], int, int]:
    """Shift objects after resize and either drop or clamp out-of-bounds ones."""
    footprint_for = footprint_for or (lambda _type_id: (1, 1))
    mode = outside.strip().lower()
    kept: list[UnitRecord] = []
    dropped = 0
    clamped = 0
    for unit in units:
        clone = replace(unit, x=int(unit.x) + dx, y=int(unit.y) + dy)
        fw, fh = footprint_for(clone.type_id)
        fw, fh = max(1, int(fw)), max(1, int(fh))
        fits = clone.x >= 0 and clone.y >= 0 and clone.x + fw <= new_width and clone.y + fh <= new_height
        if fits:
            kept.append(clone)
            continue
        if mode.startswith("clamp") and fw <= new_width and fh <= new_height:
            clone.x = min(max(0, clone.x), new_width - fw)
            clone.y = min(max(0, clone.y), new_height - fh)
            kept.append(clone)
            clamped += 1
        else:
            dropped += 1
    return kept, dropped, clamped


def transform_grid(values: Sequence[int], width: int, height: int, operation: str) -> tuple[list[int], int, int]:
    """Rotate or flip a row-major map grid."""
    if len(values) != width * height:
        raise ValueError("Grid size does not match dimensions.")
    op = operation.strip().lower()
    if op in {"rotate 90° clockwise", "rotate 90 clockwise", "cw", "rotate cw"}:
        new_w, new_h = height, width
        result = [0] * (new_w * new_h)
        for y in range(height):
            for x in range(width):
                nx, ny = height - 1 - y, x
                result[ny * new_w + nx] = values[y * width + x]
    elif op in {"rotate 90° counter-clockwise", "rotate 90 counter-clockwise", "ccw", "rotate ccw"}:
        new_w, new_h = height, width
        result = [0] * (new_w * new_h)
        for y in range(height):
            for x in range(width):
                nx, ny = y, width - 1 - x
                result[ny * new_w + nx] = values[y * width + x]
    elif op in {"rotate 180°", "rotate 180", "180"}:
        new_w, new_h = width, height
        result = list(reversed(values))
    elif op in {"flip horizontal", "mirror horizontal", "horizontal"}:
        new_w, new_h = width, height
        result = [0] * len(values)
        for y in range(height):
            row = values[y * width:(y + 1) * width]
            result[y * width:(y + 1) * width] = reversed(row)
    elif op in {"flip vertical", "mirror vertical", "vertical"}:
        new_w, new_h = width, height
        result = [0] * len(values)
        for y in range(height):
            src = height - 1 - y
            result[y * width:(y + 1) * width] = values[src * width:(src + 1) * width]
    else:
        raise ValueError(f"Unknown map transform: {operation}")
    return [int(v) for v in result], new_w, new_h


def transform_units(
    units: Iterable[UnitRecord],
    width: int,
    height: int,
    operation: str,
    footprint_for: Callable[[int], tuple[int, int]] | None = None,
) -> tuple[list[UnitRecord], int, int]:
    """Transform object centers with the map while keeping sprite orientation."""
    footprint_for = footprint_for or (lambda _type_id: (1, 1))
    op = operation.strip().lower()
    new_w, new_h = (height, width) if "90" in op or op in {"cw", "ccw", "rotate cw", "rotate ccw"} else (width, height)
    transformed: list[UnitRecord] = []
    for unit in units:
        fw, fh = footprint_for(unit.type_id)
        fw, fh = max(1, int(fw)), max(1, int(fh))
        cx = unit.x + (fw - 1) / 2.0
        cy = unit.y + (fh - 1) / 2.0
        if op in {"rotate 90° clockwise", "rotate 90 clockwise", "cw", "rotate cw"}:
            ncx, ncy = height - 1 - cy, cx
        elif op in {"rotate 90° counter-clockwise", "rotate 90 counter-clockwise", "ccw", "rotate ccw"}:
            ncx, ncy = cy, width - 1 - cx
        elif op in {"rotate 180°", "rotate 180", "180"}:
            ncx, ncy = width - 1 - cx, height - 1 - cy
        elif op in {"flip horizontal", "mirror horizontal", "horizontal"}:
            ncx, ncy = width - 1 - cx, cy
        elif op in {"flip vertical", "mirror vertical", "vertical"}:
            ncx, ncy = cx, height - 1 - cy
        else:
            raise ValueError(f"Unknown map transform: {operation}")
        nx = int(round(ncx - (fw - 1) / 2.0))
        ny = int(round(ncy - (fh - 1) / 2.0))
        nx = min(max(0, nx), max(0, new_w - fw))
        ny = min(max(0, ny), max(0, new_h - fh))
        transformed.append(replace(unit, x=nx, y=ny))
    return transformed, new_w, new_h


def line_cells(start: tuple[int, int], end: tuple[int, int]) -> Iterator[tuple[int, int]]:
    """Yield an integer Bresenham line, including both endpoints."""
    x, y = start
    end_x, end_y = end
    dx = abs(end_x - x)
    dy = -abs(end_y - y)
    step_x = 1 if x < end_x else -1
    step_y = 1 if y < end_y else -1
    error = dx + dy
    while True:
        yield x, y
        if (x, y) == end:
            return
        twice_error = 2 * error
        if twice_error >= dy:
            error += dy
            x += step_x
        if twice_error <= dx:
            error += dx
            y += step_y


def spiral_positions(origin_x: int, origin_y: int, radius: int) -> Iterator[tuple[int, int]]:
    """Yield nearby coordinates in deterministic nearest-first rings."""
    yield origin_x, origin_y
    for r in range(1, max(0, int(radius)) + 1):
        for x in range(origin_x - r, origin_x + r + 1):
            yield x, origin_y - r
            yield x, origin_y + r
        for y in range(origin_y - r + 1, origin_y + r):
            yield origin_x - r, y
            yield origin_x + r, y


def nearest_legal_position(
    unit: UnitRecord,
    issue_for: Callable[[UnitRecord], object | None],
    *,
    radius: int = 24,
) -> UnitRecord | None:
    for x, y in spiral_positions(unit.x, unit.y, radius):
        candidate = replace(unit, x=x, y=y)
        if issue_for(candidate) is None:
            return candidate
    return None


def _distance(a: tuple[int, int], b: tuple[int, int]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def start_fairness_metrics(
    units: Iterable[UnitRecord],
    materials: Sequence[str],
    width: int,
    height: int,
    *,
    nearby_radius: int = 18,
) -> list[dict[str, int | float]]:
    """Return comparable resource/terrain metrics around each start record."""
    unit_list = list(units)
    starts = [u for u in unit_list if u.type_id in START_TYPES]
    gold = [u for u in unit_list if u.type_id in GOLD_TYPES]
    oil = [u for u in unit_list if u.type_id in OIL_TYPES]
    metrics: list[dict[str, int | float]] = []
    for start in starts:
        point = (start.x, start.y)
        nearest_gold = min((_distance(point, (u.x, u.y)) for u in gold), default=-1.0)
        nearest_oil = min((_distance(point, (u.x, u.y)) for u in oil), default=-1.0)
        local_gold = sum((u.resource_amount or 0) for u in gold if _distance(point, (u.x, u.y)) <= nearby_radius)
        forest = 0
        buildable = 0
        water = 0
        for y in range(max(0, start.y - nearby_radius), min(height, start.y + nearby_radius + 1)):
            for x in range(max(0, start.x - nearby_radius), min(width, start.x + nearby_radius + 1)):
                if (x - start.x) ** 2 + (y - start.y) ** 2 > nearby_radius ** 2:
                    continue
                material = materials[y * width + x]
                if material == "forest":
                    forest += 1
                elif material in {"light_ground", "dark_ground"}:
                    buildable += 1
                elif material in {"light_water", "dark_water", "light_coast", "dark_coast"}:
                    water += 1
        metrics.append({
            "owner": int(start.owner),
            "x": int(start.x),
            "y": int(start.y),
            "nearest_gold": round(nearest_gold, 2),
            "nearest_oil": round(nearest_oil, 2),
            "local_gold": int(local_gold),
            "forest_tiles": int(forest),
            "buildable_tiles": int(buildable),
            "water_tiles": int(water),
        })
    return metrics


def fairness_spread(metrics: Sequence[dict[str, int | float]], key: str) -> tuple[float, float, float]:
    values = [float(row[key]) for row in metrics if float(row[key]) >= 0]
    if not values:
        return 0.0, 0.0, 0.0
    low, high = min(values), max(values)
    return low, high, high - low


def scale_grid_nearest(
    values: Sequence[int],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
) -> list[int]:
    """Scale a row-major grid with center-based nearest-neighbor sampling.

    This is intended for map layers where values are categorical rather than
    continuous: MTXM, SQM, REGM, and OILM. Exact integer enlargements such as
    128x128 -> 256x256 duplicate each source cell evenly.
    """
    if len(values) != old_width * old_height:
        raise ValueError("Source grid size does not match its dimensions.")
    if min(old_width, old_height, new_width, new_height) <= 0:
        raise ValueError("Map dimensions must be positive.")
    result = [0] * (new_width * new_height)
    for new_y in range(new_height):
        source_y = min(old_height - 1, ((2 * new_y + 1) * old_height) // (2 * new_height))
        src_row = source_y * old_width
        dst_row = new_y * new_width
        for new_x in range(new_width):
            source_x = min(old_width - 1, ((2 * new_x + 1) * old_width) // (2 * new_width))
            result[dst_row + new_x] = int(values[src_row + source_x])
    return result




def _scaled_source_index_map(
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
) -> list[int]:
    """Map every destination cell to its center-nearest source cell."""
    result = [0] * (new_width * new_height)
    for new_y in range(new_height):
        source_y = min(old_height - 1, ((2 * new_y + 1) * old_height) // (2 * new_height))
        for new_x in range(new_width):
            source_x = min(old_width - 1, ((2 * new_x + 1) * old_width) // (2 * new_width))
            result[new_y * new_width + new_x] = source_y * old_width + source_x
    return result


def _scale_lattice_nearest(
    lattice: Sequence[Sequence[str]],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
) -> list[list[str]]:
    """Scale an endpoint-aligned shared-corner lattice.

    Scaling the *corners* rather than completed MTXM artwork enlarges solid
    regions while keeping each shoreline/forest/mud transition one tile wide.
    """
    if len(lattice) != old_height + 1 or any(len(row) != old_width + 1 for row in lattice):
        raise ValueError("Source lattice dimensions do not match the map.")
    result = [["light_ground"] * (new_width + 1) for _ in range(new_height + 1)]
    for y in range(new_height + 1):
        # Round to the closest original corner while keeping both endpoints exact.
        sy = min(old_height, (y * old_height * 2 + new_height) // (2 * new_height))
        for x in range(new_width + 1):
            sx = min(old_width, (x * old_width * 2 + new_width) // (2 * new_width))
            result[y][x] = str(lattice[sy][sx])
    return result


def _wall_material_for_tile(atlas, tile_id: int) -> str | None:
    try:
        corners = tuple(atlas.tile_corner_materials(int(tile_id)))
    except Exception:
        return None
    if corners == ("human_wall",) * 4:
        return "human_wall"
    if corners == ("orc_wall",) * 4:
        return "orc_wall"
    return None


def _wall_signature(mask: set[tuple[int, int]], x: int, y: int) -> int:
    """Eight-neighbor wall connectivity used to retain ends/corners/interiors."""
    bits = 0
    for bit, (dx, dy) in enumerate((
        (0, -1), (1, 0), (0, 1), (-1, 0),
        (1, -1), (1, 1), (-1, 1), (-1, -1),
    )):
        if (x + dx, y + dy) in mask:
            bits |= 1 << bit
    return bits


def _map_cell_center(value: int, old_size: int, new_size: int) -> int:
    """Map a source cell center to the nearest destination cell center."""
    numerator = (2 * value + 1) * new_size - old_size
    return min(new_size - 1, max(0, (numerator + old_size) // (2 * old_size)))


def _scale_wall_mask(mask: set[tuple[int, int]], old_width: int, old_height: int,
                     new_width: int, new_height: int) -> set[tuple[int, int]]:
    """Scale wall centerlines without multiplying their thickness.

    Every original wall cell maps to one destination cell. Cardinally adjacent
    source wall cells are connected after scaling, so long runs grow while wall
    caps and side edges remain one tile thick.
    """
    mapped = {
        ( _map_cell_center(x, old_width, new_width),
          _map_cell_center(y, old_height, new_height) )
        for x, y in mask
    }
    result = set(mapped)
    for x, y in mask:
        tx = _map_cell_center(x, old_width, new_width)
        ty = _map_cell_center(y, old_height, new_height)
        for nx, ny in ((x + 1, y), (x, y + 1)):
            if (nx, ny) not in mask:
                continue
            ntx = _map_cell_center(nx, old_width, new_width)
            nty = _map_cell_center(ny, old_height, new_height)
            if ty == nty:
                for px in range(min(tx, ntx), max(tx, ntx) + 1):
                    result.add((px, ty))
            elif tx == ntx:
                for py in range(min(ty, nty), max(ty, nty) + 1):
                    result.add((tx, py))
            else:
                # This only occurs with non-uniform resizing. Use a compact
                # Manhattan connector rather than creating a diagonal gap.
                step = 1 if ntx >= tx else -1
                for px in range(tx, ntx + step, step):
                    result.add((px, ty))
                step = 1 if nty >= ty else -1
                for py in range(ty, nty + step, step):
                    result.add((ntx, py))
    return result


def _choose_scaled_wall_tile(
    source_candidates: Sequence[tuple[int, int, int, int]],
    target_signature: int,
    mapped_source_x: int,
    mapped_source_y: int,
    fallback: int,
) -> int:
    if not source_candidates:
        return fallback
    exact = [candidate for candidate in source_candidates if candidate[0] == target_signature]
    pool = exact or list(source_candidates)

    def score(candidate: tuple[int, int, int, int]) -> tuple[int, int, int]:
        signature, x, y, tile_id = candidate
        cardinal_difference = ((signature ^ target_signature) & 0x0F).bit_count()
        diagonal_difference = ((signature ^ target_signature) & 0xF0).bit_count()
        distance = abs(x - mapped_source_x) + abs(y - mapped_source_y)
        return (cardinal_difference * 4 + diagonal_difference, distance, tile_id)

    return int(min(pool, key=score)[3])


def scale_terrain_geometry(
    source_terrain: Sequence[int],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
    atlas,
) -> tuple[list[int], list[int]]:
    """Enlarge map geometry while keeping transition artwork one tile wide.

    This is deliberately different from raw nearest-neighbor tile duplication:
    solid regions expand, but completed shoreline/tree/mud edge art is rebuilt
    from a scaled shared-corner lattice. No terrain material is invented, no
    decoration is applied, and walls are scaled as one-tile centerlines using
    the original map's own wall end/corner/interior tiles.

    Returns ``(terrain, source_indices)``. ``source_indices`` identifies the
    nearest original cell for each result cell so callers can preserve custom
    SQM/REGM values wherever the raw MTXM tile itself did not change.
    """
    if atlas is None:
        raise ValueError("A matching Warcraft II tileset atlas is required for geometry scaling.")
    if len(source_terrain) != old_width * old_height:
        raise ValueError("Source terrain grid size does not match its dimensions.")
    if min(old_width, old_height, new_width, new_height) <= 0:
        raise ValueError("Map dimensions must be positive.")

    source_tiles = [int(value) & 0xFFFF for value in source_terrain]
    source_corners = [tuple(atlas.tile_corner_materials(tile)) for tile in source_tiles]
    source_centers = [atlas.dominant_material(corners) for corners in source_corners]
    underlay = _fill_wall_underlay(source_centers, old_width, old_height)

    # Reconstruct the source map's real shared corner lattice. Valid PUD terrain
    # agrees at shared corners; voting only resolves malformed/custom conflicts.
    votes = [[Counter() for _ in range(old_width + 1)] for _ in range(old_height + 1)]
    for y in range(old_height):
        for x in range(old_width):
            index = y * old_width + x
            corners = source_corners[index]
            if source_centers[index] in {"human_wall", "orc_wall"}:
                corners = (underlay[index],) * 4
            for (node_x, node_y), material in zip(
                ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)), corners
            ):
                votes[node_y][node_x][material] += 1

    source_lattice: list[list[str]] = []
    for y, row in enumerate(votes):
        lattice_row: list[str] = []
        for x, counter in enumerate(row):
            if counter:
                lattice_row.append(counter.most_common(1)[0][0])
            else:
                cx = min(old_width - 1, max(0, x - 1))
                cy = min(old_height - 1, max(0, y - 1))
                lattice_row.append(underlay[cy * old_width + cx])
        source_lattice.append(lattice_row)

    scaled_lattice = _scale_lattice_nearest(
        source_lattice, old_width, old_height, new_width, new_height
    )
    source_indices = _scaled_source_index_map(
        old_width, old_height, new_width, new_height
    )
    terrain = [0] * (new_width * new_height)

    # Build normal terrain first. Preserve the exact original tile whenever the
    # mapped source cell has the same corner pattern; otherwise emit only the
    # required boundary tile, without random variants or shoreline band repair.
    from .game_assets import PAIR_TO_TRANSITION
    for y in range(new_height):
        for x in range(new_width):
            index = y * new_width + x
            corners = (
                scaled_lattice[y][x], scaled_lattice[y][x + 1],
                scaled_lattice[y + 1][x], scaled_lattice[y + 1][x + 1],
            )
            source_index = source_indices[index]
            if source_corners[source_index] == corners and source_centers[source_index] not in {"human_wall", "orc_wall"}:
                terrain[index] = source_tiles[source_index]
                continue
            unique = frozenset(corners)
            if len(unique) == 1 or unique in PAIR_TO_TRANSITION:
                terrain[index] = int(atlas.choose_tile_for_corners(corners, x, y, randomize=False))
            else:
                # Preserve a nearby original junction rather than flattening it
                # into a new lake/mud/grass material that was not in the map.
                terrain[index] = source_tiles[source_index]

    # Overlay Human and Orc walls using scaled one-tile masks and original wall
    # artwork chosen by neighbor connectivity.
    for wall_material, fallback in (("human_wall", 0x90), ("orc_wall", 0xA0)):
        source_mask = {
            (index % old_width, index // old_width)
            for index, material in enumerate(source_centers)
            if material == wall_material
        }
        if not source_mask:
            continue
        target_mask = _scale_wall_mask(source_mask, old_width, old_height, new_width, new_height)
        source_candidates = [
            (_wall_signature(source_mask, x, y), x, y, source_tiles[y * old_width + x])
            for x, y in source_mask
        ]
        for x, y in target_mask:
            sx = min(old_width - 1, ((2 * x + 1) * old_width) // (2 * new_width))
            sy = min(old_height - 1, ((2 * y + 1) * old_height) // (2 * new_height))
            terrain[y * new_width + x] = _choose_scaled_wall_tile(
                source_candidates,
                _wall_signature(target_mask, x, y),
                sx,
                sy,
                fallback,
            )

    return terrain, source_indices

def scale_units_proportional(
    units: Iterable[UnitRecord],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
    footprint_for: Callable[[int], tuple[int, int]] | None = None,
) -> tuple[list[UnitRecord], int]:
    """Scale object coordinates with a resized map and clamp footprints safely."""
    footprint_for = footprint_for or (lambda _type_id: (1, 1))
    result: list[UnitRecord] = []
    clamped = 0
    for unit in units:
        fw, fh = footprint_for(unit.type_id)
        fw, fh = max(1, int(fw)), max(1, int(fh))
        new_x = int(round(int(unit.x) * new_width / max(1, old_width)))
        new_y = int(round(int(unit.y) * new_height / max(1, old_height)))
        safe_x = min(max(0, new_x), max(0, new_width - fw))
        safe_y = min(max(0, new_y), max(0, new_height - fh))
        if safe_x != new_x or safe_y != new_y:
            clamped += 1
        result.append(replace(unit, x=safe_x, y=safe_y))
    return result, clamped


def combine_grids_2x2(
    top_left: Sequence[int],
    top_right: Sequence[int],
    bottom_left: Sequence[int],
    bottom_right: Sequence[int],
    width: int,
    height: int,
) -> list[int]:
    """Combine four equally-sized row-major grids into a 2x2 mosaic."""
    expected = width * height
    grids = (top_left, top_right, bottom_left, bottom_right)
    if any(len(grid) != expected for grid in grids):
        raise ValueError("All four source grids must match the supplied dimensions.")
    new_width = width * 2
    new_height = height * 2
    result = [0] * (new_width * new_height)
    for y in range(height):
        dst = y * new_width
        src = y * width
        result[dst:dst + width] = [int(v) for v in top_left[src:src + width]]
        result[dst + width:dst + new_width] = [int(v) for v in top_right[src:src + width]]
    for y in range(height):
        dst = (y + height) * new_width
        src = y * width
        result[dst:dst + width] = [int(v) for v in bottom_left[src:src + width]]
        result[dst + width:dst + new_width] = [int(v) for v in bottom_right[src:src + width]]
    return result


def combine_units_2x2(
    top_left: Iterable[UnitRecord],
    top_right: Iterable[UnitRecord],
    bottom_left: Iterable[UnitRecord],
    bottom_right: Iterable[UnitRecord],
    width: int,
    height: int,
) -> list[UnitRecord]:
    """Copy four object lists into their respective quadrants."""
    result: list[UnitRecord] = []
    for units, dx, dy in (
        (top_left, 0, 0),
        (top_right, width, 0),
        (bottom_left, 0, height),
        (bottom_right, width, height),
    ):
        result.extend(replace(unit, x=int(unit.x) + dx, y=int(unit.y) + dy) for unit in units)
    return result


def repair_dark_grass_sqm(terrain: Sequence[int], sqm: Sequence[int]) -> tuple[list[int], int]:
    """Return an SQM copy where dark grass and its transitions are buildable."""
    if len(terrain) != len(sqm):
        raise ValueError("Terrain and SQM grids must have the same number of cells.")
    result = [int(value) for value in sqm]
    changed = 0
    for index, tile_id in enumerate(terrain):
        tile_id = int(tile_id) & 0xFFFF
        if 0x60 <= tile_id <= 0x6F or (tile_id >> 8) == 0x06:
            if result[index] != 0x0001:
                result[index] = 0x0001
                changed += 1
    return result, changed

# Solid interior families whose alternate tiles are safe to use as decoration.
# Water/coast variants are intentionally excluded because some era-specific
# alternates are transition artwork rather than interchangeable solid tiles.
DECORATABLE_MATERIALS = (
    "light_ground",
    "dark_ground",
    "forest",
    "mountains",
    "human_wall",
    "orc_wall",
)


def scale_material_grid_nearest(
    values: Sequence[str],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
) -> list[str]:
    """Scale a categorical material grid without converting values to integers."""
    if len(values) != old_width * old_height:
        raise ValueError("Source material grid size does not match its dimensions.")
    if min(old_width, old_height, new_width, new_height) <= 0:
        raise ValueError("Map dimensions must be positive.")
    result = [""] * (new_width * new_height)
    for new_y in range(new_height):
        source_y = min(old_height - 1, ((2 * new_y + 1) * old_height) // (2 * new_height))
        src_row = source_y * old_width
        dst_row = new_y * new_width
        for new_x in range(new_width):
            source_x = min(old_width - 1, ((2 * new_x + 1) * old_width) // (2 * new_width))
            result[dst_row + new_x] = str(values[src_row + source_x])
    return result


def _fill_wall_underlay(materials: Sequence[str], width: int, height: int) -> list[str]:
    """Replace wall cells with the nearest surrounding non-wall material.

    Walls are overlaid after the normal terrain has been autotiled. Giving them
    a local ground underlay prevents a wall rectangle from forcing unrelated
    shoreline/forest transitions around its perimeter.
    """
    walls = {"human_wall", "orc_wall"}
    result = list(materials)
    queue = deque()
    owner: list[str | None] = [None] * (width * height)
    for index, material in enumerate(materials):
        if material not in walls:
            owner[index] = material
            queue.append(index)
    if not queue:
        return ["light_ground"] * (width * height)
    while queue:
        index = queue.popleft()
        x, y = index % width, index // width
        value = owner[index] or "light_ground"
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if not (0 <= nx < width and 0 <= ny < height):
                continue
            nindex = ny * width + nx
            if owner[nindex] is None:
                owner[nindex] = value
                queue.append(nindex)
    for index, material in enumerate(materials):
        if material in walls:
            result[index] = owner[index] or "light_ground"
    return result


def rebuild_scaled_terrain(
    source_terrain: Sequence[int],
    old_width: int,
    old_height: int,
    new_width: int,
    new_height: int,
    atlas,
    *,
    randomize: bool = True,
) -> tuple[list[int], list[int], list[int], list[str]]:
    """Smart-scale terrain and regenerate legal edges at the target size.

    Raw MTXM nearest-neighbor scaling duplicates transition artwork into long
    stripes. This helper scales the *material map*, rebuilds legal Warcraft II
    water/coast/mud/grass/dark-grass/tree/rock transitions, then overlays wall
    interiors using safe solid variants. SQM and REGM are derived from the final
    emitted MTXM tiles so tree, rock, wall, and buildability flags stay correct.
    """
    if atlas is None:
        raise ValueError("A matching Warcraft II tileset atlas is required.")
    if len(source_terrain) != old_width * old_height:
        raise ValueError("Source terrain grid size does not match its dimensions.")

    from .terrain_autotile import lattice_from_material_grid, legalize_lattice, repair_water_ground_bands

    source_materials = [
        atlas.dominant_material(atlas.tile_corner_materials(int(tile_id)))
        for tile_id in source_terrain
    ]
    scaled_materials = scale_material_grid_nearest(
        source_materials, old_width, old_height, new_width, new_height
    )
    wall_materials = {"human_wall", "orc_wall"}
    underlay = _fill_wall_underlay(scaled_materials, new_width, new_height)
    lattice = lattice_from_material_grid(underlay, new_width, new_height)
    repair_water_ground_bands(lattice)
    legalize_lattice(lattice, passes=16)

    terrain: list[int] = []
    for y in range(new_height):
        for x in range(new_width):
            corners = (
                lattice[y][x], lattice[y][x + 1],
                lattice[y + 1][x], lattice[y + 1][x + 1],
            )
            terrain.append(atlas.choose_tile_for_corners(corners, x, y, randomize))

    # Walls have no ordinary ground transition pair. Overlay them after the
    # surrounding terrain has been rebuilt and choose coordinate-stable variants
    # so large scaled wall blocks no longer repeat the same source tile in 2x2/4x4 chunks.
    for index, material in enumerate(scaled_materials):
        if material not in wall_materials:
            continue
        x, y = index % new_width, index // new_width
        terrain[index] = atlas.choose_solid(material, x, y, randomize)

    movement = [atlas.movement_values_for_tile(tile_id) for tile_id in terrain]
    sqm = [pair[0] for pair in movement]
    regm = [pair[1] for pair in movement]
    return terrain, sqm, regm, scaled_materials


def decorate_solid_terrain(
    terrain: Sequence[int],
    atlas,
    material: str,
    *,
    mode: str = "random",
    density: float = 100.0,
    seed: int = 0,
    uniform_tile: int | None = None,
) -> tuple[list[int], int]:
    """Decorate only solid tiles of one material family.

    Transition matrices are deliberately untouched so shorelines, tree edges,
    rock edges, and light/dark grass boundaries remain legal. ``mode='random'``
    chooses among decodable variants using a repeatable seed and density.
    ``mode='uniform'`` replaces every matching solid cell with one chosen variant.
    """
    import random

    if atlas is None:
        raise ValueError("A Warcraft II tileset atlas is required.")
    variants = [int(tile) for tile in atlas.solid_variants(material) if atlas.can_decode(int(tile))]
    if not variants:
        raise ValueError(f"No decodable solid variants are available for {material!r}.")
    density = max(0.0, min(100.0, float(density)))
    normalized_mode = mode.strip().lower()
    if normalized_mode not in {"random", "uniform"}:
        raise ValueError("Decoration mode must be 'random' or 'uniform'.")
    if uniform_tile is None:
        uniform_tile = variants[0]
    uniform_tile = int(uniform_tile)
    if uniform_tile not in variants:
        raise ValueError("The selected uniform tile is not a valid variant for this material.")

    rng = random.Random(int(seed))
    result = [int(tile) for tile in terrain]
    changed = 0
    for index, tile_id in enumerate(result):
        # This test excludes transition groups and preserves all terrain edges.
        if atlas.material_from_tile_id(int(tile_id)) != material:
            continue
        if normalized_mode == "random":
            if rng.random() * 100.0 >= density:
                continue
            replacement = rng.choice(variants)
            if len(variants) > 1 and replacement == tile_id:
                replacement = variants[(variants.index(replacement) + 1 + rng.randrange(len(variants) - 1)) % len(variants)]
        else:
            replacement = uniform_tile
        if replacement != tile_id:
            result[index] = replacement
            changed += 1
    return result, changed


def remap_terrain_for_era(terrain, destination):
    '''Translate unavailable art variants without changing terrain geometry.'''
    mapping = {}
    for tile in sorted(set(terrain)):
        if destination.can_decode(tile):
            mapping[tile] = tile
            continue
        # Low nibble selects the visual variant. Retain the group and
        # transition shape, and never turn trees/water/walls into grass.
        base = tile & 0xFFF0
        candidates = [base + i for i in range(16) if destination.can_decode(base+i)]
        movement = GameTileset.movement_values_for_tile(tile)
        corners = GameTileset.known_tile_corner_materials(tile)
        valid = [t for t in candidates if GameTileset.movement_values_for_tile(t)==movement
                 and GameTileset.known_tile_corner_materials(t)==corners]
        if not valid:
            raise ValueError(f"Tile 0x{tile:04X} has no equivalent in the destination tileset.")
        mapping[tile] = min(valid)
    return [mapping[t] for t in terrain]


def generated_terrain_issue(unit,width,height,terrain,footprint,movement):
    fw,fh=footprint(unit.type_id)
    fw,fh=max(1,fw),max(1,fh)
    if unit.x<0 or unit.y<0 or unit.x+fw>width or unit.y+fh>height:return "outside map"
    alignment=tile_alignment_issue(unit.type_id,unit.x,unit.y)
    if alignment:return alignment
    mode=movement(unit.type_id)
    if mode==1 and unit.type_id not in (GOLD_MINE_TYPE,OIL_PATCH_TYPE):return None
    allowed={"light_water","dark_water"} if unit.type_id==OIL_PATCH_TYPE or mode==2 else {"light_ground","dark_ground"}
    for y in range(unit.y,unit.y+fh):
        for x in range(unit.x,unit.x+fw):
            corners=GameTileset.known_tile_corner_materials(terrain[y*width+x])
            if not corners or not set(corners)<=allowed:
                return f"unit 0x{unit.type_id:02X}, tile 0x{terrain[y*width+x]:04X} at ({x},{y})"
    return None
