from __future__ import annotations

from dataclasses import dataclass
from collections import OrderedDict
import hashlib
import json
import shutil
import re
import struct
from pathlib import Path
from typing import Optional

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


class UnitAssetError(RuntimeError):
    pass


def _normalized(text: str) -> str:
    text = text.casefold()
    replacements = {
        "human": " h ", "orc": " o ", "gnomish": " gnome ",
        "elven": " elf ", "troll": " troll ", "destroyed place": " destroyed ",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _tokens(text: str) -> set[str]:
    ignored = {"the", "of", "and", "not", "yet", "build", "unit", "units", "sprite", "sprites"}
    return {token for token in _normalized(text).split() if token not in ignored}


@dataclass(frozen=True)
class UnitImageSource:
    type_id: int
    path: Path
    score: int


@dataclass(frozen=True)
class HDFrameSource:
    faction: str
    era_key: str
    root_name: str
    frame_name: str
    atlas_json: Path
    atlas_png: Path
    frame: dict[str, object]
    mask_png: Optional[Path] = None
    mask_frame: Optional[dict[str, object]] = None
    water_png: Optional[Path] = None
    water_frame: Optional[dict[str, object]] = None


ERA_ASSET_KEYS = {0: "forest", 1: "winter", 2: "swamp", 3: "xswamp"}

# Remastered frame roots for the static editor pose.  Unit IDs are the PUD UNIT
# type IDs.  The final value selects a common atlas or the active era atlas.
HD_UNIT_ROOTS: dict[int, tuple[str, tuple[str, ...], str]] = {
    0: ("human", ("grunt",), "common"), 1: ("orc", ("grunt",), "common"),
    2: ("human", ("peon",), "common"), 3: ("orc", ("peon",), "common"),
    4: ("human", ("catapult",), "common"), 5: ("orc", ("catapult",), "common"),
    6: ("human", ("knight",), "common"), 7: ("orc", ("knight",), "common"),
    8: ("human", ("spear",), "common"), 9: ("orc", ("spear",), "common"),
    10: ("human", ("wizard",), "common"), 11: ("orc", ("dknight",), "common"),
    12: ("human", ("knight",), "common"), 13: ("orc", ("knight",), "common"),
    14: ("human", ("dwarves",), "common"), 15: ("orc", ("goblins",), "common"),
    16: ("human", ("peon",), "common"), 17: ("orc", ("peon",), "common"),
    18: ("human", ("spear",), "common"), 19: ("orc", ("spear",), "common"),
    20: ("human", ("spear",), "common"), 21: ("orc", ("dknight",), "common"),
    22: ("human", ("griffon",), "common"), 23: ("orc", ("knight",), "common"),
    24: ("human", ("wizard",), "common"), 25: ("orc", ("grunt",), "common"),
    26: ("human", ("tanker",), "common"), 27: ("orc", ("tankero", "tanker"), "common"),
    28: ("human", ("transp",), "common"), 29: ("orc", ("transp",), "common"),
    30: ("human", ("destroy",), "common"), 31: ("orc", ("destroy",), "common"),
    32: ("human", ("battlshp",), "common"), 33: ("orc", ("battlshp",), "common"),
    35: ("orc", ("dragon",), "common"),
    38: ("human", ("sub",), "era"), 39: ("orc", ("sub",), "era"),
    40: ("human", ("orn",), "common"), 41: ("orc", ("zep",), "common"),
    42: ("human", ("griffon",), "common"), 43: ("orc", ("dragon",), "common"),
    44: ("human", ("knight",), "common"), 45: ("orc", ("eyeofkil",), "common"),
    46: ("human", ("grunt",), "common"), 47: ("orc", ("grunt",), "common"),
    49: ("orc", ("knight",), "common"), 50: ("human", ("knight",), "common"),
    51: ("orc", ("dknight",), "common"), 52: ("human", ("knight",), "common"),
    53: ("orc", ("spear",), "common"), 55: ("orc", ("skeleton",), "common"),
    56: ("common", ("demon",), "era"),
    58: ("human", ("farm",), "era"), 59: ("orc", ("farm",), "era"),
    60: ("human", ("barr",), "era"), 61: ("orc", ("barr",), "era"),
    62: ("human", ("church",), "era"), 63: ("orc", ("temple",), "era"),
    64: ("human", ("tower",), "era"), 65: ("orc", ("tower",), "era"),
    66: ("human", ("stable",), "era"), 67: ("orc", ("ogrecamp", "ogre"), "era"),
    68: ("human", ("invent", "inv"), "era"), 69: ("orc", ("invent", "inv"), "era"),
    70: ("human", ("aviary",), "era"), 71: ("orc", ("roost",), "era"),
    72: ("human", ("ship2",), "era"), 73: ("orc", ("ship2",), "era"),
    74: ("human", ("thall",), "era"), 75: ("orc", ("thall",), "era"),
    76: ("human", ("lmill",), "era"), 77: ("orc", ("lmill",), "era"),
    78: ("human", ("found2",), "era"), 79: ("orc", ("found2",), "era"),
    80: ("human", ("wtower",), "era"), 81: ("orc", ("dtower",), "era"),
    82: ("human", ("black",), "era"), 83: ("orc", ("black",), "era"),
    84: ("human", ("ref2",), "era"), 85: ("orc", ("ref2",), "era"),
    86: ("human", ("oplat2",), "era"), 87: ("orc", ("oplat2",), "era"),
    88: ("human", ("keep",), "era"), 89: ("orc", ("keep",), "era"),
    90: ("human", ("castle",), "era"), 91: ("orc", ("blakrock", "blakrk"), "era"),
    92: ("common", ("mine",), "era"), 93: ("common", ("patch",), "era"),
    94: ("human", ("startloc",), "common"), 95: ("orc", ("startloc",), "common"),
    96: ("human", ("towera",), "era"), 97: ("orc", ("towera",), "era"),
    98: ("human", ("towerc",), "era"), 99: ("orc", ("towerc",), "era"),
    100: ("common", ("vcircle", "vcir"), "era"), 101: ("common", ("gate",), "era"),
    102: ("common", ("rock",), "era"), 103: ("common", ("fbldwall", "ibldwall", "sbldwall"), "era"),
    104: ("common", ("fbldwall", "ibldwall", "sbldwall"), "era"), 105: ("common", ("death",), "era"),
    106: ("common", ("dwall",), "era"), 107: ("common", ("bldgdth", "blddth"), "era"),
    108: ("common", ("bldgdth", "blddth"), "era"), 109: ("common", ("bldgdth", "blddth"), "era"),
}

# Keep HD mask tinting synchronized with the editor's Warcraft II owner
# palette. Player slots 0..7 are Red, Blue, Green, Violet, Orange, Black,
# White, and Yellow.
PLAYER_RGB = (
    (227, 27, 35), (0, 91, 255), (24, 168, 74), (138, 60, 199),
    (240, 138, 36), (32, 32, 32), (242, 242, 242), (230, 210, 26),
    (138, 84, 46), (85, 191, 255), (8, 122, 60), (240, 90, 166),
    (140, 140, 140), (34, 214, 214), (213, 165, 30), (85, 85, 85),
)


def player_rgb_for_owner(owner: int) -> tuple[int, int, int]:
    """Return a fixed owner color without wrapping invalid bytes to Player 1."""
    try:
        index = int(owner)
    except (TypeError, ValueError):
        return PLAYER_RGB[15]
    if 0 <= index < len(PLAYER_RGB):
        return PLAYER_RGB[index]
    return PLAYER_RGB[15]


class UnitAssetManager:
    """Loads Warcraft II Remastered HD unit/building atlases only."""

    RASTER_SUFFIXES = {".png", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
    SPRITE_SUFFIXES = {".grp", ".gfx"}

    def __init__(self, unit_names: dict[int, str], settings_path: Optional[Path] = None):
        self.unit_names = unit_names
        self.settings_path = settings_path or (Path.home() / ".pudstudio" / "unit_images.json")
        self.root: Optional[Path] = None
        self.palette: Optional[list[tuple[int, int, int]]] = None
        self.era = 0
        self._files: list[Path] = []
        self._manifest: dict[int, Path] = {}
        self._sprite_index: dict[int, dict[str, object]] = {}
        self._resolved: dict[int, Optional[UnitImageSource]] = {}
        self._decoded: dict[tuple[int, int, int, int], Optional[Image.Image]] = {}
        self._hd_groups: dict[tuple[str, str, str], list[HDFrameSource]] = {}
        self._hd_atlas_images: OrderedDict[Path, Image.Image] = OrderedDict()
        self._hd_resolved: dict[tuple[int, int], Optional[HDFrameSource]] = {}
        self._prepared_hd: dict[tuple[Path, str], tuple[Image.Image, Optional[Image.Image]]] = {}
        self._hd_atlas_count = 0
        self._hd_frame_count = 0
        self._load_sprite_index()
        self._load_settings()
        # Do not scan thousands of Remastered frame records before the GUI can
        # appear. PUD Studio starts the saved unit index in the background.
        self._indexed = False

    def _load_sprite_index(self) -> None:
        self._sprite_index.clear()
        path = Path(__file__).resolve().parent / "assets" / "unit_sprite_index.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            for key, value in payload.items():
                type_id = int(str(key), 0)
                if not 0 <= type_id <= 255 or not isinstance(value, dict):
                    continue
                aliases = []
                for alias in value.get("aliases", []):
                    normalized = _normalized(str(alias)).replace(" ", "")
                    if normalized and normalized not in aliases:
                        aliases.append(normalized)
                files = []
                for filename in value.get("files", []):
                    normalized_file = str(filename).replace("\\", "/").casefold().lstrip("./")
                    if normalized_file and normalized_file not in files:
                        files.append(normalized_file)
                fallback = value.get("fallback")
                fallback_id = int(fallback) if fallback is not None else None
                self._sprite_index[type_id] = {
                    "aliases": tuple(aliases), "files": tuple(files), "fallback": fallback_id
                }
        except Exception:
            self._sprite_index.clear()

    @property
    def indexed(self) -> bool:
        return bool(self._indexed)

    @property
    def sprite_index_count(self) -> int:
        return len(self._sprite_index)

    @property
    def hd_atlas_count(self) -> int:
        return self._hd_atlas_count

    @property
    def hd_frame_count(self) -> int:
        return self._hd_frame_count

    def sprite_index_entry(self, type_id: int) -> dict[str, object]:
        return dict(self._sprite_index.get(int(type_id), {}))

    def _load_settings(self) -> None:
        try:
            payload = json.loads(self.settings_path.read_text(encoding="utf-8"))
            root = payload.get("unit_image_root")
            candidate = Path(root) if root else None
            if candidate and candidate.exists():
                self.root = candidate
        except Exception:
            pass

    def _save_settings(self) -> None:
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(
                json.dumps({"unit_image_root": str(self.root) if self.root else None}, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def clear(self) -> None:
        self.root = None
        self._files.clear()
        self._manifest.clear()
        self._resolved.clear()
        self._decoded.clear()
        self._hd_groups.clear()
        self._clear_hd_atlas_images()
        self._hd_resolved.clear()
        self._prepared_hd.clear()
        self._hd_atlas_count = 0
        self._hd_frame_count = 0
        self._indexed = False
        self._save_settings()

    def set_era(self, era: int) -> None:
        era = int(era)
        if era != self.era:
            self.era = era
            self._hd_resolved.clear()
            self._decoded.clear()
            self._prepared_hd.clear()

    @staticmethod
    def _frame_root(frame_name: str) -> str:
        name = frame_name.casefold()
        if name.endswith("_team"):
            name = name[:-5]
        name = re.sub(r"^(?:s|l|x)_", "", name)
        match = re.match(r"(.+?)_\d+(?:_f\d+)?$", name)
        return (match.group(1) if match else name).replace("_", "")

    @staticmethod
    def _frame_rank(frame_name: str) -> tuple[int, ...]:
        nums = tuple(int(value) for value in re.findall(r"\d+", frame_name))
        return nums or (999999,)

    def _index_hd_atlases(self, root: Path) -> set[Path]:
        """Index one useful static frame per editor object root.

        TexturePacker JSON files contain thousands of animation frames. The
        editor only needs a representative frame for each of its 110 object
        types, so retaining every animation record wastes memory and makes the
        post-startup palette refresh extremely slow.
        """
        self._hd_groups.clear()
        self._clear_hd_atlas_images()
        self._hd_resolved.clear()
        self._prepared_hd.clear()
        self._hd_atlas_count = 0
        self._hd_frame_count = 0
        atlas_pngs: set[Path] = set()
        pattern = re.compile(r"^units_(human|orc|common)_(common|forest|winter|swamp|xswamp)_sprites\.json$", re.I)
        needed_roots = {
            root_name.casefold().replace("_", "")
            for _faction, roots, _scope in HD_UNIT_ROOTS.values()
            for root_name in roots
        }
        needed_roots.update(("sheep", "seal", "boar", "hellhog"))

        # _resolve_unit_root normally returns the exact HD unit directory, so a
        # direct glob avoids another recursive walk of the Warcraft install.
        try:
            json_files = sorted(root.glob("units_*_sprites.json"))
            if not json_files:
                json_files = sorted(root.rglob("units_*_sprites.json"))
        except (OSError, PermissionError):
            return atlas_pngs

        for json_path in json_files:
            match = pattern.match(json_path.name)
            if not match:
                continue
            faction, era_key = match.group(1).casefold(), match.group(2).casefold()
            png_path = json_path.with_suffix(".png")
            if not png_path.exists():
                continue
            try:
                payload = json.loads(json_path.read_text(encoding="utf-8"))
                frames = payload.get("frames")
                if not isinstance(frames, dict):
                    continue
            except Exception:
                continue

            self._hd_frame_count += len(frames)
            chosen: dict[str, tuple[str, dict[str, object]]] = {}
            for frame_name, frame in frames.items():
                if not isinstance(frame, dict):
                    continue
                root_name = self._frame_root(str(frame_name))
                if root_name not in needed_roots:
                    continue
                previous = chosen.get(root_name)
                if previous is None or self._frame_rank(str(frame_name)) < self._frame_rank(previous[0]):
                    chosen[root_name] = (str(frame_name), frame)

            mask_json = Path(str(json_path).replace("_sprites.json", "_masks.json"))
            mask_png = Path(str(png_path).replace("_sprites.png", "_masks.png"))
            water_json = Path(str(json_path).replace("_sprites.json", "_water.json"))
            water_png = Path(str(png_path).replace("_sprites.png", "_water.png"))
            mask_frames: dict[str, dict[str, object]] = {}
            water_frames: dict[str, dict[str, object]] = {}
            if chosen and mask_json.exists() and mask_png.exists():
                try:
                    raw_masks = json.loads(mask_json.read_text(encoding="utf-8")).get("frames", {})
                    if isinstance(raw_masks, dict):
                        wanted = {f"{name}_team" for name, _frame in chosen.values()}
                        mask_frames = {
                            name: record for name, record in raw_masks.items()
                            if name in wanted and isinstance(record, dict)
                        }
                    atlas_pngs.add(mask_png.resolve())
                except Exception:
                    mask_frames = {}
            if chosen and water_json.exists() and water_png.exists():
                try:
                    raw_water = json.loads(water_json.read_text(encoding="utf-8")).get("frames", {})
                    if isinstance(raw_water, dict):
                        wanted = {f"{name}_water" for name, _frame in chosen.values()}
                        water_frames = {
                            name: record for name, record in raw_water.items()
                            if name in wanted and isinstance(record, dict)
                        }
                    atlas_pngs.add(water_png.resolve())
                except Exception:
                    water_frames = {}

            atlas_pngs.add(png_path.resolve())
            self._hd_atlas_count += 1
            for root_name, (frame_name, frame) in chosen.items():
                mask_frame = mask_frames.get(f"{frame_name}_team")
                water_frame = water_frames.get(f"{frame_name}_water")
                source = HDFrameSource(
                    faction=faction,
                    era_key=era_key,
                    root_name=root_name,
                    frame_name=frame_name,
                    atlas_json=json_path,
                    atlas_png=png_path,
                    frame=frame,
                    mask_png=mask_png if mask_frame is not None else None,
                    mask_frame=mask_frame,
                    water_png=water_png if water_frame is not None else None,
                    water_frame=water_frame,
                )
                self._hd_groups.setdefault((faction, era_key, root_name), []).append(source)

        for sources in self._hd_groups.values():
            sources.sort(key=lambda item: self._frame_rank(item.frame_name))
        return atlas_pngs

    @staticmethod
    def _resolve_unit_root(candidate: Path) -> Path:
        """Choose the narrow Remastered unit directory instead of scanning x86."""
        candidates = (
            candidate / "Data" / "Art" / "hd" / "unit",
            candidate / "Art" / "hd" / "unit",
            candidate / "hd" / "unit",
            candidate / "unit",
            candidate,
        )
        for path in candidates:
            if not path.exists() or not path.is_dir():
                continue
            try:
                if any(path.glob("units_*_sprites.json")):
                    return path.resolve()
            except OSError:
                continue
        return candidate.resolve()

    def configure(self, root: str | Path, palette: Optional[list[tuple[int, int, int]]] = None) -> int:
        candidate = Path(root).expanduser().resolve()
        if candidate.is_file():
            candidate = candidate.parent
        if not candidate.exists():
            raise UnitAssetError(f"Unit image folder does not exist: {candidate}")
        scan_root = self._resolve_unit_root(candidate)
        self.root = scan_root
        self.palette = palette
        self._files = []
        self._manifest.clear()
        self._index_hd_atlases(scan_root)
        if self._hd_atlas_count <= 0:
            raise UnitAssetError(
                "No Warcraft II Remastered HD unit atlases were found. "
                "PUD Studio no longer loads classic GRP/GFX or loose raster graphics."
            )
        self._resolved.clear()
        self._decoded.clear()
        self._indexed = True
        self._save_settings()
        return self._hd_frame_count

    def set_palette(self, palette: Optional[list[tuple[int, int, int]]]) -> None:
        if palette != self.palette:
            self.palette = palette
            self._decoded.clear()

    def _load_manifest(self) -> None:
        self._manifest.clear()
        if self.root is None:
            return
        candidates = (
            self.root / "pudstudio_units.json",
            self.root / "Art" / "pudstudio_units.json",
            self.root / "art" / "pudstudio_units.json",
        )
        for manifest in candidates:
            if not manifest.exists():
                continue
            try:
                payload = json.loads(manifest.read_text(encoding="utf-8"))
                for key, value in payload.items():
                    type_id = int(str(key), 0)
                    path = (manifest.parent / str(value)).resolve()
                    if 0 <= type_id <= 255 and path.exists():
                        self._manifest[type_id] = path
            except Exception:
                continue
            break

    @property
    def file_count(self) -> int:
        return self._hd_frame_count

    def _hd_source_for(self, type_id: int) -> Optional[HDFrameSource]:
        key = (int(type_id), int(self.era))
        if key in self._hd_resolved:
            return self._hd_resolved[key]
        type_id = int(type_id)
        mapping = HD_UNIT_ROOTS.get(type_id)
        if type_id == 57:
            critter = {0: "sheep", 1: "seal", 2: "boar", 3: "hellhog"}.get(self.era, "sheep")
            mapping = ("common", (critter,), "era")
        if mapping is None:
            fallback = self._sprite_index.get(type_id, {}).get("fallback")
            if isinstance(fallback, int):
                result = self._hd_source_for(fallback)
                self._hd_resolved[key] = result
                return result
            self._hd_resolved[key] = None
            return None
        faction, roots, era_mode = mapping
        era_key = "common" if era_mode == "common" else ERA_ASSET_KEYS.get(self.era, "forest")
        search_keys: list[tuple[str, str, str]] = []
        for root_name in roots:
            root_name = root_name.casefold().replace("_", "")
            search_keys.extend((
                (faction, era_key, root_name),
                (faction, "common", root_name),
                ("common", era_key, root_name),
                ("common", "common", root_name),
            ))
        for search_key in search_keys:
            sources = self._hd_groups.get(search_key)
            if sources:
                result = sources[0]
                self._hd_resolved[key] = result
                return result
        self._hd_resolved[key] = None
        return None

    def source_label_for(self, type_id: int) -> str:
        hd = self._hd_source_for(type_id)
        if hd:
            return f"Remastered HD — {hd.atlas_png.name}: {hd.frame_name}"
        return "No matching Remastered HD unit image"

    def _clear_hd_atlas_images(self) -> None:
        for image in self._hd_atlas_images.values():
            try:
                image.close()
            except Exception:
                pass
        self._hd_atlas_images.clear()

    def _atlas_image(self, path: Path) -> Image.Image:
        path = Path(path)
        cached = self._hd_atlas_images.get(path)
        if cached is not None:
            self._hd_atlas_images.move_to_end(path)
            return cached
        # Keep the source PNG lazy; convert only the cropped frame.
        cached = Image.open(path)
        self._hd_atlas_images[path] = cached
        # The Remastered atlases are very large when decoded. Keep only the two
        # most recently used source sheets; rendered unit thumbnails are cached
        # separately and remain small.
        while len(self._hd_atlas_images) > 2:
            _old_path, old_image = self._hd_atlas_images.popitem(last=False)
            try:
                old_image.close()
            except Exception:
                pass
        return cached

    @staticmethod
    def _render_texturepacker_frame(atlas: Image.Image, record: dict[str, object], *, mask: bool = False) -> Image.Image:
        frame = record.get("frame", {})
        source_size = record.get("sourceSize", {})
        source_pos = record.get("spriteSourceSize", {})
        x, y = int(frame["x"]), int(frame["y"])
        w, h = int(frame["w"]), int(frame["h"])
        crop = atlas.crop((x, y, x + w, y + h)).convert("RGBA")
        if record.get("rotated"):
            crop = crop.transpose(Image.Transpose.ROTATE_90)
        canvas_w = int(source_size.get("w", crop.width))
        canvas_h = int(source_size.get("h", crop.height))
        px = int(source_pos.get("x", 0))
        py = int(source_pos.get("y", 0))
        if mask:
            canvas = Image.new("L", (canvas_w, canvas_h), 0)
            gray = crop.convert("L")
            canvas.paste(gray, (px, py))
            return canvas
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        canvas.alpha_composite(crop, (px, py))
        return canvas

    @staticmethod
    def _prepared_key(source: HDFrameSource) -> tuple[Path, str]:
        return source.atlas_png.resolve(), source.frame_name

    def _prepared_cache_directory(self, max_pixels: int) -> Optional[Path]:
        if self.root is None:
            return None
        digest = hashlib.sha256()
        digest.update(b"pudstudio-hd-editor-cache-v3\0")
        digest.update(str(self.root.resolve()).encode("utf-8", "surrogatepass"))
        digest.update(f"\0era={self.era}\0max={int(max_pixels)}".encode("ascii"))
        try:
            files = sorted(
                path for path in self.root.glob("units_*.*")
                if path.is_file() and path.suffix.casefold() in {".json", ".png"}
            )
            for path in files:
                stat = path.stat()
                digest.update(path.name.casefold().encode("utf-8", "surrogatepass"))
                digest.update(f":{stat.st_size}:{stat.st_mtime_ns};".encode("ascii"))
        except OSError:
            return None
        return self.settings_path.parent / "hd_frame_cache_v3" / digest.hexdigest()

    def _load_prepared_cache(self, max_pixels: int) -> int:
        cache_dir = self._prepared_cache_directory(max_pixels)
        if cache_dir is None:
            return 0
        index_path = cache_dir / "index.json"
        try:
            payload = json.loads(index_path.read_text(encoding="utf-8"))
            records = payload.get("frames")
            if payload.get("version") != 3 or not isinstance(records, list):
                return 0
            loaded: dict[tuple[Path, str], tuple[Image.Image, Optional[Image.Image]]] = {}
            for record in records:
                if not isinstance(record, dict):
                    return 0
                atlas = Path(str(record["atlas"])).resolve()
                frame_name = str(record["frame"])
                base_path = cache_dir / str(record["base"])
                mask_name = record.get("mask")
                with Image.open(base_path) as raw_base:
                    base = raw_base.convert("RGBA")
                mask = None
                if mask_name:
                    with Image.open(cache_dir / str(mask_name)) as raw_mask:
                        mask = raw_mask.convert("L")
                loaded[(atlas, frame_name)] = (base, mask)
            if not loaded:
                return 0
            self._prepared_hd = loaded
            try:
                cache_dir.touch(exist_ok=True)
            except OSError:
                pass
            return len(loaded)
        except Exception:
            return 0

    def _save_prepared_cache(self, max_pixels: int) -> None:
        cache_dir = self._prepared_cache_directory(max_pixels)
        if cache_dir is None or not self._prepared_hd:
            return
        temp_dir = cache_dir.with_name(cache_dir.name + ".tmp")
        try:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            temp_dir.mkdir(parents=True, exist_ok=True)
            records = []
            for index, ((atlas, frame_name), (base, mask)) in enumerate(
                sorted(self._prepared_hd.items(), key=lambda item: (str(item[0][0]), item[0][1]))
            ):
                base_name = f"frame_{index:03d}.png"
                base.save(temp_dir / base_name, format="PNG", compress_level=1)
                mask_name = None
                if mask is not None:
                    mask_name = f"frame_{index:03d}_mask.png"
                    mask.save(temp_dir / mask_name, format="PNG", compress_level=1)
                records.append({
                    "atlas": str(atlas),
                    "frame": frame_name,
                    "base": base_name,
                    "mask": mask_name,
                })
            (temp_dir / "index.json").write_text(
                json.dumps({"version": 3, "max_pixels": int(max_pixels), "frames": records}, indent=2),
                encoding="utf-8",
            )
            cache_dir.parent.mkdir(parents=True, exist_ok=True)
            if cache_dir.exists():
                shutil.rmtree(cache_dir, ignore_errors=True)
            temp_dir.replace(cache_dir)

            # Keep only the three newest cache generations so game updates do
            # not accumulate stale prepared frames indefinitely.
            siblings = sorted(
                (path for path in cache_dir.parent.iterdir() if path.is_dir() and not path.name.endswith(".tmp")),
                key=lambda path: path.stat().st_mtime_ns,
                reverse=True,
            )
            for stale in siblings[3:]:
                shutil.rmtree(stale, ignore_errors=True)
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def prepare_editor_frames(self, max_pixels: int = 256) -> int:
        """Decode representative HD frames off the UI thread.

        The packed PNGs are tens of megabytes each. This method groups all
        needed frames by atlas so each sheet is decompressed once, then stores
        compact base/mask images for instant owner tinting and resizing later.
        """
        if Image is None or not self._indexed:
            return 0
        self._prepared_hd.clear()
        self._decoded.clear()
        cached = self._load_prepared_cache(max_pixels)
        if cached:
            return cached
        grouped: dict[Path, dict[tuple[Path, str], HDFrameSource]] = {}
        for type_id in self.unit_names:
            source = self._hd_source_for(int(type_id))
            if source is None:
                continue
            key = self._prepared_key(source)
            grouped.setdefault(source.atlas_png.resolve(), {})[key] = source

        prepared = 0
        for atlas_path, source_map in grouped.items():
            try:
                atlas = Image.open(atlas_path)
            except Exception:
                continue
            auxiliary: dict[Path, Image.Image] = {}
            try:
                for key, source in source_map.items():
                    try:
                        base = self._render_texturepacker_frame(atlas, source.frame)
                        if source.water_png and source.water_frame:
                            water_path = source.water_png.resolve()
                            water_atlas = auxiliary.get(water_path)
                            if water_atlas is None:
                                water_atlas = Image.open(water_path)
                                auxiliary[water_path] = water_atlas
                            water = self._render_texturepacker_frame(water_atlas, source.water_frame)
                            if water.size != base.size:
                                water = water.resize(base.size, Image.Resampling.BOX)
                            water.alpha_composite(base)
                            base = water

                        mask: Optional[Image.Image] = None
                        if source.mask_png and source.mask_frame:
                            mask_path = source.mask_png.resolve()
                            mask_atlas = auxiliary.get(mask_path)
                            if mask_atlas is None:
                                mask_atlas = Image.open(mask_path)
                                auxiliary[mask_path] = mask_atlas
                            mask = self._render_texturepacker_frame(
                                mask_atlas, source.mask_frame, mask=True
                            )
                            if mask.size != base.size:
                                mask = mask.resize(base.size, Image.Resampling.BOX)

                        if max(base.size) > max_pixels:
                            scale = max_pixels / max(base.size)
                            size = (
                                max(1, round(base.width * scale)),
                                max(1, round(base.height * scale)),
                            )
                            base = base.resize(size, Image.Resampling.BOX)
                            if mask is not None:
                                mask = mask.resize(size, Image.Resampling.BOX)
                        self._prepared_hd[key] = (base, mask)
                        prepared += 1
                    except Exception:
                        continue
            finally:
                try:
                    atlas.close()
                except Exception:
                    pass
                for image in auxiliary.values():
                    try:
                        image.close()
                    except Exception:
                        pass
        self._clear_hd_atlas_images()
        self._save_prepared_cache(max_pixels)
        return prepared

    def _hd_image_for(self, type_id: int, owner: int) -> Optional[Image.Image]:
        source = self._hd_source_for(type_id)
        if source is None or Image is None:
            return None
        prepared = self._prepared_hd.get(self._prepared_key(source))
        if prepared is not None:
            base, mask = prepared
            base = base.copy()
            if mask is not None:
                color = player_rgb_for_owner(owner)
                tinted = Image.new("RGBA", base.size, (*color, 0))
                tinted.putalpha(mask)
                base.alpha_composite(tinted)
            return self._trim(base)

        base = self._render_texturepacker_frame(self._atlas_image(source.atlas_png), source.frame)
        if source.water_png and source.water_frame:
            water = self._render_texturepacker_frame(
                self._atlas_image(source.water_png), source.water_frame
            )
            if water.size != base.size:
                water = water.resize(base.size, Image.Resampling.LANCZOS)
            water.alpha_composite(base)
            base = water
        if source.mask_png and source.mask_frame:
            mask = self._render_texturepacker_frame(
                self._atlas_image(source.mask_png), source.mask_frame, mask=True
            )
            if mask.size != base.size:
                mask = mask.resize(base.size, Image.Resampling.LANCZOS)
            color = player_rgb_for_owner(owner)
            tinted = Image.new("RGBA", base.size, (*color, 0))
            tinted.putalpha(mask)
            base.alpha_composite(tinted)
        return self._trim(base)

    def source_for(self, type_id: int, _seen: Optional[set[int]] = None) -> Optional[UnitImageSource]:
        type_id = int(type_id)
        if type_id in self._resolved:
            return self._resolved[type_id]
        seen = set(_seen or ())
        if type_id in seen:
            return None
        seen.add(type_id)

        explicit = self._manifest.get(type_id)
        if explicit:
            result = UnitImageSource(type_id, explicit, 10000)
            self._resolved[type_id] = result
            return result

        index_entry = self._sprite_index.get(type_id, {})
        aliases = set(index_entry.get("aliases", ()))
        preferred_files = tuple(index_entry.get("files", ()))
        name = self.unit_names.get(type_id, "")
        wanted = _tokens(name)
        wanted_norm = _normalized(name).replace(" ", "")
        if wanted_norm:
            aliases.add(wanted_norm)
        if not wanted and not aliases:
            self._resolved[type_id] = None
            return None

        best: Optional[UnitImageSource] = None
        for path in self._files:
            rel = str(path.relative_to(self.root)) if self.root else str(path)
            candidate_tokens = _tokens(path.stem + " " + rel)
            stem_norm = _normalized(path.stem).replace(" ", "")
            rel_norm = _normalized(rel).replace(" ", "")
            overlap = wanted & candidate_tokens
            score = len(overlap) * 40 - len(candidate_tokens - wanted) * 2
            if stem_norm in aliases:
                score += 1100
            elif any(alias and (alias in stem_norm or stem_norm in alias) for alias in aliases):
                score += 420
            elif any(alias and alias in rel_norm for alias in aliases):
                score += 260
            if stem_norm == wanted_norm:
                score += 500
            elif wanted_norm and (wanted_norm in stem_norm or stem_norm in wanted_norm):
                score += 180
            numeric_names = {
                f"{type_id:02x}", f"0x{type_id:02x}", str(type_id),
                f"unit{type_id:02x}", f"unit{type_id}", f"object{type_id:02x}",
            }
            if stem_norm in numeric_names:
                score += 450
            rel_lower = rel.replace("\\", "/").casefold().lstrip("./")
            for preferred in preferred_files:
                if rel_lower == preferred or rel_lower.endswith("/" + preferred):
                    score += 3000
                elif Path(rel_lower).name == Path(preferred).name:
                    score += 800
            if not overlap and score <= 0:
                continue
            if any(piece in rel_lower for piece in ("unit", "units", "building", "buildings", "sprite")):
                score += 20
            if any(piece in rel_lower for piece in ("portrait", "icon", "button", "wireframe", "small")):
                score -= 100
            if path.suffix.casefold() == ".png":
                score += 8
            if best is None or score > best.score:
                best = UnitImageSource(type_id, path, score)

        if best and best.score < 35:
            best = None
        if best is None:
            fallback = index_entry.get("fallback")
            if isinstance(fallback, int):
                donor = self.source_for(fallback, seen)
                if donor is not None:
                    best = UnitImageSource(type_id, donor.path, max(1, donor.score - 25))
        self._resolved[type_id] = best
        return best

    def image_for(self, type_id: int, max_pixels: int = 96, owner: Optional[int] = None) -> Optional[Image.Image]:
        """Return Remastered HD art only; never fall back to classic assets."""
        if Image is None or not self._indexed:
            return None
        owner_value = int(owner or 0)
        key = (int(type_id), int(max_pixels), owner_value, int(self.era))
        if key in self._decoded:
            return self._decoded[key]
        try:
            image = self._hd_image_for(type_id, owner_value)
            if image is not None:
                if image.width > max_pixels or image.height > max_pixels:
                    resample = Image.Resampling.BOX if max_pixels <= 96 else Image.Resampling.LANCZOS
                    image.thumbnail((max_pixels, max_pixels), resample)
                self._decoded[key] = image
                return image
        except Exception:
            pass
        self._decoded[key] = None
        return None

    @staticmethod
    def _trim(image: Image.Image) -> Image.Image:
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        bbox = image.getchannel("A").getbbox()
        return image.crop(bbox) if bbox else image

    def _decode_grp(self, raw: bytes, frame: int = 0) -> Image.Image:
        if len(raw) < 6:
            raise UnitAssetError("GRP/GFX file is too short.")
        frame_count, canvas_w, canvas_h = struct.unpack_from("<HHH", raw, 0)
        if frame_count <= 0 or canvas_w <= 0 or canvas_h <= 0:
            raise UnitAssetError("Invalid GRP/GFX header.")
        frame = max(0, min(frame_count - 1, frame))
        header_offset = 6 + frame * 8
        if header_offset + 8 > len(raw):
            raise UnitAssetError("GRP/GFX frame table is truncated.")
        xoff, yoff, width, height, data_offset = struct.unpack_from("<BBBBI", raw, header_offset)
        if width <= 0 or height <= 0 or data_offset + height * 2 > len(raw):
            raise UnitAssetError("GRP/GFX frame data is invalid.")

        palette = self.palette or [(i, i, i) for i in range(256)]
        image = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        pixels = image.load()
        line_offsets = struct.unpack_from(f"<{height}H", raw, data_offset)
        for y in range(height):
            cursor = data_offset + line_offsets[y]
            x = 0
            safety = 0
            while x < width and cursor < len(raw) and safety < width * 4 + 32:
                safety += 1
                code = raw[cursor]
                cursor += 1
                if code >= 0x80:
                    x += code - 0x80
                elif code >= 0x40:
                    count = code - 0x40
                    if cursor >= len(raw):
                        break
                    index = raw[cursor]
                    cursor += 1
                    color = palette[index]
                    for _ in range(count):
                        if x < width and 0 <= xoff + x < canvas_w and 0 <= yoff + y < canvas_h:
                            pixels[xoff + x, yoff + y] = (*color, 255)
                        x += 1
                else:
                    count = code
                    if count == 0:
                        break
                    for _ in range(count):
                        if cursor >= len(raw):
                            break
                        index = raw[cursor]
                        cursor += 1
                        color = palette[index]
                        if x < width and 0 <= xoff + x < canvas_w and 0 <= yoff + y < canvas_h:
                            pixels[xoff + x, yoff + y] = (*color, 255)
                        x += 1
        return image
