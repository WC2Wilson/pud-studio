from __future__ import annotations

from dataclasses import dataclass

from .game_assets import ERA_NAMES
from .pud_core import PUDFile, PUDFormatError


_GRID_FORMATS = (("MTXM", 2), ("SQM ", 2), ("REGM", 2), ("OILM", 1))


def _layer_size_issue(pud: PUDFile, cell_count: int) -> str | None:
    for tag, cell_bytes in _GRID_FORMATS:
        chunk = pud.get_chunk(tag)
        if chunk is None:
            return f"The {tag.strip()} layer is missing."
        expected = cell_count * cell_bytes
        if len(chunk.data) < expected:
            return f"The {tag.strip()} layer has {len(chunk.data):,} bytes and needs at least {expected:,}."
    return None


@dataclass(frozen=True)
class TerrainRegion:
    """A rectangle of packed terrain and gameplay cells from one tileset."""

    width: int
    height: int
    era: int
    layers: tuple[bytes, ...]

    def __post_init__(self):
        if self.width < 1 or self.height < 1:
            raise ValueError("The terrain region must have positive dimensions.")
        if not isinstance(self.layers, tuple) or len(self.layers) != len(_GRID_FORMATS):
            raise ValueError("The terrain region must contain four packed map layers.")
        for data, (tag, cell_bytes) in zip(self.layers, _GRID_FORMATS):
            if not isinstance(data, bytes) or len(data) != self.width * self.height * cell_bytes:
                raise ValueError(f"The region's {tag.strip()} layer does not match its dimensions.")

    @classmethod
    def copy_from(cls, pud: PUDFile, bounds: tuple[int, int, int, int]) -> TerrainRegion:
        """Copy the rectangle from left/top, excluding right/bottom."""
        map_width, map_height = pud.dimensions
        left, top, right, bottom = bounds
        if not (0 <= left < right <= map_width and 0 <= top < bottom <= map_height):
            raise ValueError("Select a nonempty terrain region inside the map.")
        issue = _layer_size_issue(pud, map_width * map_height)
        if issue:
            raise PUDFormatError(issue)

        layers = []
        for tag, cell_bytes in _GRID_FORMATS:
            data = pud.require_chunk(tag).data
            stride = map_width * cell_bytes
            layers.append(b"".join(
                data[row * stride + left * cell_bytes:row * stride + right * cell_bytes]
                for row in range(top, bottom)
            ))
        return cls(right - left, bottom - top, pud.effective_era, tuple(layers))

    def paste_issue(self, pud: PUDFile, x: int, y: int) -> str | None:
        """Check a proposed location without copying or changing map data."""
        try:
            map_width, map_height = pud.dimensions
            era = pud.effective_era
        except PUDFormatError as exc:
            return str(exc)
        if x < 0 or y < 0 or x + self.width > map_width or y + self.height > map_height:
            return f"The {self.width}×{self.height} terrain region does not fit at ({x}, {y})."
        if era != self.era:
            source = ERA_NAMES.get(self.era, f"ERA {self.era}")
            target = ERA_NAMES.get(era, f"ERA {era}")
            return f"Paste requires the same tileset. The copied region uses {source} and this map uses {target}."
        return _layer_size_issue(pud, map_width * map_height)

    def paste_updates(self, pud: PUDFile, x: int, y: int) -> dict[str, bytearray]:
        """Return new payloads for changed layers, leaving the map unchanged."""
        issue = self.paste_issue(pud, x, y)
        if issue:
            raise ValueError(issue)

        map_width, _ = pud.dimensions
        updates = {}
        for source, (tag, cell_bytes) in zip(self.layers, _GRID_FORMATS):
            destination = pud.require_chunk(tag).data
            source_stride = self.width * cell_bytes
            target_stride = map_width * cell_bytes
            replacement = None
            for row in range(self.height):
                source_start = row * source_stride
                target_start = (y + row) * target_stride + x * cell_bytes
                target_end = target_start + source_stride
                source_row = source[source_start:source_start + source_stride]
                if destination[target_start:target_end] != source_row:
                    if replacement is None:
                        replacement = bytearray(destination)
                    replacement[target_start:target_end] = source_row
            if replacement is not None:
                updates[tag] = replacement
        return updates
