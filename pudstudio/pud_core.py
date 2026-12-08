from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Any
import colorsys
import hashlib
import os
import stat
import struct
import tempfile

from .game_assets import GameTileset

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    Image = None
    ImageDraw = None


REQUIRED_CHUNKS = [
    "TYPE", "VER ", "DESC", "OWNR", "ERA ", "DIM ", "UDTA", "UGRD",
    "SIDE", "SGLD", "SLBR", "SOIL", "AIPL", "MTXM", "SQM ",
    "OILM", "REGM", "UNIT", "SIGN",
]

# PUD Studio supports extended maps through the largest coordinate that can be
# represented cleanly by the editor/game-facing map tools.  Classic Warcraft II
# maps normally stop at 128, while compatible runtimes/mods may accept 256.
MIN_MAP_DIMENSION = 1
MAX_MAP_DIMENSION = 256
CLASSIC_MAP_DIMENSION = 128
MAP_SIZE_PRESETS = (32, 64, 96, 128, 160, 192, 224, 256)

CONTROLLER_NAMES = {
    2: "Passive Computer",
    3: "Unused",
    4: "Computer",
    5: "Human",
    6: "Rescue Passive",
    7: "Rescue Active",
}

SIDE_NAMES = {0: "Human", 1: "Orc", 2: "Neutral"}


@dataclass
class Chunk:
    tag_bytes: bytes
    data: bytearray

    @property
    def tag(self) -> str:
        return self.tag_bytes.decode("ascii", "replace")

    @property
    def size(self) -> int:
        return len(self.data)

    def serialize(self) -> bytes:
        return self.tag_bytes + struct.pack("<I", len(self.data)) + bytes(self.data)


RESOURCE_UNIT_TYPES = {0x56, 0x57, 0x5C, 0x5D}
RESOURCE_STEP = 2500


@dataclass
class UnitRecord:
    x: int
    y: int
    type_id: int
    owner: int
    data: int

    STRUCT = struct.Struct("<HHBBH")

    @classmethod
    def from_bytes(cls, raw: bytes, offset: int = 0) -> "UnitRecord":
        return cls(*cls.STRUCT.unpack_from(raw, offset))

    @property
    def is_resource_node(self) -> bool:
        return self.type_id in RESOURCE_UNIT_TYPES

    @property
    def resource_amount(self) -> Optional[int]:
        return self.data * RESOURCE_STEP if self.is_resource_node else None

    def set_resource_amount(self, amount: int) -> None:
        if not self.is_resource_node:
            raise ValueError("This UNIT record is not a mine, oil patch, or oil platform.")
        if amount < 0 or amount % RESOURCE_STEP:
            raise ValueError(f"Resource amount must be zero or a multiple of {RESOURCE_STEP:,}.")
        encoded = amount // RESOURCE_STEP
        if encoded > 0xFFFF:
            raise ValueError(f"Resource amount cannot exceed {0xFFFF * RESOURCE_STEP:,}.")
        self.data = encoded

    def to_bytes(self) -> bytes:
        return self.STRUCT.pack(
            self.x & 0xFFFF,
            self.y & 0xFFFF,
            self.type_id & 0xFF,
            self.owner & 0xFF,
            self.data & 0xFFFF,
        )


@dataclass(frozen=True)
class UDTAField:
    name: str
    offset: int
    count: int
    fmt: str
    label: str

    @property
    def item_size(self) -> int:
        return struct.calcsize("<" + self.fmt)


class UDTAData:
    """Structured, byte-preserving view over Warcraft II's 5,696-byte UDTA chunk.

    The canonical field names mirror ``UNITDATA.ARR``.  Compatibility aliases
    keep maps/scripts created by older PUD Studio betas working.
    """

    UNIT_COUNT = 110
    GROUP_COUNT = 127
    RIGHT_CLICK_COUNT = 58
    SIZE = 5696

    _layout = (
        ("use_default", 1, "H", "Use default unit data"),
        ("build_group", UNIT_COUNT, "H", "Build group"),
        ("load_always_group_file", GROUP_COUNT, "H", "Always-loaded group file"),
        ("summer_group_file", GROUP_COUNT, "H", "Summer group file"),
        ("snow_group_file", GROUP_COUNT, "H", "Snow group file"),
        ("swamp_group_file", GROUP_COUNT, "H", "Swamp group file"),
        ("unmask_range", UNIT_COUNT, "I", "Sight / unmask range"),
        ("hit_points", UNIT_COUNT, "H", "Hit points"),
        ("magic_points", UNIT_COUNT, "B", "Magic points"),
        ("steps_cost", UNIT_COUNT, "B", "Build time / steps cost"),
        ("stone_cost", UNIT_COUNT, "B", "Gold/stone cost divided by 10"),
        ("lumber_cost", UNIT_COUNT, "B", "Lumber cost divided by 10"),
        ("oil_cost", UNIT_COUNT, "B", "Oil cost divided by 10"),
        ("matrix_size", UNIT_COUNT, "I", "Map-tile footprint"),
        ("selection_size", UNIT_COUNT, "I", "Selection box size"),
        ("matrix_range", UNIT_COUNT, "B", "Map/action range"),
        ("computer_ai_range", UNIT_COUNT, "B", "Computer AI range"),
        ("player_ai_range", UNIT_COUNT, "B", "Player AI range"),
        ("armor", UNIT_COUNT, "B", "Armor"),
        ("multi_select", UNIT_COUNT, "B", "Can be multi-selected"),
        ("kill_priority", UNIT_COUNT, "B", "Kill priority"),
        ("strength", UNIT_COUNT, "B", "Basic damage / strength"),
        ("pierce", UNIT_COUNT, "B", "Piercing damage"),
        ("has_attack_upgrade", UNIT_COUNT, "B", "Uses attack upgrades"),
        ("has_armor_upgrade", UNIT_COUNT, "B", "Uses armor upgrades"),
        ("bullet", UNIT_COUNT, "B", "Projectile / bullet type"),
        ("unit_class", UNIT_COUNT, "B", "Movement class"),
        ("decay", UNIT_COUNT, "B", "Decay rate"),
        ("repair_priority", UNIT_COUNT, "B", "Repair priority"),
        ("right_click_action", RIGHT_CLICK_COUNT, "B", "Right-click action"),
        ("score", UNIT_COUNT, "H", "Score for killing unit"),
        ("allowed_targets", UNIT_COUNT, "B", "Allowed target bits"),
        ("unit_flags", UNIT_COUNT, "I", "Unit-is class flags"),
    )

    FIELDS: dict[str, UDTAField] = {}
    _cursor = 0
    for _name, _count, _fmt, _label in _layout:
        FIELDS[_name] = UDTAField(_name, _cursor, _count, _fmt, _label)
        _cursor += _count * struct.calcsize("<" + _fmt)
    if _cursor != SIZE:  # pragma: no cover - module invariant
        raise RuntimeError(f"UDTA layout is {_cursor} bytes, expected {SIZE}.")

    # Legacy names used by PUD Studio Beta 0.3-0.12 and several public PUD specs.
    ALIASES = {
        "overlap_frames": "build_group",
        "sight_range": "unmask_range",
        "magic": "magic_points",
        "build_time": "steps_cost",
        "gold_cost": "stone_cost",
        "unit_size": "matrix_size",
        "box_size": "selection_size",
        "attack_range": "matrix_range",
        "computer_reaction_range": "computer_ai_range",
        "human_reaction_range": "player_ai_range",
        "selectable_rectangle": "multi_select",
        "priority": "kill_priority",
        "basic_damage": "strength",
        "piercing_damage": "pierce",
        "weapons_upgradable": "has_attack_upgrade",
        "armor_upgradable": "has_armor_upgrade",
        "missile_weapon": "bullet",
        "movement_type": "unit_class",
        "decay_rate": "decay",
        "annoy_computer": "repair_priority",
        "point_value": "score",
        "can_target": "allowed_targets",
        "flags": "unit_flags",
    }
    # The old ``obsolete`` array was actually four consecutive 127-entry group
    # file tables. Keep a synthetic view so old code can still inspect it.
    _group_offset = FIELDS["load_always_group_file"].offset
    FIELDS["obsolete"] = UDTAField("obsolete", _group_offset, GROUP_COUNT * 4, "H", "Legacy combined group-file tables")
    del _cursor, _name, _count, _fmt, _label, _group_offset

    FLAG_NAMES = {
        0: "land", 1: "air", 2: "explode", 3: "sea", 4: "critter",
        5: "building", 6: "submarine", 7: "see_submarine", 8: "worker",
        9: "tanker", 10: "transport", 11: "oil_source", 12: "gold_storage",
        14: "ground_attack", 15: "undead", 16: "shore_building",
        17: "spell_caster", 18: "wood_storage", 19: "can_attack",
        20: "tower", 21: "oil_patch", 22: "gold_mine", 23: "hero",
        24: "oil_storage", 25: "special_armor", 26: "mage_like",
        27: "organic",
    }

    def __init__(self, raw: bytes | bytearray):
        data = bytes(raw)
        if len(data) != self.SIZE:
            raise PUDFormatError(f"UDTA must be exactly {self.SIZE} bytes; found {len(data)}.")
        self.raw = bytearray(data)

    def to_bytes(self) -> bytes:
        return bytes(self.raw)

    def _field(self, name: str) -> UDTAField:
        canonical = self.ALIASES.get(name, name)
        try:
            return self.FIELDS[canonical]
        except KeyError as exc:
            raise KeyError(f"Unknown UDTA field {name!r}.") from exc

    def get(self, name: str, unit_type: int = 0) -> int:
        field = self._field(name)
        if not 0 <= unit_type < field.count:
            raise IndexError(f"{name} index must be 0-{field.count - 1}.")
        return struct.unpack_from("<" + field.fmt, self.raw, field.offset + unit_type * field.item_size)[0]

    def set(self, name: str, unit_type: int, value: int) -> None:
        field = self._field(name)
        if not 0 <= unit_type < field.count:
            raise IndexError(f"{name} index must be 0-{field.count - 1}.")
        bits = field.item_size * 8
        if not 0 <= int(value) <= (1 << bits) - 1:
            raise ValueError(f"{field.label} must be 0-{(1 << bits) - 1}.")
        struct.pack_into("<" + field.fmt, self.raw, field.offset + unit_type * field.item_size, int(value))

    @property
    def use_default(self) -> bool:
        return bool(self.get("use_default", 0))

    @use_default.setter
    def use_default(self, enabled: bool) -> None:
        self.set("use_default", 0, 1 if enabled else 0)

    @staticmethod
    def unpack_pair(value: int) -> tuple[int, int]:
        return value & 0xFFFF, (value >> 16) & 0xFFFF

    @staticmethod
    def pack_pair(x: int, y: int) -> int:
        if not (0 <= x <= 0xFFFF and 0 <= y <= 0xFFFF):
            raise ValueError("Pair values must be 0-65535.")
        return x | (y << 16)

    def get_pair(self, name: str, unit_type: int) -> tuple[int, int]:
        return self.unpack_pair(self.get(name, unit_type))

    def set_pair(self, name: str, unit_type: int, x: int, y: int) -> None:
        self.set(name, unit_type, self.pack_pair(x, y))

    def flag_enabled(self, unit_type: int, bit: int) -> bool:
        return bool(self.get("unit_flags", unit_type) & (1 << bit))

    def set_flag(self, unit_type: int, bit: int, enabled: bool) -> None:
        value = self.get("unit_flags", unit_type)
        value = value | (1 << bit) if enabled else value & ~(1 << bit)
        self.set("unit_flags", unit_type, value)


@dataclass(frozen=True)
class UGRDField:
    name: str
    offset: int
    count: int
    fmt: str
    label: str

    @property
    def item_size(self) -> int:
        return struct.calcsize("<" + self.fmt)


class UGRDData:
    """Structured, byte-preserving view over Warcraft II's 782-byte UGRD chunk.

    Canonical names mirror ``UPGRADES.ARR``. Legacy aliases remain accepted.
    """

    UPGRADE_COUNT = 52
    SIZE = 782

    _layout = (
        ("use_default", 1, "H", "Use default upgrade data"),
        ("steps_cost", UPGRADE_COUNT, "B", "Build/research steps cost"),
        ("gold_cost", UPGRADE_COUNT, "H", "Gold cost"),
        ("lumber_cost", UPGRADE_COUNT, "H", "Lumber cost"),
        ("oil_cost", UPGRADE_COUNT, "H", "Oil cost"),
        ("button_frame", UPGRADE_COUNT, "H", "Button image frame"),
        ("technology_index", UPGRADE_COUNT, "H", "Technology/spell index"),
        ("technology_bit", UPGRADE_COUNT, "I", "Technology/spell bit mask"),
    )

    FIELDS: dict[str, UGRDField] = {}
    _cursor = 0
    for _name, _count, _fmt, _label in _layout:
        FIELDS[_name] = UGRDField(_name, _cursor, _count, _fmt, _label)
        _cursor += _count * struct.calcsize("<" + _fmt)
    if _cursor != SIZE:  # pragma: no cover - module invariant
        raise RuntimeError(f"UGRD layout is {_cursor} bytes, expected {SIZE}.")
    del _cursor, _name, _count, _fmt, _label

    ALIASES = {
        "upgrade_time": "steps_cost",
        "icon": "button_frame",
        "group": "technology_index",
        "unknown": "technology_bit",
    }

    def __init__(self, raw: bytes | bytearray):
        data = bytes(raw)
        if len(data) != self.SIZE:
            raise PUDFormatError(f"UGRD must be exactly {self.SIZE} bytes; found {len(data)}.")
        self.raw = bytearray(data)

    def to_bytes(self) -> bytes:
        return bytes(self.raw)

    def _field(self, name: str) -> UGRDField:
        canonical = self.ALIASES.get(name, name)
        try:
            return self.FIELDS[canonical]
        except KeyError as exc:
            raise KeyError(f"Unknown UGRD field {name!r}.") from exc

    def get(self, name: str, upgrade_type: int = 0) -> int:
        field = self._field(name)
        if not 0 <= upgrade_type < field.count:
            raise IndexError(f"{name} index must be 0-{field.count - 1}.")
        return struct.unpack_from(
            "<" + field.fmt,
            self.raw,
            field.offset + upgrade_type * field.item_size,
        )[0]

    def set(self, name: str, upgrade_type: int, value: int) -> None:
        field = self._field(name)
        if not 0 <= upgrade_type < field.count:
            raise IndexError(f"{name} index must be 0-{field.count - 1}.")
        bits = field.item_size * 8
        value = int(value)
        if not 0 <= value <= (1 << bits) - 1:
            raise ValueError(f"{field.label} must be 0-{(1 << bits) - 1}.")
        struct.pack_into(
            "<" + field.fmt,
            self.raw,
            field.offset + upgrade_type * field.item_size,
            value,
        )

    @property
    def use_default(self) -> bool:
        return bool(self.get("use_default", 0))

    @use_default.setter
    def use_default(self, enabled: bool) -> None:
        self.set("use_default", 0, 1 if enabled else 0)


@dataclass
class ValidationIssue:
    severity: str
    message: str
    chunk: Optional[str] = None

    def __str__(self) -> str:
        prefix = self.severity.upper()
        if self.chunk:
            return f"[{prefix}] {self.chunk}: {self.message}"
        return f"[{prefix}] {self.message}"


class PUDFormatError(ValueError):
    pass


class PUDFile:
    def __init__(self, chunks: list[Chunk], trailing: bytes = b"", source_path: Optional[Path] = None):
        self.chunks = chunks
        self.trailing = trailing
        self.source_path = Path(source_path) if source_path else None

    @classmethod
    def load(cls, path: str | Path) -> "PUDFile":
        path = Path(path)
        return cls.from_bytes(path.read_bytes(), source_path=path)

    @classmethod
    def from_bytes(cls, raw: bytes, source_path: Optional[Path] = None) -> "PUDFile":
        chunks: list[Chunk] = []
        offset = 0
        while offset + 8 <= len(raw):
            tag = raw[offset:offset + 4]
            size = struct.unpack_from("<I", raw, offset + 4)[0]
            body_start = offset + 8
            body_end = body_start + size
            if body_end > len(raw):
                raise PUDFormatError(
                    f"Chunk {tag!r} at 0x{offset:X} claims {size} bytes, "
                    f"but only {len(raw) - body_start} remain."
                )
            chunks.append(Chunk(tag, bytearray(raw[body_start:body_end])))
            offset = body_end
        trailing = raw[offset:]
        if not chunks:
            raise PUDFormatError("No PUD chunks were found.")
        return cls(chunks, trailing=trailing, source_path=source_path)

    @classmethod
    def blank_from_template(
        cls,
        template: "PUDFile",
        width: int,
        height: int,
        fill_tile: int = 0x70,
        description: str = "New PUD Studio map",
    ) -> "PUDFile":
        if not (MIN_MAP_DIMENSION <= width <= MAX_MAP_DIMENSION):
            raise ValueError(
                f"Map width must be between {MIN_MAP_DIMENSION} and {MAX_MAP_DIMENSION}."
            )
        if not (MIN_MAP_DIMENSION <= height <= MAX_MAP_DIMENSION):
            raise ValueError(
                f"Map height must be between {MIN_MAP_DIMENSION} and {MAX_MAP_DIMENSION}."
            )
        result = cls.from_bytes(template.to_bytes())
        result.source_path = None
        result.description = description
        result.set_dimensions(width, height, fill_tile=fill_tile)
        count = width * height
        sqm, regm = GameTileset.movement_values_for_tile(fill_tile)
        result.terrain = [fill_tile] * count
        result.set_grid_words("SQM ", [sqm] * count)
        result.set_grid_bytes("OILM", [0] * count)
        result.set_grid_words("REGM", [regm] * count)
        result.units = []
        # Make player 0 human and everyone else unused except neutral slot 15.
        result.set_player_bytes("OWNR", [5] + [3] * 14 + [2])
        result.set_player_bytes("SIDE", [0] * 15 + [2])
        result.set_player_bytes("AIPL", [0] * 16)
        result.set_player_words("SGLD", [1000] * 16)
        result.set_player_words("SLBR", [1000] * 16)
        result.set_player_words("SOIL", [1000] * 16)
        return result

    def clone(self) -> "PUDFile":
        return PUDFile.from_bytes(self.to_bytes(), source_path=self.source_path)

    def to_bytes(self) -> bytes:
        return b"".join(chunk.serialize() for chunk in self.chunks) + self.trailing

    def save(self, path: str | Path) -> None:
        path = Path(path)
        target = path.resolve()
        try:
            existing_mode = target.stat().st_mode
        except FileNotFoundError:
            existing_mode = None
        else:
            if not stat.S_ISREG(existing_mode):
                raise OSError(f"Cannot overwrite a non-regular file: {path}")
            # Respect the destination's write permissions before replacing it.
            os.close(os.open(target, os.O_WRONLY))

        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(self.to_bytes())
                stream.flush()
                if existing_mode is not None:
                    temporary.chmod(stat.S_IMODE(existing_mode))
                os.fsync(stream.fileno())
            temporary.replace(target)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.source_path = path

    def sha256(self) -> str:
        return hashlib.sha256(self.to_bytes()).hexdigest()

    def chunk_indices(self, tag: str) -> list[int]:
        return [i for i, chunk in enumerate(self.chunks) if chunk.tag == tag]

    def get_chunk(self, tag: str, occurrence: int = 0) -> Optional[Chunk]:
        matches = [chunk for chunk in self.chunks if chunk.tag == tag]
        return matches[occurrence] if 0 <= occurrence < len(matches) else None

    def require_chunk(self, tag: str) -> Chunk:
        chunk = self.get_chunk(tag)
        if not chunk:
            raise PUDFormatError(f"Required chunk {tag!r} is missing.")
        return chunk

    def set_chunk(self, tag: str, data: bytes | bytearray, occurrence: int = 0) -> None:
        matches = self.chunk_indices(tag)
        if 0 <= occurrence < len(matches):
            self.chunks[matches[occurrence]].data = bytearray(data)
            return
        tag_bytes = tag.encode("ascii", "strict")
        if len(tag_bytes) != 4:
            raise ValueError("Chunk tags must be exactly four ASCII bytes.")
        insert_at = len(self.chunks)
        sign_indices = self.chunk_indices("SIGN")
        if sign_indices:
            insert_at = sign_indices[0]
        self.chunks.insert(insert_at, Chunk(tag_bytes, bytearray(data)))

    def remove_chunk_at(self, index: int) -> Chunk:
        return self.chunks.pop(index)

    def move_chunk(self, index: int, delta: int) -> int:
        new_index = max(0, min(len(self.chunks) - 1, index + delta))
        if new_index == index:
            return index
        chunk = self.chunks.pop(index)
        self.chunks.insert(new_index, chunk)
        return new_index

    @property
    def dimensions(self) -> tuple[int, int]:
        raw = bytes(self.require_chunk("DIM ").data)
        if len(raw) < 4:
            raise PUDFormatError("DIM chunk is shorter than four bytes.")
        return struct.unpack_from("<HH", raw)

    def _require_grid_dimensions(self) -> tuple[int, int]:
        """Check the on-disk size before using it to allocate a map layer."""
        width, height = self.dimensions
        if not all(MIN_MAP_DIMENSION <= size <= MAX_MAP_DIMENSION for size in (width, height)):
            raise PUDFormatError(
                f"Map dimensions {width}×{height} are outside the supported range "
                f"of {MIN_MAP_DIMENSION}–{MAX_MAP_DIMENSION} tiles per axis."
            )
        return width, height

    def set_dimensions(self, width: int, height: int, fill_tile: int = 0x70) -> None:
        if not (MIN_MAP_DIMENSION <= width <= MAX_MAP_DIMENSION):
            raise ValueError(
                f"Map width must be between {MIN_MAP_DIMENSION} and {MAX_MAP_DIMENSION}."
            )
        if not (MIN_MAP_DIMENSION <= height <= MAX_MAP_DIMENSION):
            raise ValueError(
                f"Map height must be between {MIN_MAP_DIMENSION} and {MAX_MAP_DIMENSION}."
            )
        old_w, old_h = self.dimensions
        old_terrain = self.terrain
        old_sqm = self.grid_words("SQM ", default=1)
        old_oil = self.grid_bytes("OILM", default=0)
        old_regm = self.grid_words("REGM", default=0x4000)

        self.set_chunk("DIM ", struct.pack("<HH", width, height))

        def resize_grid(old: list[int], default: int) -> list[int]:
            new = [default] * (width * height)
            copy_w = min(old_w, width)
            copy_h = min(old_h, height)
            for y in range(copy_h):
                old_start = y * old_w
                new_start = y * width
                new[new_start:new_start + copy_w] = old[old_start:old_start + copy_w]
            return new

        self.terrain = resize_grid(old_terrain, fill_tile)
        self.set_grid_words("SQM ", resize_grid(old_sqm, 1))
        self.set_grid_bytes("OILM", resize_grid(old_oil, 0))
        self.set_grid_words("REGM", resize_grid(old_regm, 0x4000))

        # Remove units that no longer fit.
        self.units = [u for u in self.units if u.x < width and u.y < height]

    @property
    def description(self) -> str:
        chunk = self.get_chunk("DESC")
        if not chunk:
            return ""
        return bytes(chunk.data).split(b"\0", 1)[0].decode("latin-1", "replace")

    @description.setter
    def description(self, value: str) -> None:
        existing = self.get_chunk("DESC")
        length = len(existing.data) if existing else 32
        encoded = value.encode("latin-1", "replace")[:max(0, length - 1)]
        self.set_chunk("DESC", encoded + b"\0" + b"\0" * (length - len(encoded) - 1))

    @property
    def era(self) -> int:
        chunk = self.require_chunk("ERA ")
        return struct.unpack_from("<H", chunk.data)[0] if len(chunk.data) >= 2 else 0

    @era.setter
    def era(self, value: int) -> None:
        self.set_chunk("ERA ", struct.pack("<H", value & 0xFFFF))

    @property
    def erax(self) -> Optional[int]:
        chunk = self.get_chunk("ERAX")
        if not chunk or len(chunk.data) < 2:
            return None
        return struct.unpack_from("<H", chunk.data)[0]

    @property
    def effective_era(self) -> int:
        return self.erax if self.erax is not None else self.era

    @erax.setter
    def erax(self, value: Optional[int]) -> None:
        if value is None:
            indices = self.chunk_indices("ERAX")
            if indices:
                self.remove_chunk_at(indices[0])
            return
        self.set_chunk("ERAX", struct.pack("<H", value & 0xFFFF))

    @property
    def terrain(self) -> list[int]:
        width, height = self._require_grid_dimensions()
        chunk = self.require_chunk("MTXM")
        expected = width * height * 2
        raw = bytes(chunk.data)
        if len(raw) < expected:
            raw += b"\0" * (expected - len(raw))
        return list(struct.unpack_from(f"<{width * height}H", raw))

    @terrain.setter
    def terrain(self, values: Iterable[int]) -> None:
        width, height = self.dimensions
        values = list(values)
        if len(values) != width * height:
            raise ValueError(f"Terrain requires {width * height} values, got {len(values)}.")
        self.set_chunk("MTXM", struct.pack(f"<{len(values)}H", *(v & 0xFFFF for v in values)))

    def grid_words(self, tag: str, default: int = 0) -> list[int]:
        width, height = self._require_grid_dimensions()
        count = width * height
        chunk = self.get_chunk(tag)
        if not chunk:
            return [default] * count
        raw = bytes(chunk.data)
        if len(raw) < count * 2:
            raw += struct.pack("<H", default & 0xFFFF) * (count - len(raw) // 2)
        return list(struct.unpack_from(f"<{count}H", raw))

    def set_grid_words(self, tag: str, values: Iterable[int]) -> None:
        values = list(values)
        width, height = self.dimensions
        if len(values) != width * height:
            raise ValueError(f"{tag} requires {width * height} values.")
        self.set_chunk(tag, struct.pack(f"<{len(values)}H", *(v & 0xFFFF for v in values)))

    def grid_bytes(self, tag: str, default: int = 0) -> list[int]:
        width, height = self._require_grid_dimensions()
        count = width * height
        chunk = self.get_chunk(tag)
        if not chunk:
            return [default] * count
        raw = bytes(chunk.data)
        if len(raw) < count:
            raw += bytes([default & 0xFF]) * (count - len(raw))
        return list(raw[:count])

    def set_grid_bytes(self, tag: str, values: Iterable[int]) -> None:
        values = list(values)
        width, height = self.dimensions
        if len(values) != width * height:
            raise ValueError(f"{tag} requires {width * height} values.")
        self.set_chunk(tag, bytes(v & 0xFF for v in values))

    @property
    def udta(self) -> UDTAData:
        return UDTAData(self.require_chunk("UDTA").data)

    @udta.setter
    def udta(self, value: UDTAData | bytes | bytearray) -> None:
        self.set_chunk("UDTA", value.to_bytes() if isinstance(value, UDTAData) else bytes(value))

    @property
    def ugrd(self) -> UGRDData:
        return UGRDData(self.require_chunk("UGRD").data)

    @ugrd.setter
    def ugrd(self, value: UGRDData | bytes | bytearray) -> None:
        self.set_chunk("UGRD", value.to_bytes() if isinstance(value, UGRDData) else bytes(value))

    @property
    def units(self) -> list[UnitRecord]:
        chunk = self.get_chunk("UNIT")
        if not chunk:
            return []
        raw = bytes(chunk.data)
        usable = len(raw) - (len(raw) % UnitRecord.STRUCT.size)
        return [UnitRecord.from_bytes(raw, offset) for offset in range(0, usable, UnitRecord.STRUCT.size)]

    @units.setter
    def units(self, units: Iterable[UnitRecord]) -> None:
        self.set_chunk("UNIT", b"".join(unit.to_bytes() for unit in units))

    def player_bytes(self, tag: str) -> list[int]:
        chunk = self.get_chunk(tag)
        if not chunk:
            return [0] * 16
        return list(bytes(chunk.data[:16]).ljust(16, b"\0"))

    def set_player_bytes(self, tag: str, values: Iterable[int]) -> None:
        values = list(values)
        if len(values) != 16:
            raise ValueError("Player byte arrays require 16 values.")
        self.set_chunk(tag, bytes(v & 0xFF for v in values))

    def player_words(self, tag: str) -> list[int]:
        chunk = self.get_chunk(tag)
        if not chunk:
            return [0] * 16
        raw = bytes(chunk.data)
        if len(raw) < 32:
            raw += b"\0" * (32 - len(raw))
        return list(struct.unpack_from("<16H", raw))

    def set_player_words(self, tag: str, values: Iterable[int]) -> None:
        values = list(values)
        if len(values) != 16:
            raise ValueError("Player word arrays require 16 values.")
        self.set_chunk(tag, struct.pack("<16H", *(v & 0xFFFF for v in values)))

    def chunk_table(self) -> list[dict]:
        offset = 0
        rows = []
        for index, chunk in enumerate(self.chunks):
            rows.append({
                "index": index,
                "tag": chunk.tag,
                "offset": offset,
                "size": len(chunk.data),
                "sha1": hashlib.sha1(bytes(chunk.data)).hexdigest(),
            })
            offset += 8 + len(chunk.data)
        return rows

    def validate(self) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        tags = [chunk.tag for chunk in self.chunks]

        for tag in REQUIRED_CHUNKS:
            count = tags.count(tag)
            if count == 0:
                issues.append(ValidationIssue("error", "Missing required chunk.", tag))
            elif count > 1:
                issues.append(ValidationIssue("warning", f"Chunk occurs {count} times.", tag))

        try:
            width, height = self.dimensions
        except PUDFormatError as exc:
            issues.append(ValidationIssue("error", str(exc), "DIM "))
            return issues

        width_supported = MIN_MAP_DIMENSION <= width <= MAX_MAP_DIMENSION
        height_supported = MIN_MAP_DIMENSION <= height <= MAX_MAP_DIMENSION
        if not width_supported:
            issues.append(ValidationIssue(
                "error",
                f"Width {width} is outside PUD Studio's supported range "
                f"{MIN_MAP_DIMENSION}-{MAX_MAP_DIMENSION}.",
                "DIM ",
            ))
        elif width not in MAP_SIZE_PRESETS:
            issues.append(ValidationIssue(
                "warning",
                f"Unusual width {width}; recommended sizes are "
                + "/".join(str(value) for value in MAP_SIZE_PRESETS)
                + ".",
                "DIM ",
            ))

        if not height_supported:
            issues.append(ValidationIssue(
                "error",
                f"Height {height} is outside PUD Studio's supported range "
                f"{MIN_MAP_DIMENSION}-{MAX_MAP_DIMENSION}.",
                "DIM ",
            ))
        elif height not in MAP_SIZE_PRESETS:
            issues.append(ValidationIssue(
                "warning",
                f"Unusual height {height}; recommended sizes are "
                + "/".join(str(value) for value in MAP_SIZE_PRESETS)
                + ".",
                "DIM ",
            ))

        if width_supported and height_supported and max(width, height) > CLASSIC_MAP_DIMENSION:
            issues.append(ValidationIssue(
                "warning",
                "Extended map size: PUD Studio supports editing and saving this map, "
                "but runtimes limited to classic 128x128 maps may reject it.",
                "DIM ",
            ))

        expected_sizes = {
            "MTXM": width * height * 2,
            "SQM ": width * height * 2,
            "OILM": width * height,
            "REGM": width * height * 2,
            "OWNR": 16,
            "SIDE": 16,
            "AIPL": 16,
            "SGLD": 32,
            "SLBR": 32,
            "SOIL": 32,
        }
        for tag, expected in expected_sizes.items():
            chunk = self.get_chunk(tag)
            if chunk and len(chunk.data) != expected:
                issues.append(ValidationIssue(
                    "error",
                    f"Expected {expected} bytes for {width}x{height}, found {len(chunk.data)}.",
                    tag,
                ))

        # Detect the Beta 0.20 tree/rock region bug without requiring game assets.
        # Forest solids are 0x70-0x7F and forest/ground transitions use group 0x07.
        # Mountain solids are 0x80-0x8F and mountain/coast transitions use group 0x04.
        if width_supported and height_supported and self.get_chunk("MTXM") is not None:
            terrain = self.terrain
            sqm = self.grid_words("SQM ", default=1)
            regm = self.grid_words("REGM", default=0x4000)
            swapped_tree = sum(1 for value in regm if value == 0xFEFF)
            swapped_rock = sum(1 for value in regm if value == 0xFDFF)
            bad_forest = 0
            bad_rock = 0
            for tile_id, sqm_value, regm_value in zip(terrain, sqm, regm):
                forest_tile = 0x70 <= tile_id <= 0x7F or (tile_id >> 8) == 0x07
                rock_tile = 0x80 <= tile_id <= 0x8F or (tile_id >> 8) == 0x04
                if forest_tile and (sqm_value != 0x0081 or regm_value != 0xFFFE):
                    bad_forest += 1
                elif rock_tile and (sqm_value != 0x0081 or regm_value != 0xFFFD):
                    bad_rock += 1
            if swapped_tree or swapped_rock:
                issues.append(ValidationIssue(
                    "warning",
                    f"Found byte-swapped special regions: {swapped_tree} tree and "
                    f"{swapped_rock} rock cells. Trees may not be harvestable.",
                    "REGM",
                ))
            if bad_forest or bad_rock:
                issues.append(ValidationIssue(
                    "warning",
                    f"Terrain/gameplay mismatch: {bad_forest} forest and {bad_rock} rock "
                    "tiles are not fully blocked. Use Tools -> Repair Tree / Rock Gameplay Flags.",
                    "SQM ",
                ))
            bad_dark_grass = sum(
                1 for tile_id, sqm_value in zip(terrain, sqm)
                if (0x60 <= tile_id <= 0x6F or (tile_id >> 8) == 0x06)
                and sqm_value != 0x0001
            )
            if bad_dark_grass:
                issues.append(ValidationIssue(
                    "warning",
                    f"Found {bad_dark_grass} dark-grass cells that are not buildable. "
                    "Use Tools -> Repair Dark Grass Buildability.",
                    "SQM ",
                ))

        udta_chunk = self.get_chunk("UDTA")
        if udta_chunk and len(udta_chunk.data) != UDTAData.SIZE:
            issues.append(ValidationIssue("error", f"Expected {UDTAData.SIZE} bytes, found {len(udta_chunk.data)}.", "UDTA"))

        ugrd_chunk = self.get_chunk("UGRD")
        if ugrd_chunk and len(ugrd_chunk.data) != UGRDData.SIZE:
            issues.append(ValidationIssue("error", f"Expected {UGRDData.SIZE} bytes, found {len(ugrd_chunk.data)}.", "UGRD"))

        unit_chunk = self.get_chunk("UNIT")
        if unit_chunk and len(unit_chunk.data) % 8:
            issues.append(ValidationIssue("error", "UNIT size is not a multiple of eight.", "UNIT"))

        starts_by_owner: dict[int, int] = {}
        seen_records: set[tuple[int, int, int, int, int]] = set()
        for index, unit in enumerate(self.units):
            if unit.x >= width or unit.y >= height:
                issues.append(ValidationIssue(
                    "error",
                    f"Record {index} lies outside the map at ({unit.x},{unit.y}).",
                    "UNIT",
                ))
            if unit.owner > 15:
                issues.append(ValidationIssue("error", f"Record {index} has owner {unit.owner}.", "UNIT"))
            key = (unit.x, unit.y, unit.type_id, unit.owner, unit.data)
            if key in seen_records:
                issues.append(ValidationIssue("warning", f"Record {index} duplicates an earlier unit exactly.", "UNIT"))
            seen_records.add(key)
            if unit.type_id in (0x5E, 0x5F):
                starts_by_owner[unit.owner] = starts_by_owner.get(unit.owner, 0) + 1

        owners = self.player_bytes("OWNR")
        for player, controller in enumerate(owners):
            if controller in (4, 5) and starts_by_owner.get(player, 0) == 0:
                issues.append(ValidationIssue(
                    "warning",
                    f"Active player {player} has no explicit start-location UNIT record.",
                    "UNIT",
                ))
            if starts_by_owner.get(player, 0) > 1:
                issues.append(ValidationIssue(
                    "warning",
                    f"Player {player} has {starts_by_owner[player]} start-location records.",
                    "UNIT",
                ))

        if self.trailing:
            issues.append(ValidationIssue("info", f"Preserving {len(self.trailing)} trailing byte(s) after final chunk."))

        if not issues:
            issues.append(ValidationIssue("info", "No structural problems detected."))
        return issues

    def analysis_summary(self, unit_names: Optional[dict[int, str]] = None) -> dict:
        unit_names = unit_names or {}
        width, height = self._require_grid_dimensions()
        terrain = self.terrain
        units = self.units
        unit_counts: dict[str, int] = {}
        for unit in units:
            name = unit_names.get(unit.type_id, f"Type 0x{unit.type_id:02X}")
            unit_counts[name] = unit_counts.get(name, 0) + 1
        return {
            "path": str(self.source_path) if self.source_path else None,
            "sha256": self.sha256(),
            "description": self.description,
            "dimensions": [width, height],
            "era": self.era,
            "erax": self.erax,
            "chunk_count": len(self.chunks),
            "chunks": self.chunk_table(),
            "unique_tile_ids": len(set(terrain)),
            "unit_count": len(units),
            "unit_counts": dict(sorted(unit_counts.items())),
            "controllers": self.player_bytes("OWNR"),
            "sides": self.player_bytes("SIDE"),
            "gold": self.player_words("SGLD"),
            "lumber": self.player_words("SLBR"),
            "oil": self.player_words("SOIL"),
            "validation": [issue.__dict__ for issue in self.validate()],
        }


def deterministic_color(value: int) -> tuple[int, int, int]:
    hue = ((value * 0.6180339887498949) % 1.0)
    saturation = 0.45 + ((value >> 3) & 7) / 20.0
    brightness = 0.50 + ((value >> 6) & 7) / 20.0
    r, g, b = colorsys.hsv_to_rgb(hue, min(saturation, 0.9), min(brightness, 0.95))
    return int(r * 255), int(g * 255), int(b * 255)


FALLBACK_TERRAIN_COLORS = {
    "light_water": (62, 126, 163),
    "dark_water": (39, 83, 139),
    "light_coast": (182, 157, 105),
    "dark_coast": (148, 111, 78),
    "light_ground": (106, 145, 74),
    "dark_ground": (75, 114, 57),
    "forest": (43, 91, 59),
    "mountains": (119, 126, 131),
    "human_wall": (154, 160, 170),
    "orc_wall": (131, 99, 85),
}


def deterministic_tile(tile_id: int, size: int):
    if Image is None:
        return None
    material = GameTileset.material_from_tile_id(tile_id)
    color = FALLBACK_TERRAIN_COLORS.get(material)
    if color is None:
        color = deterministic_color(tile_id)
    else:
        shade = (tile_id & 0xF) - 7
        color = tuple(channel + shade for channel in color)
    image = Image.new("RGB", (size, size), color)
    if ImageDraw and size >= 16:
        draw = ImageDraw.Draw(image)
        text = f"{tile_id:04X}"
        draw.rectangle((0, size - 9, size, size), fill=(0, 0, 0))
        draw.text((1, size - 9), text[-4:], fill=(255, 255, 255))
    return image


def render_layer(
    pud: PUDFile,
    layer: str,
    tile_pixels: int,
    atlas: Optional[object] = None,
    *,
    tile_bounds: tuple[int, int, int, int] | None = None,
):
    """Render the full layer or a tile rectangle with exclusive right/bottom edges."""
    if Image is None:
        raise RuntimeError("Pillow is required for map rendering.")
    width, height = pud._require_grid_dimensions()
    left, top, right, bottom = tile_bounds if tile_bounds is not None else (0, 0, width, height)
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError("Render bounds must fit inside the map.")
    tile_size = (tile_pixels, tile_pixels)
    if layer == "SQM Pathing":
        values = pud.grid_words("SQM ")
    elif layer == "Oil Map":
        values = pud.grid_bytes("OILM")
    elif layer == "Region Map":
        values = pud.grid_words("REGM")
    else:
        values = pud.terrain
    result = Image.new("RGB", ((right - left) * tile_pixels, (bottom - top) * tile_pixels))

    def tile_for(value):
        if layer == "Terrain":
            return atlas.tile(value, tile_pixels) if atlas else deterministic_tile(value, tile_pixels)
        if layer == "Buildability":
            if atlas is None or not hasattr(atlas, "tile_corner_materials"):
                return deterministic_tile(value, tile_pixels)
            materials = set(atlas.tile_corner_materials(value))
            if materials == {"light_ground"}:
                color = (38, 176, 74)
            elif materials <= {"light_ground", "dark_ground"}:
                color = (190, 142, 48)
            elif materials <= {"light_water", "dark_water"}:
                color = (40, 98, 190)
            elif materials & {"light_water", "dark_water", "light_coast", "dark_coast"}:
                color = (68, 174, 190)
            elif materials & {"forest", "mountains", "human_wall", "orc_wall"}:
                color = (176, 54, 50)
            else:
                color = (110, 110, 110)
        elif layer == "Oil Map":
            shade = value & 0xFF
            color = (shade, shade, shade)
        else:
            color = deterministic_color(value)
        return Image.new("RGB", tile_size, color)

    cache: dict[int, object] = {}
    for local_y, y in enumerate(range(top, bottom)):
        row_start = y * width
        for local_x, value in enumerate(values[row_start + left:row_start + right]):
            tile = cache.get(value)
            if tile is None:
                tile = cache[value] = tile_for(value)
            result.paste(tile, (local_x * tile_pixels, local_y * tile_pixels))
    return result
