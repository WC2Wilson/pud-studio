import json
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from pudstudio.game_assets import (
    ERA_NAMES,
    HD_TILESET_CANDIDATES,
    LOOSE_TILESET_CANDIDATES,
    SHAPE_TO_MASK,
    TRANSITION_PAIRS,
    GameAssetManager,
    GameTileset,
)
from pudstudio.map_tools import dominant_tile_material, material_grid


class TransitionOrderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self._write_asset_pack()

    def _write_asset_pack(self):
        # Give the water tiles misleading colors while keeping normal PUD IDs.
        size = 32
        red, blue = (235, 20, 20), (20, 20, 235)
        frames = Image.new("RGB", (4 * size, size))
        frames.paste(red, (0, 0, size, size))
        frames.paste(blue, (size, 0, 2 * size, size))
        frames.paste(red, (2 * size, 0, 3 * size, size))
        frames.paste(blue, (2 * size, 0, 2 * size + size // 2, size // 2))
        frames.paste(blue, (3 * size, 0, 4 * size, size))
        frames.paste(red, (3 * size, 0, 3 * size + size // 2, size // 2))
        atlas = {"frames": {
            f"frame_{index}": {"frame": {"x": index * size, "y": 0, "w": size, "h": size}}
            for index in range(4)
        }}

        # Model the retail layout with sixteen reserved blank VX4 records.
        upper_left_cells = (0, 1, 4, 5)
        vx4 = b"".join((
            bytes(16 * 32),
            struct.pack("<H", 4) * 16,
            struct.pack("<H", 8) * 16,
            struct.pack("<16H", *(8 if index in upper_left_cells else 4 for index in range(16))),
            struct.pack("<16H", *(4 if index in upper_left_cells else 8 for index in range(16))),
        ))
        vr4 = b"".join(bytes([index]) * 64 for index in range(3))
        palette = bytes(channel >> 2 for color in ((0, 0, 0), red, blue) for channel in color) + bytes(759)
        cv4 = bytearray(42 * (max(TRANSITION_PAIRS) * 16 + 16))
        for group in TRANSITION_PAIRS:
            for shape in SHAPE_TO_MASK:
                struct.pack_into("<H", cv4, 42 * (group * 16 + shape), 16)
        for tile_id, record in ((0x20, 16), (0x10, 17), (0x100, 18), (0x1D0, 19)):
            struct.pack_into("<H", cv4, 42 * (tile_id >> 4), record)

        hd_folder = self.root / "Data" / "Art" / "hd" / "bgs"
        hd_folder.mkdir(parents=True)
        for era in ERA_NAMES:
            folder, stem = LOOSE_TILESET_CANDIDATES[era][0]
            classic_folder = self.root / "Data" / "Art" / "bgs" / folder
            classic_folder.mkdir(parents=True)
            for extension, data in (("ppl", palette), ("vx4", vx4), ("vr4", vr4), ("cv4", cv4)):
                (classic_folder / f"{stem}.{extension}").write_bytes(data)
            hd_stem, _ = HD_TILESET_CANDIDATES[era]
            frames.save(hd_folder / f"{hd_stem}.png")
            (hd_folder / f"{hd_stem}.json").write_text(json.dumps(atlas), encoding="utf-8")

    def test_stock_transitions_use_documented_order_in_all_eras(self):
        assets = GameAssetManager(self.root / "settings.json")
        self.assertEqual(assets.configure(self.root).available_eras, tuple(ERA_NAMES))

        for era in ERA_NAMES:
            atlas = assets.load_tileset(era)
            self.addCleanup(atlas._atlas_image.close)
            for group, (first, second) in TRANSITION_PAIRS.items():
                with self.subTest(era=era, group=group):
                    self.assertFalse(atlas.transition_is_inverted(group))
                    for shape, mask in SHAPE_TO_MASK.items():
                        corners = tuple(first if mask & bit else second for bit in (8, 4, 2, 1))
                        tile_id = (group << 8) | (shape << 4)
                        self.assertEqual(atlas.choose_tile_for_corners(corners, 0, 0), tile_id)
                        self.assertEqual(atlas.tile_corner_materials(tile_id), corners)

    def test_custom_tileset_can_opt_into_color_calibration(self):
        assets = GameAssetManager(self.root / "settings.json", detect_transition_inversion=True)
        assets.configure(self.root)
        atlas = assets.load_tileset(3)
        self.addCleanup(atlas._atlas_image.close)

        self.assertTrue(atlas.transition_is_inverted(1))
        corners = ("dark_water", "light_water", "light_water", "light_water")
        self.assertEqual(atlas.choose_tile_for_corners(corners, 0, 0), 0x1D0)
        self.assertEqual(atlas.tile_corner_materials(0x1D0), corners)

    def test_classic_tileset_has_the_same_explicit_opt_in(self):
        folder, stem = LOOSE_TILESET_CANDIDATES[0][0]
        classic_folder = self.root / "Data" / "Art" / "bgs" / folder
        tables = [(classic_folder / f"{stem}.{ext}").read_bytes() for ext in ("ppl", "vx4", "vr4", "cv4")]
        standard = GameTileset(0, *tables, "Synthetic classic terrain")
        custom = GameTileset(0, *tables, "Synthetic custom terrain", detect_transition_inversion=True)

        self.assertFalse(standard.transition_is_inverted(1))
        self.assertTrue(custom.transition_is_inverted(1))


class AssetlessAuditMaterialTests(unittest.TestCase):
    def test_stock_transitions_and_walls_are_classified_without_art(self):
        self.assertEqual(
            material_grid([0x50, 0x700, 0x760, 0x120, 0x1B0, 0x805, 0x975, 0x7F0, 0xA40]),
            [
                "light_ground", "light_ground", "forest", "dark_water", "light_water",
                "human_wall", "orc_wall", "unknown", "unknown",
            ],
        )

    def test_material_grid_reuses_the_atlas_result_for_identical_tiles(self):
        class Atlas:
            def __init__(self):
                self.calls = []

            def tile_corner_materials(self, tile_id):
                self.calls.append(tile_id)
                return ("forest",) * 4

        atlas = Atlas()
        self.assertEqual(material_grid([0x700, 0x760, 0x700], atlas), ["forest"] * 3)
        self.assertEqual(atlas.calls, [0x700, 0x760])
        self.assertEqual(dominant_tile_material(None, 0x700), "light_ground")


if __name__ == "__main__":
    unittest.main()
