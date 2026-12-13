from __future__ import annotations

from collections import Counter, deque
import heapq
from functools import lru_cache
from typing import Iterable, Optional

from .game_assets import GROUP_TO_MATERIAL, TRANSITION_PAIRS


# Warcraft II does not contain transitions for every arbitrary material pair.
# These are the only terrain pairs represented by the game's transition groups.
TRANSITION_GRAPH: dict[str, set[str]] = {}
for first, second in TRANSITION_PAIRS.values():
    TRANSITION_GRAPH.setdefault(first, set()).add(second)
    TRANSITION_GRAPH.setdefault(second, set()).add(first)
for material in GROUP_TO_MATERIAL.values():
    TRANSITION_GRAPH.setdefault(material, set())

KNOWN_MATERIALS = tuple(sorted(TRANSITION_GRAPH))
LEGAL_SETS: tuple[frozenset[str], ...] = tuple(
    [frozenset((material,)) for material in KNOWN_MATERIALS]
    + [frozenset(pair) for pair in TRANSITION_PAIRS.values()]
)


@lru_cache(maxsize=None)
def material_path(start: str, end: str) -> tuple[str, ...]:
    """Return the shortest legal Warcraft II transition path between materials."""
    if start == end:
        return (start,)
    if start not in TRANSITION_GRAPH or end not in TRANSITION_GRAPH:
        return ()
    queue = deque([(start, (start,))])
    seen = {start}
    while queue:
        value, path = queue.popleft()
        for neighbor in sorted(TRANSITION_GRAPH[value]):
            if neighbor in seen:
                continue
            next_path = path + (neighbor,)
            if neighbor == end:
                return next_path
            seen.add(neighbor)
            queue.append((neighbor, next_path))
    return ()


@lru_cache(maxsize=None)
def material_distance(start: str, end: str) -> int:
    path = material_path(start, end)
    return len(path) - 1 if path else 99


@lru_cache(maxsize=None)
def spaced_material_path(start: str, end: str) -> tuple[str, ...]:
    """Return a legal material path with natural Warcraft II shoreline spacing.

    Warcraft II's light-water/dark-coast transition artwork reads visually as
    light water.  A transition cell therefore cannot double as the first visible
    coast cell.  Preserve one complete solid light-water cell before that
    boundary, but do *not* create a solid dark-mud strip after it.  The normal
    Warcraft II coast reads as light mud, so preserve a complete light-coast
    cell before the shoreline blends into grass/ground.
    """
    path = material_path(start, end)
    if not path:
        return ()
    expanded: list[str] = [path[0]]
    for previous, value in zip(path, path[1:]):
        if frozenset((previous, value)) == frozenset(("light_water", "dark_coast")):
            # The mixed boundary is visually light water. Preserve one whole
            # light-water cell, but let dark coast exist only as the transition
            # material between water and the visible light-mud coast.
            if previous == "light_water":
                expanded.extend(("light_water", "dark_coast"))
            else:
                expanded.extend(("light_water", "light_water"))
        else:
            expanded.append(value)
    return tuple(expanded)


@lru_cache(maxsize=None)
def spaced_material_distance(start: str, end: str) -> int:
    path = spaced_material_path(start, end)
    return len(path) - 1 if path else 99


def legal_corner_set(corners: Iterable[str]) -> bool:
    values = frozenset(corners)
    return values in LEGAL_SETS


def _nearest_in_candidate(value: str, candidate: frozenset[str]) -> str:
    return min(candidate, key=lambda item: (material_distance(value, item), item != value, item))


def best_legal_set(corners: tuple[str, str, str, str], required: frozenset[str] = frozenset()) -> frozenset[str]:
    candidates = [candidate for candidate in LEGAL_SETS if required <= candidate]
    if not candidates:
        candidates = list(LEGAL_SETS)

    def score(candidate: frozenset[str]) -> tuple[int, int, int, tuple[str, ...]]:
        distances = [min(material_distance(value, item) for item in candidate) for value in corners]
        changed = sum(1 for value in corners if value not in candidate)
        # Prefer a real two-material transition over flattening when scores tie.
        return (sum(distances), changed, 0 if len(candidate) == 2 else 1, tuple(sorted(candidate)))

    return min(candidates, key=score)


def coerce_legal_corners(corners: tuple[str, str, str, str], required: frozenset[str] = frozenset()) -> tuple[str, str, str, str]:
    if legal_corner_set(corners):
        return corners
    candidate = best_legal_set(corners, required)
    return tuple(_nearest_in_candidate(value, candidate) for value in corners)  # type: ignore[return-value]


def lattice_from_material_grid(materials: list[str] | tuple[str, ...], width: int, height: int, default: str = "light_ground") -> list[list[str]]:
    """Convert center-cell materials to a shared-corner lattice for marching squares."""
    if len(materials) != width * height:
        raise ValueError("Material grid dimensions do not match.")
    votes = [[Counter() for _ in range(width + 1)] for _ in range(height + 1)]
    for y in range(height):
        for x in range(width):
            value = materials[y * width + x]
            votes[y][x][value] += 1
            votes[y][x + 1][value] += 1
            votes[y + 1][x][value] += 1
            votes[y + 1][x + 1][value] += 1
    lattice: list[list[str]] = []
    for row in votes:
        lattice.append([
            counter.most_common(1)[0][0] if counter else default
            for counter in row
        ])
    return lattice


def legalize_lattice(
    lattice: list[list[str]],
    locked: Optional[set[tuple[int, int]]] = None,
    bounds: Optional[tuple[int, int, int, int]] = None,
    passes: int = 6,
) -> set[tuple[int, int]]:
    """Project every 2x2 corner block onto a real Warcraft II transition pair.

    The lattice is edited in place. Locked corner coordinates are preserved.
    """
    if not lattice or not lattice[0]:
        return set()
    locked = locked or set()
    lattice_h = len(lattice)
    lattice_w = len(lattice[0])
    if bounds is None:
        left, top, right, bottom = 0, 0, lattice_w - 2, lattice_h - 2
    else:
        left, top, right, bottom = bounds
        left = max(0, left)
        top = max(0, top)
        right = min(lattice_w - 2, right)
        bottom = min(lattice_h - 2, bottom)
    changed: set[tuple[int, int]] = set()

    sweeps = ((range(top, bottom + 1), range(left, right + 1)),
              (range(bottom, top - 1, -1), range(right, left - 1, -1)))
    for _ in range(max(1, passes)):
        pass_changed = False
        for ys, xs in sweeps:
            for y in ys:
                for x in xs:
                    coords = ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))
                    corners = tuple(lattice[cy][cx] for cx, cy in coords)
                    if legal_corner_set(corners):
                        continue
                    required = frozenset(lattice[cy][cx] for cx, cy in coords if (cx, cy) in locked)
                    candidate = best_legal_set(corners, required)
                    for (cx, cy), value in zip(coords, corners):
                        if (cx, cy) in locked:
                            continue
                        replacement = _nearest_in_candidate(value, candidate)
                        if replacement != lattice[cy][cx]:
                            lattice[cy][cx] = replacement
                            changed.add((cx, cy))
                            pass_changed = True
        if not pass_changed:
            break
    return changed


def paint_lattice_with_bands(
    lattice: list[list[str]],
    painted_nodes: set[tuple[int, int]],
    target: str,
    *, repair_shores: bool = True,
) -> set[tuple[int, int]]:
    """Paint a material and automatically add every required intermediate band.

    Example: dark water painted into ground becomes dark water -> light water ->
    dark coast -> light coast -> light ground, matching the actual game tiles.
    """
    if not lattice or not lattice[0] or not painted_nodes:
        return set()
    height = len(lattice)
    width = len(lattice[0])
    valid_nodes = {(x, y) for x, y in painted_nodes if 0 <= x < width and 0 <= y < height}
    if not valid_nodes:
        return set()

    reachable_distances = [
        spaced_material_distance(target, material)
        for material in KNOWN_MATERIALS
        if spaced_material_distance(target, material) < 99
    ]
    max_radius = max(reachable_distances, default=1)
    distances: dict[tuple[int, int], int] = {coord: 0 for coord in valid_nodes}
    queue = deque(valid_nodes)
    while queue:
        x, y = queue.popleft()
        distance = distances[(x, y)]
        if distance >= max_radius:
            continue
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = x + dx, y + dy
                if not (0 <= nx < width and 0 <= ny < height) or (nx, ny) in distances:
                    continue
                distances[(nx, ny)] = distance + 1
                queue.append((nx, ny))

    changed: set[tuple[int, int]] = set()
    for (x, y), distance in sorted(distances.items(), key=lambda item: item[1]):
        if distance == 0:
            replacement = target
        else:
            path = spaced_material_path(target, lattice[y][x])
            if not path:
                continue
            replacement = path[min(distance, len(path) - 1)]
        if lattice[y][x] != replacement:
            lattice[y][x] = replacement
            changed.add((x, y))

    xs = [coord[0] for coord in distances]
    ys = [coord[1] for coord in distances]
    bounds = (min(xs) - 1, min(ys) - 1, max(xs), max(ys))
    locks = set(valid_nodes)
    if not repair_shores:
        for yy in range(max(0,bounds[1]),min(height,bounds[3]+2)):
            for xx in range(max(0,bounds[0]),min(width,bounds[2]+2)):
                if (xx,yy) not in distances:locks.add((xx,yy))
    changed |= legalize_lattice(lattice, locked=locks, bounds=bounds)
    # Rebuild the shoreline chain after legalizing local corners. This catches the
    # dark-ground/light-ground mismatch that can otherwise appear on curved water
    # edges when several legal two-material tiles meet.
    # Water paint itself remains locked, but land/forest/rock paint is allowed to
    # yield to the mandatory shoreline bands. Otherwise painting dark mud beside
    # an existing half-water tile could pin an invalid dark-ground corner in place.
    if target in {"light_water", "dark_water"}:
        shoreline_locks = valid_nodes
    elif target in {"light_ground", "forest", "mountains"}:
        # Preserve the complete legal path that was just carved out of water.
        # Locking only the feature core lets the water repair consume its required
        # light-ground separator on small islands and peninsulas.
        shoreline_locks = set(changed)
    else:
        shoreline_locks = set()
    if repair_shores:
        changed |= repair_water_ground_bands(lattice, locked=shoreline_locks)
    return changed


def _octile_distances(
    sources: set[tuple[int, int]],
    width: int,
    height: int,
    max_cost: int,
) -> dict[tuple[int, int], int]:
    """Return a short-range chamfer distance field with rounded contours.

    Orthogonal steps cost 10 and diagonal steps cost 14.  This preserves the
    legal one-tile shoreline bands while avoiding the square Chebyshev halo that
    previously cut rectangular light-mud boxes into curved beaches.
    """
    distances: dict[tuple[int, int], int] = {coord: 0 for coord in sources}
    heap: list[tuple[int, int, int]] = [(0, x, y) for x, y in sources]
    heapq.heapify(heap)
    moves = (
        (-1, 0, 10), (1, 0, 10), (0, -1, 10), (0, 1, 10),
        (-1, -1, 14), (1, -1, 14), (-1, 1, 14), (1, 1, 14),
    )
    while heap:
        distance, x, y = heapq.heappop(heap)
        if distance != distances.get((x, y)) or distance >= max_cost:
            continue
        for dx, dy, cost in moves:
            nx, ny = x + dx, y + dy
            next_distance = distance + cost
            if not (0 <= nx < width and 0 <= ny < height) or next_distance > max_cost:
                continue
            if next_distance < distances.get((nx, ny), max_cost + 1):
                distances[(nx, ny)] = next_distance
                heapq.heappush(heap, (next_distance, nx, ny))
    return distances


def _thin_solid_dark_coast(
    lattice: list[list[str]],
    distances: dict[tuple[int, int], int],
    locked: set[tuple[int, int]],
) -> set[tuple[int, int]]:
    """Prevent the transition-only dark-mud family from becoming a solid tile.

    Rounded distance contours can occasionally create a 2x2 block whose four
    corners are all ``dark_coast``. That emits a solid dark-mud MTXM record—the
    exact stripe that looks wrong beside otherwise light-mud Warcraft II coasts.
    Thin those rare blocks toward the land side and lock the correction while
    re-legalizing neighboring transition corners.
    """
    if not lattice or not lattice[0]:
        return set()
    height = len(lattice)
    width = len(lattice[0])
    changed: set[tuple[int, int]] = set()
    correction_locks: set[tuple[int, int]] = set()

    for _ in range(24):
        blocks: list[tuple[int, int]] = []
        for y in range(height - 1):
            for x in range(width - 1):
                coords = ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))
                if all(lattice[cy][cx] == "dark_coast" for cx, cy in coords):
                    blocks.append((x, y))
        if not blocks:
            break

        pass_changed = False
        for x, y in blocks:
            candidates = [
                coord
                for coord in ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))
                if coord not in locked
            ]
            if not candidates:
                continue
            # Move the outermost corner into the visible light-mud coast.
            cx, cy = max(
                candidates,
                key=lambda coord: (distances.get(coord, 1 << 30), coord[1], coord[0]),
            )
            if lattice[cy][cx] != "light_coast":
                lattice[cy][cx] = "light_coast"
                changed.add((cx, cy))
                correction_locks.add((cx, cy))
                pass_changed = True
        if not pass_changed:
            break
        changed |= legalize_lattice(
            lattice,
            locked=locked | correction_locks,
            passes=8,
        )
    return changed


def repair_water_ground_bands(
    lattice: list[list[str]],
    locked: Optional[set[tuple[int, int]]] = None,
    *,
    compact: bool = False,
) -> set[tuple[int, int]]:
    """Rebuild a contour-following water-to-ground shoreline chain.

    Warcraft II's light-water/dark-coast transition artwork reads visually as
    light water.  The shoreline therefore needs one complete light-water shelf
    before that transition can lead into dark coast.  Without the shelf, the
    following coast and mud bands flatten into square outlines around curved or
    half-water tiles.
    """
    if not lattice or not lattice[0]:
        return set()
    user_locked = set(locked or ())
    height = len(lattice)
    width = len(lattice[0])
    dark_core = {
        (x, y) for y, row in enumerate(lattice) for x, value in enumerate(row)
        if value == "dark_water"
    }
    light_water = {
        (x, y) for y, row in enumerate(lattice) for x, value in enumerate(row)
        if value == "light_water"
    }
    if dark_core:
        water_core = dark_core
        # Octile distance bands are wider on cardinal runs than diagonals. Three
        # light-water bands place the single dark-coast node in a narrow cardinal
        # band, preventing it from becoming a full visible dark-mud tile. The two
        # following light-coast nodes produce the intended solid light-mud coast.
        shore_path = (
            "dark_water", "light_water", "light_water", "light_water",
            # Dark coast is only the hidden/intermediate transition family.  A
            # wider light-coast run guarantees that the visible shoreline is the
            # classic light mud even after rounded corners are legalized.
            "dark_coast", "light_coast", "light_coast", "light_coast",
            "light_ground", "light_ground",
        )
    elif light_water:
        water_core = light_water
        shore_path = (
            "light_water", "light_water", "light_water", "light_water",
            "dark_coast", "light_coast", "light_coast", "light_coast",
            "light_ground", "light_ground",
        )
    else:
        return set()

    if compact:
        # Preserve the water shelf and two light-mud nodes, but avoid the
        # oversized beach created by the third repeated light-coast node.
        last_coast = len(shore_path) - 1 - shore_path[::-1].index("light_coast")
        shore_path = shore_path[:last_coast] + shore_path[last_coast + 1:]

    max_cost = (len(shore_path) - 1) * 14
    distances = _octile_distances(water_core, width, height, max_cost=max_cost)
    changed: set[tuple[int, int]] = set()
    forced: set[tuple[int, int]] = set()

    for (x, y), distance in distances.items():
        band = min(len(shore_path) - 1, (distance + 13) // 14)
        expected = shore_path[band]
        forced.add((x, y))
        if (x, y) not in user_locked and lattice[y][x] != expected:
            lattice[y][x] = expected
            changed.add((x, y))

    # Lock through light coast.  The light-ground ring may soften slightly while
    # legalizing the outer light/dark mud boundary, but the complete light-water
    # shelf and both coast bands must never collapse.
    light_coast_index = shore_path.index("light_coast")
    hard_cost = light_coast_index * 14
    shoreline_locked = user_locked | {
        coord for coord in forced if distances.get(coord, max_cost + 1) <= hard_cost
    }
    changed |= legalize_lattice(lattice, locked=shoreline_locked, passes=12)

    # Reassert the visual shoreline after legalizing any outer corner conflicts.
    for (x, y), distance in distances.items():
        band = min(len(shore_path) - 1, (distance + 13) // 14)
        expected = shore_path[band]
        if expected == "light_ground":
            continue
        if (x, y) not in user_locked and lattice[y][x] != expected:
            lattice[y][x] = expected
            changed.add((x, y))

    changed |= legalize_lattice(lattice, locked=shoreline_locked, passes=8)
    # The generated shoreline lock includes the dark-coast transition nodes.
    # Passing that full lock set made the cleanup unable to change the exact
    # nodes it was meant to thin. Preserve only genuine user locks here.
    changed |= _thin_solid_dark_coast(lattice, distances, user_locked)
    return changed


def invalid_lattice_tiles(lattice: list[list[str]]) -> list[tuple[int, int, tuple[str, str, str, str]]]:
    result = []
    if not lattice or not lattice[0]:
        return result
    for y in range(len(lattice) - 1):
        for x in range(len(lattice[0]) - 1):
            corners = (lattice[y][x], lattice[y][x + 1], lattice[y + 1][x], lattice[y + 1][x + 1])
            if not legal_corner_set(corners):
                result.append((x, y, corners))
    return result
