from __future__ import annotations

import random
from typing import Any


PROFILES = (
    "Competitive",
    "Balanced",
    "Wild",
    "Island War",
    "Land War",
    "Team Battle",
    "Riverlands",
    "Open Plains",
    "Forest Maze",
    "Mountain Pass",
    "Natural World",
    "Surprise Me",
)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def snap_resource_amount(value: int) -> int:
    return max(0, min(65535, (int(value) + 1250) // 2500)) * 2500


def randomized_generation_values(
    seed: int,
    profile: str = "Balanced",
    *,
    width: int = 128,
    height: int = 128,
    player_count: int | None = None,
) -> dict[str, Any]:
    """Return a coherent set of editable generator-control values.

    The old GUI randomized every field independently.  This helper instead
    chooses an archetype first, then derives correlated terrain, routing,
    resource, and quality settings from map size and player count.
    """
    rng = random.Random(int(seed))
    profile = (profile or "Balanced").strip()
    if profile == "Surprise Me":
        profile = rng.choice(PROFILES[:-1])

    area = max(16 * 16, int(width) * int(height))
    map_scale = max(0.55, min(2.0, (area / (128 * 128)) ** 0.5))
    if player_count is None:
        if profile == "Team Battle":
            player_count = rng.choice((4, 6, 8))
        elif profile in {"Island War", "Wild", "Riverlands", "Forest Maze", "Mountain Pass"}:
            player_count = rng.choice((2, 3, 4, 5, 6, 8))
        else:
            player_count = rng.choice((2, 3, 4, 6, 8))
    player_count = _clamp(player_count, 1, 8)

    values: dict[str, Any] = {
        "profile": profile,
        "players": player_count,
        "humans": 1 if player_count > 1 else 1,
        "base": "light_ground",
        "natural": True,
        "race": rng.choice(("Alternating", "Random", "All Human", "All Orc")),
        "starts": True,
        "replace_units": True,
        "starting_gold": rng.choice((1500, 2000, 2500)),
        "starting_lumber": rng.choice((500, 1000, 1500)),
        "starting_oil": 0,
        "gold_amount": rng.choice((50000, 60000, 75000, 100000)),
        "oil_amount": rng.choice((25000, 30000, 40000, 50000)),
        "oil_mode": "Deep water preferred",
        "oil_depth": rng.randint(2, 5),
        "oil_spacing": rng.randint(7, 14),
        "minimum_water_body": rng.randint(18, 36),
        "mine_distance": rng.randint(8, 11),
        "margin": _clamp(round(8 * map_scale + player_count / 2), 7, 24),
        "clear": _clamp(round(6 * map_scale), 5, 12),
        "path_width": _clamp(round(2 * map_scale), 1, 4),
        "forest_distance": _clamp(round(11 * map_scale), 9, 18),
        "river_count": 0,
        "river_width": _clamp(round(2 * map_scale), 1, 5),
        "river_meander": rng.randint(45, 80),
        "realism": rng.randint(76, 92),
        "cohesion": rng.randint(72, 90),
        "clearings": rng.randint(1, 4),
    }

    if profile == "Competitive":
        values.update(
            style="Asymmetric natural", asymmetry=rng.randint(45, 72), roughness=rng.randint(38, 62),
            water=rng.randint(5, 16), water_blob=rng.randint(8, 15),
            forest=rng.randint(25, 35), forest_blob=rng.randint(7, 12),
            start_forest=rng.randint(38, 52), mountains=rng.randint(2, 7), mountain_blob=rng.randint(5, 10),
            dark=rng.randint(3, 9), dark_blob=rng.randint(6, 11),
            layout=rng.choice(("Random balanced", "Asymmetric random", "Ring")),
            path_style=rng.choice(("Minimum network", "Winding network")), loops=rng.randint(0, 2),
            paths=True, guarantee=True, fairness="Competitive", quality=rng.randint(8, 12),
            base_style=rng.choice(("None", "Hall only", "Economy")), workers=rng.randint(0, 4), combat=rng.randint(0, 2),
            mines=1, neutral_mines=max(1, round(player_count * rng.uniform(0.6, 1.2))),
            variance=rng.randint(0, 10), oil=0, oil_body=1,
            critters=rng.randint(0, max(2, round(4 * map_scale))), landmarks=rng.randint(0, 2), ruins=rng.randint(0, 2),
            river_count=1 if rng.random() < 0.35 else 0,
        )
    elif profile == "Wild":
        values.update(
            style="Wild asymmetric", asymmetry=rng.randint(82, 100), roughness=rng.randint(75, 100),
            water=rng.randint(8, 42), water_blob=rng.randint(6, 24),
            forest=rng.randint(18, 46), forest_blob=rng.randint(5, 20),
            start_forest=rng.randint(20, 40), mountains=rng.randint(3, 18), mountain_blob=rng.randint(4, 16),
            dark=rng.randint(2, 18), dark_blob=rng.randint(4, 16),
            layout="Asymmetric random", path_style=rng.choice(("Winding network", "Center hub")), loops=rng.randint(1, 5),
            paths=rng.random() < 0.8, guarantee=rng.random() < 0.55, fairness="Wild", quality=rng.randint(2, 6),
            base_style=rng.choice(("None", "Hall only", "Economy", "Skirmish", "Full base", "Random")),
            workers=rng.randint(0, 8), combat=rng.randint(0, 7), mines=rng.choice((1, 1, 2)),
            neutral_mines=rng.randint(0, max(3, player_count * 2)), variance=rng.randint(15, 55),
            oil=rng.randint(0, 6),
            oil_body=rng.randint(1, 2),
            critters=rng.randint(0, max(8, round(24 * map_scale))), landmarks=rng.randint(1, 8), ruins=rng.randint(1, 9),
            river_count=rng.randint(0, 3),
            river_width=_clamp(round(rng.uniform(1.5, 4.5) * map_scale), 1, 7), river_meander=rng.randint(70, 100),
        )
    elif profile == "Island War":
        values.update(
            style="Asymmetric natural", asymmetry=rng.randint(60, 88), roughness=rng.randint(52, 78),
            water=rng.randint(36, 56), water_blob=rng.randint(12, 26),
            forest=rng.randint(14, 28), forest_blob=rng.randint(6, 13),
            start_forest=rng.randint(28, 42), mountains=rng.randint(1, 6), mountain_blob=rng.randint(5, 10),
            dark=rng.randint(2, 8), dark_blob=rng.randint(6, 12),
            layout=rng.choice(("Corners / edges", "Asymmetric random", "Ring")),
            path_style="Winding network", loops=rng.randint(0, 2), paths=False, guarantee=False,
            fairness="Balanced", quality=rng.randint(6, 10), base_style=rng.choice(("Hall only", "Economy", "Skirmish")),
            workers=rng.randint(2, 6), combat=rng.randint(0, 3), mines=1,
            neutral_mines=max(2, round(player_count * rng.uniform(0.6, 1.2))), variance=rng.randint(5, 25),
            oil=rng.randint(max(2, player_count // 2), max(4, player_count + 2)), oil_body=rng.randint(1, 2),
            critters=rng.randint(0, max(4, round(10 * map_scale))), landmarks=rng.randint(1, 5), ruins=rng.randint(0, 4),
            river_count=0,
        )
    elif profile == "Land War":
        values.update(
            style=rng.choice(("Balanced natural", "Asymmetric natural")), asymmetry=rng.randint(25, 70), roughness=rng.randint(35, 62),
            water=rng.randint(0, 7), water_blob=rng.randint(6, 13),
            forest=rng.randint(28, 42), forest_blob=rng.randint(7, 15),
            start_forest=rng.randint(40, 56), mountains=rng.randint(4, 12), mountain_blob=rng.randint(6, 13),
            dark=rng.randint(4, 13), dark_blob=rng.randint(6, 14),
            layout=rng.choice(("Random balanced", "Ring", "Corners / edges")),
            path_style=rng.choice(("Minimum network", "Winding network", "Center hub")), loops=rng.randint(0, 3),
            paths=True, guarantee=True, fairness=rng.choice(("Competitive", "Balanced")), quality=rng.randint(7, 12),
            base_style=rng.choice(("None", "Hall only", "Economy", "Skirmish")), workers=rng.randint(0, 5), combat=rng.randint(0, 4),
            mines=1, neutral_mines=max(1, round(player_count * rng.uniform(0.5, 1.4))), variance=rng.randint(0, 18),
            oil=0, oil_body=0, critters=rng.randint(0, max(4, round(12 * map_scale))), landmarks=rng.randint(0, 4), ruins=rng.randint(0, 5),
            river_count=rng.randint(0, 2), river_width=_clamp(round(rng.uniform(1.0, 2.6) * map_scale), 1, 4),
        )
    elif profile == "Team Battle":
        horizontal = rng.random() < 0.5
        values.update(
            style="Asymmetric natural", asymmetry=rng.randint(40, 68), roughness=rng.randint(38, 62),
            water=rng.randint(5, 18), water_blob=rng.randint(8, 16),
            forest=rng.randint(24, 36), forest_blob=rng.randint(7, 13),
            start_forest=rng.randint(40, 54), mountains=rng.randint(3, 9), mountain_blob=rng.randint(6, 11),
            dark=rng.randint(3, 10), dark_blob=rng.randint(6, 12),
            layout="Horizontal teams" if horizontal else "Vertical teams",
            path_style=rng.choice(("Minimum network", "Center hub")), loops=rng.randint(1, 3),
            paths=True, guarantee=True, fairness="Competitive", quality=rng.randint(8, 12),
            base_style=rng.choice(("Economy", "Skirmish", "Full base")), workers=rng.randint(2, 6), combat=rng.randint(2, 6),
            mines=1, neutral_mines=max(2, player_count // 2), variance=rng.randint(0, 12),
            oil=0, oil_body=1,
            critters=rng.randint(0, max(3, round(8 * map_scale))), landmarks=rng.randint(0, 3), ruins=rng.randint(0, 4),
            river_count=1 if rng.random() < 0.55 else 0,
        )
    elif profile == "Riverlands":
        values.update(
            style="Asymmetric natural", asymmetry=rng.randint(48, 78), roughness=rng.randint(48, 72),
            water=rng.randint(4, 13), water_blob=rng.randint(6, 12),
            forest=rng.randint(22, 34), forest_blob=rng.randint(6, 12),
            start_forest=rng.randint(36, 50), mountains=rng.randint(1, 7), mountain_blob=rng.randint(5, 10),
            dark=rng.randint(4, 12), dark_blob=rng.randint(5, 12),
            layout=rng.choice(("Random balanced", "Asymmetric random", "Corners / edges")),
            path_style="Winding network", loops=rng.randint(1, 4), paths=True, guarantee=True,
            fairness=rng.choice(("Competitive", "Balanced")), quality=rng.randint(7, 12),
            base_style=rng.choice(("Hall only", "Economy", "Skirmish")), workers=rng.randint(2, 6), combat=rng.randint(0, 4),
            mines=1, neutral_mines=max(2, round(player_count * rng.uniform(0.7, 1.4))), variance=rng.randint(0, 18),
            oil=rng.randint(0, 3), oil_body=1,
            critters=rng.randint(1, max(4, round(14 * map_scale))), landmarks=rng.randint(1, 5), ruins=rng.randint(0, 4),
            river_count=rng.randint(2, 5), river_width=_clamp(round(rng.uniform(1.2, 3.0) * map_scale), 1, 5),
            river_meander=rng.randint(72, 100),
        )
    elif profile == "Open Plains":
        values.update(
            style="Balanced natural", asymmetry=rng.randint(15, 48), roughness=rng.randint(18, 42),
            water=rng.randint(0, 8), water_blob=rng.randint(8, 14),
            forest=rng.randint(10, 22), forest_blob=rng.randint(6, 12),
            start_forest=rng.randint(32, 44), mountains=rng.randint(0, 4), mountain_blob=rng.randint(5, 9),
            dark=rng.randint(2, 9), dark_blob=rng.randint(8, 16),
            layout=rng.choice(("Ring", "Random balanced", "Corners / edges")),
            path_style=rng.choice(("Minimum network", "Center hub")), loops=rng.randint(0, 2), paths=True, guarantee=True,
            fairness="Competitive", quality=rng.randint(8, 12),
            base_style=rng.choice(("Economy", "Skirmish", "Full base")), workers=rng.randint(3, 7), combat=rng.randint(1, 5),
            mines=1, neutral_mines=max(2, round(player_count * rng.uniform(0.8, 1.6))), variance=rng.randint(0, 10),
            oil=0, oil_body=0,
            critters=rng.randint(0, max(3, round(8 * map_scale))), landmarks=rng.randint(0, 3), ruins=rng.randint(0, 3),
            river_count=1 if rng.random() < 0.2 else 0,
        )
    elif profile == "Forest Maze":
        values.update(
            style="Wild asymmetric", asymmetry=rng.randint(65, 92), roughness=rng.randint(68, 94),
            water=rng.randint(0, 10), water_blob=rng.randint(6, 12),
            forest=rng.randint(42, 60), forest_blob=rng.randint(5, 11),
            start_forest=rng.randint(42, 60), mountains=rng.randint(0, 5), mountain_blob=rng.randint(5, 9),
            dark=rng.randint(5, 16), dark_blob=rng.randint(5, 12),
            layout=rng.choice(("Asymmetric random", "Corners / edges", "Ring")),
            path_style="Winding network", loops=rng.randint(2, 6), paths=True, guarantee=True,
            fairness="Balanced", quality=rng.randint(6, 10),
            base_style=rng.choice(("Hall only", "Economy", "Skirmish")), workers=rng.randint(2, 6), combat=rng.randint(0, 4),
            mines=1, neutral_mines=max(2, round(player_count * rng.uniform(0.7, 1.4))), variance=rng.randint(5, 22),
            oil=0, oil_body=0,
            critters=rng.randint(2, max(8, round(22 * map_scale))), landmarks=rng.randint(1, 5), ruins=rng.randint(1, 7),
            river_count=rng.randint(0, 1), river_width=1,
        )
    elif profile == "Mountain Pass":
        values.update(
            style="Asymmetric natural", asymmetry=rng.randint(48, 82), roughness=rng.randint(58, 86),
            water=rng.randint(0, 8), water_blob=rng.randint(6, 12),
            forest=rng.randint(18, 30), forest_blob=rng.randint(6, 12),
            start_forest=rng.randint(36, 50), mountains=rng.randint(16, 28), mountain_blob=rng.randint(7, 16),
            dark=rng.randint(5, 16), dark_blob=rng.randint(6, 14),
            layout=rng.choice(("Horizontal teams", "Vertical teams", "Corners / edges", "Asymmetric random")),
            path_style=rng.choice(("Minimum network", "Winding network")), loops=rng.randint(0, 2), paths=True, guarantee=True,
            fairness=rng.choice(("Competitive", "Balanced")), quality=rng.randint(8, 12),
            base_style=rng.choice(("Economy", "Skirmish", "Full base")), workers=rng.randint(2, 6), combat=rng.randint(1, 5),
            mines=1, neutral_mines=max(2, round(player_count * rng.uniform(0.7, 1.3))), variance=rng.randint(0, 16),
            oil=0, oil_body=0,
            critters=rng.randint(0, max(4, round(10 * map_scale))), landmarks=rng.randint(1, 4), ruins=rng.randint(1, 5),
            river_count=0,
        )
    elif profile == "Natural World":
        values.update(
            style="Asymmetric natural", asymmetry=rng.randint(58, 82), roughness=rng.randint(52, 76),
            water=rng.randint(12, 24), water_blob=rng.randint(10, 18),
            forest=rng.randint(30, 42), forest_blob=rng.randint(9, 16),
            start_forest=rng.randint(40, 56), mountains=rng.randint(6, 14), mountain_blob=rng.randint(8, 15),
            dark=rng.randint(8, 16), dark_blob=rng.randint(8, 16),
            layout=rng.choice(("Asymmetric random", "Random balanced", "Corners / edges")),
            path_style="Winding network", loops=rng.randint(1, 3), paths=True, guarantee=True,
            fairness="Balanced", quality=rng.randint(9, 12),
            base_style=rng.choice(("Hall only", "Economy", "Skirmish")), workers=rng.randint(2, 5), combat=rng.randint(0, 3),
            mines=1, neutral_mines=max(2, round(player_count * rng.uniform(0.8, 1.4))), variance=rng.randint(5, 18),
            oil=rng.randint(0, 3), oil_body=1,
            critters=rng.randint(max(1, round(4 * map_scale)), max(4, round(14 * map_scale))),
            landmarks=rng.randint(2, 6), ruins=rng.randint(1, 5),
            river_count=rng.randint(1, 3), river_width=_clamp(round(rng.uniform(1.4, 2.8) * map_scale), 1, 5),
            river_meander=rng.randint(72, 96), realism=rng.randint(90, 100), cohesion=rng.randint(86, 98),
            clearings=rng.randint(3, 6),
        )
    else:  # Balanced
        values.update(
            style=rng.choice(("Balanced natural", "Asymmetric natural")), asymmetry=rng.randint(35, 78), roughness=rng.randint(42, 72),
            water=rng.randint(7, 25), water_blob=rng.randint(8, 18),
            forest=rng.randint(23, 38), forest_blob=rng.randint(6, 15),
            start_forest=rng.randint(34, 50), mountains=rng.randint(2, 11), mountain_blob=rng.randint(5, 13),
            dark=rng.randint(3, 13), dark_blob=rng.randint(5, 14),
            layout=rng.choice(("Random balanced", "Asymmetric random", "Ring", "Corners / edges")),
            path_style=rng.choice(("Winding network", "Minimum network", "Center hub")), loops=rng.randint(0, 3),
            paths=True, guarantee=True, fairness="Balanced", quality=rng.randint(5, 10),
            base_style=rng.choice(("None", "Hall only", "Economy", "Skirmish", "Random")), workers=rng.randint(0, 6), combat=rng.randint(0, 4),
            mines=1, neutral_mines=max(1, round(player_count * rng.uniform(0.5, 1.5))), variance=rng.randint(0, 25),
            oil=rng.randint(0, 4),
            oil_body=1,
            critters=rng.randint(0, max(4, round(16 * map_scale))), landmarks=rng.randint(0, 5), ruins=rng.randint(0, 6),
            river_count=rng.randint(0, 2),
        )

    # Apply water-dependent settings after the profile dictionary exists.
    if values["water"] < 10:
        values["oil_body"] = 0
        if profile in {"Competitive", "Team Battle"}:
            values["river_count"] = 0
    if values["water"] < 16 and profile in {"Wild", "Balanced"}:
        values["oil"] = 0
    if values["water"] >= 35 and profile == "Wild":
        values["river_count"] = min(values["river_count"], 1)
    if values["water"] >= 28 and profile == "Balanced":
        values["river_count"] = 0

    # Keep total blocking terrain sane for the selected archetype.  Rivers are
    # separate and intentionally not counted as a full-map percentage here.
    blocked = values["water"] + values["forest"] + values["mountains"]
    limit = 88 if profile in {"Wild", "Forest Maze"} else 74 if profile == "Island War" else 72 if profile == "Mountain Pass" else 66
    if blocked > limit:
        overflow = blocked - limit
        forest_cut = min(overflow, max(0, values["forest"] - 12))
        values["forest"] -= forest_cut
        overflow -= forest_cut
        if overflow:
            values["water"] = max(0, values["water"] - overflow)

    if values["water"] < 8:
        values["oil"] = 0
        values["oil_body"] = 0
    if values["water"] >= 38:
        values["paths"] = False if profile == "Island War" else values["paths"]
    values["neutral_mines"] = _clamp(values["neutral_mines"], 0, 64)
    values["river_count"] = _clamp(values.get("river_count", 0), 0, 6)
    values["river_width"] = _clamp(values.get("river_width", 2), 1, 8)
    values["river_meander"] = _clamp(values.get("river_meander", 65), 0, 100)
    return values


def mutate_generation_values(
    current: dict[str, object],
    seed: int,
    profile: str,
    *,
    width: int = 128,
    height: int = 128,
    intensity: int = 25,
    category: str = "all",
) -> dict[str, object]:
    """Evolve existing generator settings toward a coherent randomized profile.

    Unlike a full reroll, mutation preserves the personality of the current map.
    Numeric values move only part of the way toward a fresh coherent target and
    categorical values change with a probability based on ``intensity``.
    """
    rng = random.Random(int(seed))
    strength = max(0.0, min(1.0, int(intensity) / 100.0))
    players = current.get("players")
    try:
        player_count = max(1, min(8, int(players))) if players is not None else None
    except Exception:
        player_count = None
    target = randomized_generation_values(
        int(seed) ^ 0x5A17C9E3,
        profile,
        width=width,
        height=height,
        player_count=player_count,
    )
    result = dict(current)
    terrain_keys = {
        "base", "natural", "style", "asymmetry", "roughness", "water", "water_blob",
        "forest", "forest_blob", "start_forest", "forest_distance", "mountains",
        "mountain_blob", "dark", "dark_blob", "river_count", "river_width", "river_meander",
        "realism", "cohesion", "clearings",
    }
    start_keys = {
        "players", "humans", "layout", "margin", "clear", "paths", "path_width",
        "path_style", "loops", "guarantee", "fairness", "quality", "race", "starts",
        "base_style", "workers", "combat",
    }
    resource_keys = {
        "mines", "neutral_mines", "gold_amount", "mine_distance", "oil", "oil_body",
        "minimum_water_body", "oil_amount", "oil_mode", "oil_depth", "oil_spacing",
        "critters", "variance", "landmarks", "ruins", "starting_gold", "starting_lumber",
        "starting_oil", "replace_units",
    }
    allowed = terrain_keys | start_keys | resource_keys
    if category == "terrain":
        allowed = terrain_keys
    elif category == "starts":
        allowed = start_keys
    elif category == "resources":
        allowed = resource_keys

    for key in sorted(allowed):
        if key not in target:
            continue
        old = current.get(key, target[key])
        new = target[key]
        if isinstance(new, bool):
            if rng.random() < strength * 0.75:
                result[key] = new
        elif isinstance(new, (int, float)) and not isinstance(new, bool):
            try:
                old_num = float(old)
            except Exception:
                old_num = float(new)
            jitter = rng.uniform(0.75, 1.25)
            blended = old_num + (float(new) - old_num) * strength * jitter
            result[key] = int(round(blended)) if isinstance(new, int) else blended
        else:
            if rng.random() < strength:
                result[key] = new

    # Re-run the important coherence constraints after blending.
    result["players"] = _clamp(int(result.get("players", target["players"])), 1, 8)
    result["humans"] = _clamp(int(result.get("humans", 1)), 0, result["players"])
    result["water"] = _clamp(int(result.get("water", 0)), 0, 70)
    result["forest"] = _clamp(int(result.get("forest", 0)), 0, 70)
    result["mountains"] = _clamp(int(result.get("mountains", 0)), 0, 35)
    blocked = result["water"] + result["forest"] + result["mountains"]
    limit = 88 if profile == "Wild" else 74 if profile == "Island War" else 68
    if blocked > limit:
        overflow = blocked - limit
        cut = min(overflow, max(0, result["forest"] - 10))
        result["forest"] -= cut
        overflow -= cut
        if overflow:
            result["water"] = max(0, result["water"] - overflow)
    result["river_count"] = _clamp(int(result.get("river_count", 0)), 0, 6)
    result["river_width"] = _clamp(int(result.get("river_width", 2)), 1, 8)
    result["river_meander"] = _clamp(int(result.get("river_meander", 65)), 0, 100)
    result["realism"] = _clamp(int(result.get("realism", 85)), 0, 100)
    result["cohesion"] = _clamp(int(result.get("cohesion", 82)), 0, 100)
    result["clearings"] = _clamp(int(result.get("clearings", 3)), 0, 24)
    if result["water"] < 8:
        result["oil"] = 0
        result["oil_body"] = 0
    for key in ("gold_amount", "oil_amount"):
        if key in allowed:
            result[key] = snap_resource_amount(result.get(key, target[key]))
    result["profile"] = profile
    result["mutation_intensity"] = int(round(strength * 100))
    return result
