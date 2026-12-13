from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import math
import os
import re
from pathlib import Path
import struct
from typing import Iterable, Optional

try:
    from PIL import Image, ImageStat
except ImportError:  # pragma: no cover
    Image = None


ERA_NAMES = {
    0: "Forest",
    1: "Winter",
    2: "Wasteland",
    3: "Swamp",
}

# Names used by Battle.net Edition / Remastered game data.
# Wasteland is stored under the historical internal folder name "Swamp";
# expansion swamp is stored under "XSwamp".
LOOSE_TILESET_CANDIDATES = {
    0: (("Forest", "forest"),),
    1: (("Iceland", "iceland"), ("Winter", "winter")),
    2: (("Swamp", "swamp"), ("Wasteland", "wasteland")),
    3: (("XSwamp", "xswamp"), ("Swamp", "swamp")),
}


# Warcraft II Remastered HD TexturePacker atlases. HD frames follow the
# packed order of real VX4 records; CV4 selects a classic megatile index.
HD_TILESET_CANDIDATES = {
    0: ("bgs_Forest", "forest"),
    1: ("bgs_Ice", "iceland"),
    2: ("bgs_Swamp", "swamp"),
    3: ("bgs_XSwamp", "xswamp"),
}

# Remastered ships a metadata-only classic terrain atlas beside the HD art.
# Its JSON contains every logical CV4 tile and aliases duplicate images to the
# same packed rectangle.  PUD Studio reads only this JSON to recover the exact
# HD frame order; the classic PNG is never opened or displayed.
HD_CLASSIC_METADATA_CANDIDATES = {
    0: "classic_forest",
    1: "classic_ice",
    2: "classic_swamp",
    3: "classic_xswamp",
}

MATERIAL_LABELS = {
    "light_water": "Light Water",
    "dark_water": "Dark Water",
    "light_coast": "Light Coast",
    "dark_coast": "Dark Coast",
    "light_ground": "Light Ground",
    "dark_ground": "Dark Ground",
    "forest": "Forest",
    "mountains": "Mountains",
    "human_wall": "Human Wall",
    "orc_wall": "Orc Wall",
}

SOLID_GROUPS = {
    "light_water": 0x1,
    "dark_water": 0x2,
    "light_coast": 0x3,
    "dark_coast": 0x4,
    "light_ground": 0x5,
    "dark_ground": 0x6,
    "forest": 0x7,
    "mountains": 0x8,
    "human_wall": 0x9,
    "orc_wall": 0xA,
}
GROUP_TO_MATERIAL = {value: key for key, value in SOLID_GROUPS.items()}

# Transition high-byte groups documented by the PUD tile format.
TRANSITION_PAIRS = {
    0x1: ("dark_water", "light_water"),
    0x2: ("light_water", "dark_coast"),
    0x3: ("dark_coast", "light_coast"),
    0x4: ("mountains", "light_coast"),
    0x5: ("light_coast", "light_ground"),
    0x6: ("dark_ground", "light_ground"),
    0x7: ("forest", "light_ground"),
}
PAIR_TO_TRANSITION = {frozenset(pair): group for group, pair in TRANSITION_PAIRS.items()}

# Corner bit order: TL=8, TR=4, BL=2, BR=1.
# The shape nibble comes from Appendix D of the PUD specification.
SHAPE_TO_MASK = {
    0x0: 0b1000,
    0xD: 0b0111,
    0x1: 0b0100,
    0xC: 0b1011,
    0x2: 0b1100,
    0xB: 0b0011,
    0x3: 0b0010,
    0xA: 0b1101,
    0x4: 0b1010,
    0x9: 0b0101,
    0x7: 0b0001,
    0x6: 0b1110,
    0x8: 0b1001,
    0x5: 0b0110,
}
MASK_TO_SHAPE = {mask: shape for shape, mask in SHAPE_TO_MASK.items()}

CATEGORY_LABELS = {
    "used": "Used by Current Map",
    "all": "All Decodable Game Tiles",
    "solid": "All Solid Terrain",
    "boundary": "All Terrain Boundaries",
    "walls": "Walls",
}
for material, label in MATERIAL_LABELS.items():
    CATEGORY_LABELS[f"material:{material}"] = f"Solid: {label}"
for group, pair in TRANSITION_PAIRS.items():
    CATEGORY_LABELS[f"transition:{group}"] = (
        f"Boundary: {MATERIAL_LABELS[pair[0]]} / {MATERIAL_LABELS[pair[1]]}"
    )


class GameAssetError(RuntimeError):
    pass


@dataclass(frozen=True)
class AssetSourceReport:
    root: Path
    mode: str
    available_eras: tuple[int, ...]
    details: tuple[str, ...]

    def text(self) -> str:
        eras = ", ".join(ERA_NAMES[e] for e in self.available_eras) or "none"
        lines = [
            f"Game asset root: {self.root}",
            f"Mode: {self.mode}",
            f"Available tilesets: {eras}",
            "",
        ]
        lines.extend(self.details)
        return "\n".join(lines)


class GameAssetManager:
    """Load terrain using the documented Warcraft II transition order.

    For modified artwork, pass ``detect_transition_inversion=True`` to
    estimate the transition order from the tile images.
    """

    def __init__(
        self,
        settings_path: Optional[Path] = None,
        *,
        detect_transition_inversion: bool = False,
    ):
        if settings_path is None:
            settings_path = Path.home() / ".pudstudio" / "settings.json"
        self.settings_path = settings_path
        self._detect_transition_inversion = detect_transition_inversion
        self.root: Optional[Path] = None
        self._report: Optional[AssetSourceReport] = None
        self._cache: dict[int, GameTileset] = {}
        self._index_root: Optional[Path] = None
        self._index_cache: dict[str, Path] = {}
        self.load_settings()

    def load_settings(self) -> None:
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
            root = raw.get("game_asset_root")
            if root:
                candidate = Path(root)
                if candidate.exists():
                    self.root = candidate
        except Exception:
            pass

    def save_settings(self) -> None:
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"game_asset_root": str(self.root) if self.root else None}
        self.settings_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def configure(self, root: str | Path) -> AssetSourceReport:
        candidate = Path(root).expanduser().resolve()
        if candidate.is_file():
            candidate = candidate.parent
        if not candidate.exists():
            raise GameAssetError(f"Game asset path does not exist: {candidate}")
        report = self.scan(candidate)
        if not report.available_eras:
            raise GameAssetError(report.text())
        self.root = candidate
        self._report = report
        self._cache.clear()
        self._index_root = candidate
        self._index_cache = self._casefold_index(candidate)
        self.save_settings()
        return report

    def clear(self) -> None:
        self.root = None
        self._report = None
        self._cache.clear()
        self._index_root = None
        self._index_cache.clear()
        self.save_settings()

    @property
    def report(self) -> Optional[AssetSourceReport]:
        if self._report is None and self.root:
            try:
                self._report = self.scan(self.root)
            except Exception:
                return None
        return self._report

    def auto_detect_candidates(self) -> list[Path]:
        candidates: list[Path] = []
        env = os.environ
        for key in ("WARCRAFT2_HOME", "WAR2_HOME", "GOG_GAMES"):
            value = env.get(key)
            if value:
                candidates.append(Path(value))

        if os.name == "nt":
            for base in (
                env.get("ProgramFiles"),
                env.get("ProgramFiles(x86)"),
                env.get("PROGRAMDATA"),
                env.get("USERPROFILE"),
            ):
                if not base:
                    continue
                root = Path(base)
                candidates.extend((
                    root / "Warcraft II",
                    root / "Warcraft II BNE",
                    root / "Warcraft II Remastered",
                    root / "Warcraft II Remastered" / "x86",
                    root / "GOG Galaxy" / "Games" / "Warcraft II BNE",
                    root / "Battle.net" / "Warcraft II",
                ))

        cwd = Path.cwd()
        candidates.extend((cwd, cwd.parent))
        unique: list[Path] = []
        seen = set()
        for candidate in candidates:
            try:
                resolved = candidate.expanduser().resolve()
            except Exception:
                continue
            if resolved in seen or not resolved.exists():
                continue
            seen.add(resolved)
            unique.append(resolved)
        return unique

    def auto_detect(self) -> Optional[AssetSourceReport]:
        best: Optional[AssetSourceReport] = None
        for candidate in self.auto_detect_candidates():
            try:
                report = self.scan(candidate)
            except Exception:
                continue
            if best is None or len(report.available_eras) > len(best.available_eras):
                best = report
            if len(report.available_eras) == 4:
                break
        if best and best.available_eras:
            self.root = best.root
            self._report = best
            self._cache.clear()
            self.save_settings()
            return best
        return None

    @staticmethod
    def _casefold_index(root: Path) -> dict[str, Path]:
        """Index only Warcraft art directories when a full x86 root is selected."""
        index: dict[str, Path] = {}
        root = Path(root).resolve()
        focused = (
            root / "Data" / "Art" / "bgs",
            root / "Data" / "Art" / "hd" / "bgs",
            root / "Data" / "Art" / "hd" / "classic",
            root / "Art" / "bgs",
            root / "Art" / "hd" / "bgs",
            root / "Art" / "hd" / "classic",
            root / "hd" / "bgs",
            root / "hd" / "classic",
            root / "bgs",
            root / "classic",
        )
        scan_roots = []
        seen = set()
        for candidate in focused:
            if candidate.exists() and candidate.is_dir():
                resolved = candidate.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    scan_roots.append(resolved)
        # Extracted asset packs can be selected at the bgs folder itself or at
        # an arbitrary parent. Only fall back to a recursive root scan when no
        # standard Warcraft layout was found.
        if not scan_roots:
            scan_roots = [root]
        try:
            for scan_root in scan_roots:
                for path in scan_root.rglob("*"):
                    if not path.is_file():
                        continue
                    try:
                        relative = str(path.relative_to(root)).replace("/", "\\").casefold()
                        index[relative] = path
                    except ValueError:
                        pass
                    index[path.name.casefold()] = path
        except (OSError, PermissionError):
            pass
        return index

    @staticmethod
    def _classic_paths(index: dict[str, Path], era: int) -> Optional[tuple[Path, Path, Path, Path]]:
        for folder, stem in LOOSE_TILESET_CANDIDATES[int(era)]:
            paths: list[Optional[Path]] = []
            for ext in ("ppl", "vx4", "vr4", "cv4"):
                keys = (
                    f"data\\art\\bgs\\{folder}\\{stem}.{ext}".casefold(),
                    f"art\\bgs\\{folder}\\{stem}.{ext}".casefold(),
                    f"bgs\\{folder}\\{stem}.{ext}".casefold(),
                )
                found = next((index.get(key) for key in keys if index.get(key)), None)
                paths.append(found or index.get(f"{stem}.{ext}".casefold()))
            if all(paths):
                return tuple(paths)  # type: ignore[return-value]
        return None

    @staticmethod
    def _hd_paths(index: dict[str, Path], era: int) -> Optional[tuple[Path, Path]]:
        stem, _prefix = HD_TILESET_CANDIDATES[int(era)]
        json_path = index.get(f"{stem}.json".casefold())
        png_path = index.get(f"{stem}.png".casefold())
        if json_path and png_path:
            return json_path, png_path
        return None

    @staticmethod
    def _classic_atlas_metadata_path(index: dict[str, Path], era: int) -> Optional[Path]:
        stem = HD_CLASSIC_METADATA_CANDIDATES[int(era)]
        keys = (
            f"data\\art\\hd\\classic\\{stem}.json".casefold(),
            f"art\\hd\\classic\\{stem}.json".casefold(),
            f"hd\\classic\\{stem}.json".casefold(),
            f"classic\\{stem}.json".casefold(),
        )
        return next((index.get(key) for key in keys if index.get(key)), None) or index.get(
            f"{stem}.json".casefold()
        )

    def scan(self, root: str | Path) -> AssetSourceReport:
        root = Path(root).expanduser().resolve()
        details: list[str] = []
        available: list[int] = []
        index = self._casefold_index(root)
        hd_count = 0
        classic_count = 0

        for era in sorted(ERA_NAMES):
            classic = self._classic_paths(index, era)
            hd = self._hd_paths(index, era)
            classic_metadata = self._classic_atlas_metadata_path(index, era)
            # Render Remastered HD art only. Classic files are lookup tables for
            # translating PUD MTXM/CV4 values; their pixels are never displayed.
            if hd and classic:
                available.append(era)
            if hd:
                hd_count += 1
            if classic:
                classic_count += 1
            if hd and classic:
                exact = (
                    f"; optional metadata {classic_metadata.name} found"
                    if classic_metadata else
                    "; optional classic-atlas metadata not present"
                )
                details.append(
                    f"{ERA_NAMES[era]}: Remastered HD {hd[1].name} + {hd[0].name}; "
                    f"CV4/VX4 lookup tables available{exact}"
                )
            elif hd:
                details.append(
                    f"{ERA_NAMES[era]}: HD atlas found, but CV4/VX4 lookup tables are missing"
                )
            elif classic:
                details.append(
                    f"{ERA_NAMES[era]}: lookup tables found, but the Remastered HD atlas is missing"
                )
            else:
                details.append(f"{ERA_NAMES[era]}: no supported Remastered HD terrain art found")

        if available:
            mode = f"Warcraft II Remastered HD only ({len(available)}/4 verified tilesets)"
        elif hd_count:
            mode = "Remastered HD terrain found, but no tileset has a complete CV4/VX4 mapping"
        elif classic_count:
            mode = "Classic lookup data found, but Remastered HD terrain is missing"
        else:
            mode = "No supported Warcraft II Remastered HD terrain files"
        details.extend((
            "",
            "For Remastered HD, select the Warcraft II Remastered folder, its x86 folder, "
            "Data\\Art, Data\\Art\\hd, or an extracted folder containing bgs_*.png/json.",
            "Retail Remastered terrain order is verified from CV4/VX4/VR4 lookup data: "
            "the sixteen blank reserved VX4 records are omitted before numbered HD frames. "
            "classic_*.png files are never opened or displayed.",
        ))
        return AssetSourceReport(root, mode, tuple(sorted(available)), tuple(details))

    def load_tileset(self, era: int) -> "GameTileset":
        era = int(era)
        if era in self._cache:
            return self._cache[era]
        if self.root is None:
            raise GameAssetError("No Warcraft II game asset folder is configured.")

        report = self.report or self.scan(self.root)
        if era not in report.available_eras:
            raise GameAssetError(
                f"{ERA_NAMES.get(era, era)} tileset is unavailable.\n\n{report.text()}"
            )

        if self._index_root == self.root and self._index_cache:
            index = self._index_cache
        else:
            index = self._casefold_index(self.root)
            self._index_root = self.root
            self._index_cache = index
        classic = self._classic_paths(index, era)
        hd = self._hd_paths(index, era)
        classic_metadata = self._classic_atlas_metadata_path(index, era)
        if not hd:
            raise GameAssetError(
                f"{ERA_NAMES.get(era, era)} Remastered HD terrain is missing. "
                "PUD Studio no longer renders classic terrain graphics."
            )
        if not classic:
            raise GameAssetError(
                "Remastered HD terrain was found, but its matching classic CV4/VX4 "
                "lookup files were not found. Select the full Warcraft II Remastered "
                "x86 folder. Classic files are used only for tile-ID translation; "
                "their graphics are never rendered."
            )

        json_path, png_path = hd
        ppl, vx4, vr4, cv4 = classic
        try:
            tileset = RemasteredHDTileset(
                era=era,
                atlas_json=json_path,
                atlas_png=png_path,
                cv4=cv4.read_bytes(),
                vx4=vx4.read_bytes(),
                vr4=vr4.read_bytes(),
                palette_bytes=ppl.read_bytes(),
                classic_atlas_json=classic_metadata,
                source_description=(
                    f"{png_path}, {json_path}, mapped through {cv4}"
                    + (f" and metadata {classic_metadata}" if classic_metadata else "")
                ),
                detect_transition_inversion=self._detect_transition_inversion,
            )
        except GameAssetError as hd_error:
            raise GameAssetError(
                f"Remastered HD terrain validation failed for "
                f"{ERA_NAMES.get(era, era)}: {hd_error}. "
                "Classic graphics were not loaded."
            ) from hd_error

        self._cache[era] = tileset
        return tileset


class GameTileset:
    tile_size = 32

    def __init__(
        self,
        era: int,
        palette_bytes: bytes,
        vx4: bytes,
        vr4: bytes,
        cv4: bytes,
        source_description: str,
        *,
        detect_transition_inversion: bool = False,
    ):
        if Image is None:
            raise GameAssetError("Pillow is required for game tile decoding.")
        if len(palette_bytes) != 768:
            raise GameAssetError(
                f"Palette must be 768 bytes; found {len(palette_bytes)}."
            )
        self.era = era
        self.source_description = source_description
        self.palette = [
            (
                min(255, palette_bytes[i * 3] << 2),
                min(255, palette_bytes[i * 3 + 1] << 2),
                min(255, palette_bytes[i * 3 + 2] << 2),
            )
            for i in range(256)
        ]
        self.vx4 = vx4
        self.vr4 = vr4
        self.cv4 = cv4
        self._detect_transition_inversion = detect_transition_inversion
        self._cache: dict[tuple[int, int], Image.Image] = {}
        self._available: Optional[list[int]] = None
        self._valid_sets: dict[str, list[int]] = {}
        self._transition_inverted_cache: dict[int, bool] = {}

    def _cv4_megatile(self, tile_id: int) -> Optional[int]:
        offset = ((tile_id >> 4) * 42) + ((tile_id & 0x0F) * 2)
        if offset + 2 > len(self.cv4):
            return None
        value = struct.unpack_from("<H", self.cv4, offset)[0]
        vx4_offset = value * 32
        if vx4_offset + 32 > len(self.vx4):
            return None
        return value

    def can_decode(self, tile_id: int) -> bool:
        return self._cv4_megatile(tile_id) is not None

    def decode_tile(self, tile_id: int) -> Image.Image:
        megatile = self._cv4_megatile(tile_id)
        if megatile is None:
            return self._missing_tile(tile_id, 32)

        vx4_offset = megatile * 32
        image = Image.new("RGB", (32, 32), (0, 0, 0))
        pixels = image.load()

        for cell in range(16):
            descriptor = struct.unpack_from("<H", self.vx4, vx4_offset + cell * 2)[0]
            flip_x = bool(descriptor & 0x2)
            flip_y = bool(descriptor & 0x1)
            minitile_offset = (descriptor & 0xFFFC) * 16
            if minitile_offset + 64 > len(self.vr4):
                continue

            cell_x = (cell % 4) * 8
            cell_y = (cell // 4) * 8
            for y in range(8):
                source_y = 7 - y if flip_y else y
                for x in range(8):
                    source_x = 7 - x if flip_x else x
                    palette_index = self.vr4[minitile_offset + source_y * 8 + source_x]
                    pixels[cell_x + x, cell_y + y] = self.palette[palette_index]
        return image

    def tile(self, tile_id: int, output_size: int = 32) -> Image.Image:
        key = (int(tile_id), int(output_size))
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        image = self.decode_tile(tile_id)
        if output_size != 32:
            image = image.resize((output_size, output_size), Image.Resampling.NEAREST)
        self._cache[key] = image
        return image

    @staticmethod
    def _missing_tile(tile_id: int, size: int) -> Image.Image:
        image = Image.new("RGB", (size, size), (64, 20, 64))
        try:
            from PIL import ImageDraw
            draw = ImageDraw.Draw(image)
            draw.line((0, 0, size - 1, size - 1), fill=(255, 0, 255), width=max(1, size // 16))
            draw.line((size - 1, 0, 0, size - 1), fill=(255, 0, 255), width=max(1, size // 16))
            draw.text((1, max(0, size - 10)), f"{tile_id:03X}", fill=(255, 255, 255))
        except Exception:
            pass
        return image

    def available_tile_ids(self) -> list[int]:
        if self._available is not None:
            return list(self._available)
        result = []
        for tile_id in range(0x10, 0x9E0):
            if self.can_decode(tile_id):
                result.append(tile_id)
        self._available = result
        return list(result)

    def tile_category(self, tile_id: int) -> str:
        if 0x10 <= tile_id <= 0xCF:
            group = tile_id >> 4
            material = GROUP_TO_MATERIAL.get(group)
            if material:
                return f"material:{material}"
            return "solid"
        group = tile_id >> 8
        if group in TRANSITION_PAIRS:
            return f"transition:{group}"
        if group in (8, 9):
            return "walls"
        return "all"

    def tiles_for_category(self, category: str, used: Optional[Iterable[int]] = None) -> list[int]:
        if category == "used":
            return sorted(set(int(value) for value in (used or [])))
        if category == "all":
            return self.available_tile_ids()
        if category == "solid":
            return [tile for tile in self.available_tile_ids() if 0x10 <= tile <= 0xCF]
        if category == "boundary":
            return [tile for tile in self.available_tile_ids() if (tile >> 8) in TRANSITION_PAIRS]
        if category == "walls":
            return [tile for tile in self.available_tile_ids() if (tile >> 8) in (8, 9) or (tile >> 4) in (9, 0xA, 0xB, 0xC)]
        if category.startswith("material:"):
            material = category.split(":", 1)[1]
            return self.solid_variants(material)
        if category.startswith("transition:"):
            group = int(category.split(":", 1)[1])
            return [tile for tile in self.available_tile_ids() if tile >> 8 == group]
        return self.available_tile_ids()

    def solid_variants(self, material: str) -> list[int]:
        if material in self._valid_sets:
            return list(self._valid_sets[material])
        group = SOLID_GROUPS.get(material)
        if group is None:
            return []
        candidates = [group * 0x10 + variant for variant in range(16)]
        valid = [tile for tile in candidates if self.can_decode(tile)]
        self._valid_sets[material] = valid or candidates
        return list(self._valid_sets[material])

    @staticmethod
    def material_from_tile_id(tile_id: int) -> Optional[str]:
        if 0x10 <= tile_id <= 0xCF:
            return GROUP_TO_MATERIAL.get(tile_id >> 4)
        return None

    @classmethod
    def known_tile_corner_materials(
        cls, tile_id: int, *, invert_transition: bool = False,
    ) -> tuple[str, str, str, str] | None:
        """Decode documented PUD tile corners without needing tile images."""
        solid = cls.material_from_tile_id(tile_id)
        if solid:
            return (solid, solid, solid, solid)

        group = tile_id >> 8
        pair = TRANSITION_PAIRS.get(group)
        shape = (tile_id >> 4) & 0xF
        mask = SHAPE_TO_MASK.get(shape)
        if pair and mask is not None:
            if invert_transition:
                mask ^= 0xF
            result = []
            for bit in (8, 4, 2, 1):
                result.append(pair[0] if mask & bit else pair[1])
            return tuple(result)  # type: ignore[return-value]

        if group in (8, 9):
            wall = "human_wall" if group == 8 else "orc_wall"
            return (wall, wall, wall, wall)
        return None

    def tile_corner_materials(self, tile_id: int) -> tuple[str, str, str, str]:
        group = tile_id >> 8
        shape = (tile_id >> 4) & 0xF
        invert = group in TRANSITION_PAIRS and shape in SHAPE_TO_MASK and self.transition_is_inverted(group)
        return self.known_tile_corner_materials(tile_id, invert_transition=invert) or ("light_ground",) * 4

    @staticmethod
    def dominant_material(corners: Iterable[str]) -> str:
        counts = Counter(corners)
        return counts.most_common(1)[0][0] if counts else "light_ground"

    @staticmethod
    def _patch_mean(image: Image.Image, box: tuple[int, int, int, int]) -> tuple[float, float, float]:
        red, green, blue, *_ = ImageStat.Stat(image.crop(box)).mean
        return red, green, blue

    @staticmethod
    def _color_distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
        return sum((a[channel] - b[channel]) ** 2 for channel in range(3))

    def transition_is_inverted(self, group: int) -> bool:
        """Estimate custom transition order when explicitly enabled."""
        # All four stock tilesets follow the PUD shape masks. Their textures
        # can be visually closer to a neighboring material and fool calibration.
        if not getattr(self, "_detect_transition_inversion", False):
            return False
        cache = getattr(self, "_transition_inverted_cache", None)
        if cache is None:
            cache = {}
            self._transition_inverted_cache = cache
        if group in cache:
            return cache[group]
        pair = TRANSITION_PAIRS.get(group)
        if pair is None:
            return False
        if not all(hasattr(self, name) for name in ("cv4", "vx4", "vr4", "palette")):
            cache[group] = False
            return False
        first, second = pair
        first_tile = SOLID_GROUPS[first] << 4
        second_tile = SOLID_GROUPS[second] << 4
        shape_a = group << 8
        shape_b = (group << 8) | (0xD << 4)
        if not all(self.can_decode(tile) for tile in (first_tile, second_tile, shape_a, shape_b)):
            cache[group] = False
            return False
        first_mean = self._patch_mean(self.decode_tile(first_tile), (8, 8, 24, 24))
        second_mean = self._patch_mean(self.decode_tile(second_tile), (8, 8, 24, 24))
        tile_a = self.decode_tile(shape_a)
        tile_b = self.decode_tile(shape_b)
        # Shape 0 is documented as upper-left filled; shape D is its complement.
        a_tl = self._patch_mean(tile_a, (2, 2, 11, 11))
        a_br = self._patch_mean(tile_a, (21, 21, 30, 30))
        b_tl = self._patch_mean(tile_b, (2, 2, 11, 11))
        b_br = self._patch_mean(tile_b, (21, 21, 30, 30))
        normal = (
            self._color_distance(a_tl, first_mean) + self._color_distance(a_br, second_mean)
            + self._color_distance(b_tl, second_mean) + self._color_distance(b_br, first_mean)
        )
        inverted = (
            self._color_distance(a_tl, second_mean) + self._color_distance(a_br, first_mean)
            + self._color_distance(b_tl, first_mean) + self._color_distance(b_br, second_mean)
        )
        result = inverted + 1.0 < normal
        cache[group] = result
        return result

    def choose_solid(self, material: str, x: int = 0, y: int = 0, randomize: bool = True) -> int:
        variants = self.solid_variants(material)
        if not variants:
            return 0x50
        # Water/coast groups contain a few era-specific alternates that can render
        # as stray mud/coast pixels when selected as if they were ordinary solids.
        # Keep those families on their canonical first decodable tile.
        if not randomize or material in {"light_water", "dark_water", "light_coast", "dark_coast"}:
            canonical = SOLID_GROUPS.get(material, 0) << 4
            return canonical if canonical in variants else variants[0]
        # Coordinate-stable pseudo-random choice avoids flicker across rerenders.
        index = ((x * 73856093) ^ (y * 19349663) ^ (self.era * 83492791)) % len(variants)
        return variants[index]

    def choose_tile_for_corners(
        self,
        corners: tuple[str, str, str, str],
        x: int,
        y: int,
        randomize: bool = True,
    ) -> int:
        unique = set(corners)
        if len(unique) == 1:
            # Smart terrain never needs a solid dark-dirt coast tile. Dark coast
            # exists as the intermediate artwork in the water -> light mud chain;
            # emitting it as a full tile creates the ugly dark ring seen around
            # generated lakes. Raw-tile mode can still place 0x0040 explicitly.
            material = "light_coast" if corners[0] == "dark_coast" else corners[0]
            return self.choose_solid(material, x, y, randomize)

        if len(unique) == 2:
            pair_set = frozenset(unique)
            group = PAIR_TO_TRANSITION.get(pair_set)
            if group:
                first, second = TRANSITION_PAIRS[group]
                mask = 0
                for value, bit in zip(corners, (8, 4, 2, 1)):
                    if value == first:
                        mask |= bit
                if mask in (0, 15):
                    return self.choose_solid(first if mask == 15 else second, x, y, randomize)
                encoded_mask = mask ^ 0xF if self.transition_is_inverted(group) else mask
                shape = MASK_TO_SHAPE.get(encoded_mask)
                if shape is not None:
                    variants = [
                        (group << 8) | (shape << 4) | variant
                        for variant in range(16)
                    ]
                    valid = [tile for tile in variants if self.can_decode(tile)]
                    if valid:
                        # Transition alternates are not uniformly interchangeable in every
                        # tileset/era. Variant zero is the canonical edge and prevents the
                        # occasional mud tile appearing inside generated water.
                        canonical = (group << 8) | (shape << 4)
                        return canonical if canonical in valid else valid[0]

        return self.choose_solid(self.dominant_material(corners), x, y, randomize)

    def choose_smart_tile(self, corners, x, y, randomize=True):
        """Smart painting uses the same visible light-coast rule as generation."""
        tile=self.choose_tile_for_corners(corners,x,y,randomize)
        if 0x40<=tile<=0x4f or tile>>8==3:
            return self.choose_solid("light_coast",x,y,False)
        if tile==0x130 and self.era in (0,1) and self.can_decode(0x131):
            return 0x131
        return tile

    @staticmethod
    def movement_values(corners: Iterable[str]) -> tuple[int, int]:
        """Return SQM/REGM values in the byte order used by PUD files.

        REGM special regions are normal little-endian 16-bit values.  Blizzard
        maps store trees as 0xFFFE, rocks as 0xFFFD, and walls as 0xFFFB.
        Earlier PUD Studio builds accidentally byte-swapped these to 0xFEFF,
        0xFDFF, and 0xFBFF, which made trees unharvestable and rocks lose their
        special terrain behavior.
        """
        materials = set(corners)
        if materials & {"human_wall", "orc_wall"}:
            return 0x008D, 0xFFFB
        if "mountains" in materials:
            return 0x0081, 0xFFFD
        if "forest" in materials:
            return 0x0081, 0xFFFE
        if materials <= {"light_water", "dark_water"}:
            return 0x0040, 0x0000
        if materials & {"light_coast", "dark_coast"} and materials & {"light_water", "dark_water"}:
            return 0x0082, 0x4000
        if "dark_ground" in materials:
            # Blizzard BNE maps mark solid dark grass and every light/dark
            # grass transition as ordinary buildable ground (SQM 0x0001).
            # Beta 0.22 incorrectly emitted 0x0011, which allowed walking but
            # prevented buildings from being placed on dark grass.
            return 0x0001, 0x4000
        return 0x0001, 0x4000

    @classmethod
    def movement_values_for_tile(cls, tile_id: int) -> tuple[int, int]:
        """Classify a final MTXM tile, including its transition group.

        Warcraft treats an entire forest/ground transition matrix as a tree and
        an entire mountain/coast transition matrix as rock.  Deriving movement
        from the pre-autotile material cell leaves the visual corners buildable;
        deriving it from the emitted tile fixes that mismatch.
        """
        tile_id = int(tile_id) & 0xFFFF
        solid = cls.material_from_tile_id(tile_id)
        if solid is not None:
            return cls.movement_values((solid,) * 4)

        group = tile_id >> 8
        pair = TRANSITION_PAIRS.get(group)
        if pair is not None:
            return cls.movement_values(pair)
        if group == 8:
            return cls.movement_values(("human_wall",) * 4)
        if group == 9:
            return cls.movement_values(("orc_wall",) * 4)
        return 0x0001, 0x4000

    def description(self) -> str:
        return f"{ERA_NAMES.get(self.era, self.era)} from {self.source_description}"

class RemasteredHDTileset(GameTileset):
    """Warcraft II Remastered TexturePacker background atlas.

    The PNG frames are indexed by remaster megatile number.  If the matching
    classic CV4 is available, logical PUD MTXM values are translated through it;
    otherwise direct numeric frame lookup is provided for asset inspection.
    """

    tile_size = 216

    def __init__(
        self,
        era: int,
        atlas_json: Path,
        atlas_png: Path,
        cv4: Optional[bytes],
        vx4: Optional[bytes],
        vr4: Optional[bytes],
        palette_bytes: Optional[bytes],
        classic_atlas_json: Optional[Path],
        source_description: str,
        *,
        detect_transition_inversion: bool = False,
    ):
        if Image is None:
            raise GameAssetError("Pillow is required for Remastered HD tile decoding.")
        payload = json.loads(Path(atlas_json).read_text(encoding="utf-8"))
        frames = payload.get("frames")
        if not isinstance(frames, dict):
            raise GameAssetError(f"Invalid Remastered terrain JSON: {atlas_json}")
        self.era = int(era)
        self.source_description = source_description
        self._detect_transition_inversion = detect_transition_inversion
        self.atlas_json = Path(atlas_json)
        self.atlas_png = Path(atlas_png)
        self.cv4 = bytes(cv4 or b"")
        self.vx4 = bytes(vx4 or b"")
        self.vr4 = bytes(vr4 or b"")
        self.classic_atlas_json = Path(classic_atlas_json) if classic_atlas_json else None
        if palette_bytes and len(palette_bytes) == 768:
            self.palette = [
                (
                    min(255, palette_bytes[i * 3] << 2),
                    min(255, palette_bytes[i * 3 + 1] << 2),
                    min(255, palette_bytes[i * 3 + 2] << 2),
                )
                for i in range(256)
            ]
        else:
            self.palette = [(i, i, i) for i in range(256)]
        # Keep the packed PNG lazy. Converting the whole atlas to RGBA here
        # duplicates a very large image and blocks the editor during startup.
        self._atlas_image = Image.open(self.atlas_png)
        self._frames: dict[int, dict[str, object]] = {}
        for name, record in frames.items():
            match = re.search(r"_(\d+)$", str(name))
            if match and isinstance(record, dict):
                self._frames[int(match.group(1))] = record
        if not self._frames:
            raise GameAssetError(f"No numbered terrain frames found in {atlas_json}")
        # Exact Remastered classic-atlas metadata can map the PUD MTXM tile
        # ID directly to an HD frame. Keep the older megatile map only for
        # extracted bgs-only packs that do not include that metadata.
        self._tile_id_to_hd_frame: dict[int, int] = {}
        self._megatile_to_hd_frame = self._build_compact_hd_mapping()
        self._cache: dict[tuple[int, int], Image.Image] = {}
        self._available: Optional[list[int]] = None
        self._valid_sets: dict[str, list[int]] = {}
        self._transition_inverted_cache: dict[int, bool] = {}

    @staticmethod
    def _packed_rect_identity(record: object) -> Optional[tuple[int, int, int, int, bool]]:
        if not isinstance(record, dict):
            return None
        frame = record.get("frame")
        if not isinstance(frame, dict):
            return None
        try:
            return (
                int(frame["x"]), int(frame["y"]),
                int(frame["w"]), int(frame["h"]),
                bool(record.get("rotated", False)),
            )
        except (KeyError, TypeError, ValueError):
            return None

    @staticmethod
    def _classic_frame_items(payload: object) -> list[tuple[str, dict[str, object]]]:
        if not isinstance(payload, dict):
            return []
        frames = payload.get("frames")
        if isinstance(frames, dict):
            return [
                (str(name), record)
                for name, record in frames.items()
                if isinstance(record, dict)
            ]
        if isinstance(frames, list):
            items: list[tuple[str, dict[str, object]]] = []
            for index, record in enumerate(frames):
                if not isinstance(record, dict):
                    continue
                name = record.get("filename", record.get("name", str(index)))
                items.append((str(name), record))
            return items
        return []

    @staticmethod
    def _numeric_name_parts(name: str) -> list[int]:
        base = Path(str(name)).stem
        values: list[int] = []
        for token in re.findall(r"0[xX][0-9A-Fa-f]+|[0-9A-Fa-f]+", base):
            # Ignore ordinary words that happen to consist only of hex letters
            # (for example the "f" in forest). A token is numeric when it has
            # a decimal digit, and hexadecimal when it contains A-F or 0x.
            if not any(ch.isdigit() for ch in token):
                continue
            try:
                is_hex = token.lower().startswith("0x") or any(
                    ch in "abcdefABCDEF" for ch in token
                )
                values.append(int(token, 16 if is_hex else 10))
            except ValueError:
                continue
        return values

    def _mapping_from_classic_atlas_metadata(
        self,
        hd_frames: list[int],
        referenced: set[int],
        vx4_count: int,
    ) -> Optional[dict[int, int]]:
        """Recover exact MTXM-to-HD mapping from Remastered metadata.

        ``classic_*.json`` contains the logical classic terrain frames used by
        the game. Duplicate logical frames alias the same packed rectangle.
        Walking logical frame IDs in order and assigning one rank to each
        rectangle's first appearance reproduces the numbered ``bgs_*`` HD
        sequence without reading the classic PNG.

        The direct logical-tile map is authoritative. A secondary
        classic-megatile map is retained only for diagnostics and compatibility
        with code that inspects it; a megatile that is context-dependent is
        intentionally omitted from that secondary map.
        """
        path = self.classic_atlas_json
        if path is None or not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise GameAssetError(
                f"Could not read exact packed-order metadata {path}: {exc}"
            ) from exc

        items = self._classic_frame_items(payload)
        block_count = len(self.cv4) // 42
        logical_count = block_count * 16
        if not items or logical_count <= 0:
            raise GameAssetError(f"Exact packed-order metadata has no usable frames: {path}")

        # TexturePacker builds have used a numeric logical suffix, a
        # block_variant suffix, and plain JSON source order. Preserve every
        # metadata entry when ranking unique rectangles because some builds
        # include packed frames that ordinary CV4 groups never reference.
        candidate_maps: list[tuple[str, dict[int, dict[str, object]]]] = []
        single: dict[int, dict[str, object]] = {}
        pair: dict[int, dict[str, object]] = {}
        for name, record in items:
            parts = self._numeric_name_parts(name)
            if parts:
                single.setdefault(parts[-1], record)
            if len(parts) >= 2 and 0 <= parts[-1] < 16:
                pair.setdefault(parts[-2] * 16 + parts[-1], record)
        candidate_maps.append(("numeric logical suffix", single))
        candidate_maps.append(("block/variant suffix", pair))
        if len(items) >= logical_count:
            candidate_maps.append((
                "JSON entry order",
                {ordinal: record for ordinal, (_name, record) in enumerate(items)},
            ))

        problems: list[str] = []
        for strategy, ordinal_records in candidate_maps:
            if any(ordinal not in ordinal_records for ordinal in range(logical_count)):
                continue

            ordered_ordinals = sorted(ordinal for ordinal in ordinal_records if ordinal >= 0)
            ordinal_rects: dict[int, tuple[int, int, int, int, bool]] = {}
            bad = False
            for ordinal in ordered_ordinals:
                identity = self._packed_rect_identity(ordinal_records[ordinal])
                if identity is None:
                    bad = True
                    break
                ordinal_rects[ordinal] = identity
            if bad:
                continue

            # Rank aliases by first logical appearance, not by their physical
            # location in the small classic atlas. Texture packing is free to
            # rearrange rectangles, while bgs frame numbers follow source order.
            unique_rects: list[tuple[int, int, int, int, bool]] = []
            seen_rects: set[tuple[int, int, int, int, bool]] = set()
            for ordinal in ordered_ordinals:
                identity = ordinal_rects[ordinal]
                if identity not in seen_rects:
                    seen_rects.add(identity)
                    unique_rects.append(identity)

            if len(unique_rects) != len(hd_frames):
                problems.append(
                    f"{strategy}: {len(unique_rects)} packed classic aliases versus "
                    f"{len(hd_frames)} HD frames"
                )
                continue

            rect_to_hd = {
                identity: hd_frames[rank]
                for rank, identity in enumerate(unique_rects)
            }
            tile_mapping = {
                ordinal: rect_to_hd[ordinal_rects[ordinal]]
                for ordinal in range(logical_count)
            }

            # Build a compatibility megatile map only where a megatile has one
            # unambiguous HD frame. The direct tile map above remains exact.
            megatile_candidates: dict[int, int] = {}
            ambiguous_megatiles: set[int] = set()
            for block in range(block_count):
                base = block * 42
                for variant in range(16):
                    ordinal = block * 16 + variant
                    megatile = struct.unpack_from("<H", self.cv4, base + variant * 2)[0]
                    if not 0 <= megatile < vx4_count:
                        continue
                    hd_frame = tile_mapping[ordinal]
                    previous = megatile_candidates.get(megatile)
                    if previous is not None and previous != hd_frame:
                        ambiguous_megatiles.add(megatile)
                    else:
                        megatile_candidates.setdefault(megatile, hd_frame)
            for megatile in ambiguous_megatiles:
                megatile_candidates.pop(megatile, None)

            self._tile_id_to_hd_frame = tile_mapping
            self._hd_mapping_mode = "Remastered classic-atlas logical order"
            self._hd_mapping_diagnostics = (
                f"{len(tile_mapping)} logical MTXM IDs; {len(unique_rects)} exact packed slots; "
                f"strategy {strategy}; classic PNG not loaded"
                + (
                    f"; {len(ambiguous_megatiles)} context-dependent classic aliases"
                    if ambiguous_megatiles else ""
                )
            )
            return megatile_candidates

        detail = "; ".join(problems[:3]) or "logical frame names could not be identified"
        raise GameAssetError(
            f"Exact packed-order metadata {path.name} could not be verified ({detail})."
        )

    def _vx4_visual_signature(self, index: int) -> bytes:
        """Return the classic 32x32 palette-index image for one VX4 record.

        The signature is used only to recover the Remastered atlas packing
        order. Classic pixels are never presented to the user. Different VX4
        records that render the same megatile intentionally share one HD frame.
        """
        record = self.vx4[index * 32:(index + 1) * 32]
        if len(record) != 32 or not self.vr4:
            return record

        rendered = bytearray(32 * 32)
        for cell in range(16):
            descriptor = struct.unpack_from("<H", record, cell * 2)[0]
            flip_x = bool(descriptor & 0x2)
            flip_y = bool(descriptor & 0x1)
            minitile_offset = (descriptor & 0xFFFC) * 16
            cell_x = (cell % 4) * 8
            cell_y = (cell // 4) * 8
            if minitile_offset + 64 > len(self.vr4):
                # Preserve an invalid descriptor as a unique deterministic
                # signature instead of silently aliasing it to black pixels.
                marker = struct.pack("<H", descriptor) * 32
                for y in range(8):
                    row = (cell_y + y) * 32 + cell_x
                    rendered[row:row + 8] = marker[y * 8:(y + 1) * 8]
                continue
            for y in range(8):
                source_y = 7 - y if flip_y else y
                row = (cell_y + y) * 32 + cell_x
                for x in range(8):
                    source_x = 7 - x if flip_x else x
                    rendered[row + x] = self.vr4[minitile_offset + source_y * 8 + source_x]
        return bytes(rendered)

    def _mapping_from_reserved_vx4_prefix(
        self,
        hd_frames: list[int],
        referenced: set[int],
        vx4_count: int,
    ) -> Optional[dict[int, int]]:
        """Map the real Remastered terrain order without classic pixels.

        Warcraft II's classic VX4 tables reserve the first sixteen records for
        the all-zero/blank logical variants.  The Remastered ``bgs_*`` atlases
        omit those sixteen placeholders and then number every remaining VX4
        record in source order.  Therefore a verified retail-style table maps
        VX4 index 16 -> HD frame 0, index 17 -> frame 1, and so on.

        This is intentionally guarded: the prefix must contain sixteen
        identical all-zero rendered records, every post-prefix record must be
        nonblank and visually unique, and the record/frame counts must differ
        by exactly sixteen.  Extracted or modified data that does not satisfy
        those invariants falls through to the older compatibility strategies.
        """
        reserved = 16
        if vx4_count != len(hd_frames) + reserved or vx4_count <= reserved:
            return None

        blank_signature = self._vx4_visual_signature(0)
        if not blank_signature or any(blank_signature):
            return None
        for index in range(reserved):
            if self._vx4_visual_signature(index) != blank_signature:
                return None

        # CV4 legitimately uses reserved VX4 index 0 as its "no tile" / blank
        # value for many undefined logical variants.  Keep those entries
        # intentionally unmapped while verifying that every referenced prefix
        # record is one of the same blank aliases.
        referenced_blank = {index for index in referenced if index < reserved}
        if any(self._vx4_visual_signature(index) != blank_signature for index in referenced_blank):
            return None

        post_signatures: list[bytes] = []
        for index in range(reserved, vx4_count):
            signature = self._vx4_visual_signature(index)
            if signature == blank_signature:
                return None
            post_signatures.append(signature)
        if len(set(post_signatures)) != len(post_signatures):
            return None

        mapping = {
            index: hd_frames[index - reserved]
            for index in referenced
            if reserved <= index < vx4_count
        }
        if len(mapping) + len(referenced_blank) != len(referenced):
            return None

        self._tile_id_to_hd_frame = {}
        self._hd_mapping_mode = "Remastered VX4 reserved-prefix order"
        blank_detail = (
            f"; {len(referenced_blank)} referenced blank sentinel(s) intentionally unmapped"
            if referenced_blank else ""
        )
        self._hd_mapping_diagnostics = (
            f"{len(mapping)} CV4-referenced HD megatiles; {reserved} verified blank VX4 "
            f"placeholders omitted; {len(hd_frames)} HD frames mapped directly"
            + blank_detail
        )
        return mapping

    def _build_compact_hd_mapping(self) -> dict[int, int]:
        """Map CV4/VX4 megatiles to the packed Remastered HD atlas.

        Retail Remastered data is recognized first by its verified sixteen-record
        blank VX4 prefix.  The HD atlas omits that prefix and otherwise follows
        VX4 source order exactly.  Older metadata and visual-alias paths remain
        only as compatibility fallbacks for extracted or modified asset packs.

        CV4/VX4/VR4 and optional classic-atlas JSON are lookup data only.
        Rendering remains HD-only and no classic PNG is opened.
        """
        if not self.cv4 or not self.vx4 or not self.vr4:
            raise GameAssetError("HD terrain requires matching classic CV4, VX4, and VR4 files.")

        vx4_count = len(self.vx4) // 32
        if vx4_count <= 0:
            raise GameAssetError("The matching VX4 lookup file contains no megatiles.")

        referenced: set[int] = set()
        block_count = len(self.cv4) // 42
        for block in range(block_count):
            base = block * 42
            for variant in range(16):
                value = struct.unpack_from("<H", self.cv4, base + variant * 2)[0]
                if 0 <= value < vx4_count:
                    referenced.add(value)

        hd_frames = sorted(self._frames)
        if not hd_frames:
            raise GameAssetError("The Remastered HD atlas contains no numbered frames.")

        reserved_mapping = self._mapping_from_reserved_vx4_prefix(
            hd_frames, referenced, vx4_count
        )
        if reserved_mapping is not None:
            return reserved_mapping

        metadata_problem = ""
        try:
            exact_mapping = self._mapping_from_classic_atlas_metadata(
                hd_frames, referenced, vx4_count
            )
        except GameAssetError as exc:
            # Beta 0.33 treated the installed classic_*.json layout as
            # authoritative and aborted here.  Real retail metadata contains
            # many more packed logical rectangles than the HD megatile atlas,
            # so a metadata-shape mismatch must not prevent the verified VX4
            # compatibility path from running.
            exact_mapping = None
            metadata_problem = str(exc)
        if exact_mapping is not None:
            return exact_mapping

        signature_to_rank: dict[bytes, int] = {}
        index_to_rank: dict[int, int] = {}
        duplicate_aliases = 0
        for index in range(vx4_count):
            signature = self._vx4_visual_signature(index)
            rank = signature_to_rank.get(signature)
            if rank is None:
                rank = len(signature_to_rank)
                signature_to_rank[signature] = rank
            else:
                duplicate_aliases += 1
            index_to_rank[index] = rank

        packed_visuals = len(signature_to_rank)
        if packed_visuals > len(hd_frames):
            referenced_visuals = {index_to_rank[index] for index in referenced}
            metadata_detail = (
                f" Classic metadata was also rejected: {metadata_problem}"
                if metadata_problem else ""
            )
            raise GameAssetError(
                "HD packed terrain mapping is incomplete: "
                f"VX4/VR4 produce {packed_visuals} distinct megatile images "
                f"({len(referenced_visuals)} referenced by CV4), but the HD atlas "
                f"contains only {len(hd_frames)} frames. Refusing to guess frame order."
                + metadata_detail
            )

        mapping = {
            index: hd_frames[index_to_rank[index]]
            for index in referenced
            if index_to_rank[index] < len(hd_frames)
        }
        if len(mapping) != len(referenced):
            raise GameAssetError(
                "One or more CV4-referenced megatiles could not be assigned to an HD frame."
            )

        extra_hd = len(hd_frames) - packed_visuals
        self._hd_mapping_mode = "VX4/VR4 visual-alias packed order"
        self._hd_mapping_diagnostics = (
            f"{len(referenced)} CV4-referenced indices, {packed_visuals} distinct classic visuals, "
            f"{duplicate_aliases} duplicate/unused VX4 aliases"
            + (f", {extra_hd} extra HD-only frames" if extra_hd else "")
        )
        return mapping

    def _cv4_megatile(self, tile_id: int) -> Optional[int]:
        tile_id = int(tile_id) & 0xFFFF
        if self._tile_id_to_hd_frame:
            return self._tile_id_to_hd_frame.get(tile_id)
        offset = ((tile_id >> 4) * 42) + ((tile_id & 0x0F) * 2)
        if offset + 2 > len(self.cv4):
            return None
        classic_megatile = struct.unpack_from("<H", self.cv4, offset)[0]
        return self._megatile_to_hd_frame.get(classic_megatile)

    def decode_tile(self, tile_id: int) -> Image.Image:
        frame_id = self._cv4_megatile(tile_id)
        if frame_id is None:
            return self._missing_tile(tile_id, self.tile_size).convert("RGBA")
        record = self._frames[frame_id]
        frame = record.get("frame", {})
        try:
            x, y = int(frame["x"]), int(frame["y"])
            w, h = int(frame["w"]), int(frame["h"])
        except Exception as exc:
            raise GameAssetError(f"Invalid HD frame {frame_id} in {self.atlas_json}") from exc
        image = self._atlas_image.crop((x, y, x + w, y + h))
        if record.get("rotated"):
            image = image.transpose(Image.Transpose.ROTATE_90)
        return image.convert("RGBA")

    def tile(self, tile_id: int, output_size: int = 32) -> Image.Image:
        key = (int(tile_id), int(output_size))
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        image = self.decode_tile(tile_id)
        if image.size != (output_size, output_size):
            resample = Image.Resampling.BOX if output_size <= 64 else Image.Resampling.LANCZOS
            image = image.resize((output_size, output_size), resample)
        image = image.convert("RGB")
        self._cache[key] = image
        return image

    def description(self) -> str:
        mode = getattr(self, "_hd_mapping_mode", "VX4 packed order")
        diagnostics = getattr(self, "_hd_mapping_diagnostics", "")
        detail = f"; {diagnostics}" if diagnostics else ""
        return (
            f"Remastered HD {ERA_NAMES.get(self.era, self.era)} "
            f"({mode}: {len(self._tile_id_to_hd_frame) or len(self._megatile_to_hd_frame)} mapped tiles{detail}) "
            f"from {self.atlas_png}"
        )

