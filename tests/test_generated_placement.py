from pathlib import Path
import unittest

from pudstudio.map_generator import MapGenerationOptions, ProceduralMapGenerator
from pudstudio.pud_core import PUDFile, UnitRecord


HALL_TYPES = {0x4A, 0x4B, 0x58, 0x59, 0x5A, 0x5B}
GOLD_MINE = 0x5C
OIL_PATCH = 0x5D


def hall_mine_gap(hall, mine):
    return max(
        mine.x - (hall.x + 4),
        hall.x - (mine.x + 3),
        mine.y - (hall.y + 4),
        hall.y - (mine.y + 3),
    )


class GeneratedPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        template = Path(__file__).resolve().parents[1] / "pudstudio" / "defaults" / "blank_template.pud"
        cls.unit_data = PUDFile.load(template).udta

    def generate(self, options, *, size=(64, 64), existing_units=()):
        return ProceduralMapGenerator(
            *size,
            options,
            footprint_for=lambda type_id: self.unit_data.get_pair("unit_size", type_id),
            existing_units=existing_units,
        ).generate()

    def assert_hall_mine_clearance(self, halls, mines):
        for hall in halls:
            for mine in mines:
                with self.subTest(hall=(hall.x, hall.y), mine=(mine.x, mine.y)):
                    self.assertGreaterEqual(hall_mine_gap(hall, mine), 3)

    def test_starting_halls_mines_and_oil_follow_game_placement(self):
        result = self.generate(MapGenerationOptions(
            seed=1, starting_base_style="Hall only", mine_distance=4, neutral_mines=4, oil_patches=4,
        ))
        halls = [unit for unit in result.units if unit.type_id in HALL_TYPES]
        mines = [unit for unit in result.units if unit.type_id == GOLD_MINE]
        oil = [unit for unit in result.units if unit.type_id == OIL_PATCH]
        self.assertEqual(len(halls), 2)
        self.assertEqual(len(mines), 6)
        self.assertEqual(len(oil), 4)
        self.assert_hall_mine_clearance(halls, mines)
        for patch in oil:
            with self.subTest(oil=(patch.x, patch.y)):
                self.assertEqual((patch.x % 2, patch.y % 2), (1, 1))

    def test_generated_placements_respect_preserved_hall_and_mine(self):
        existing_hall = UnitRecord(8, 35, 0x4A, 0, 0)
        existing_mine = UnitRecord(57, 28, GOLD_MINE, 15, 0)
        result = self.generate(
            MapGenerationOptions(seed=1, starting_base_style="Hall only", mine_distance=4, neutral_mines=4),
            existing_units=[existing_hall, existing_mine],
        )
        halls = [unit for unit in result.units if unit.type_id in HALL_TYPES]
        mines = [unit for unit in result.units if unit.type_id == GOLD_MINE]
        self.assertTrue(halls)
        self.assertTrue(mines)
        self.assert_hall_mine_clearance(halls, [existing_mine])
        self.assert_hall_mine_clearance([existing_hall], mines)

    def test_fallback_creates_water_for_oil_on_odd_coordinates(self):
        options = MapGenerationOptions(
            seed=1,
            player_count=1,
            water_percent=0,
            forest_percent=0,
            minimum_forest_tiles_per_player=0,
            mountain_percent=0,
            dark_ground_percent=0,
            mines_per_player=0,
            neutral_mines=0,
            oil_patches=1,
        )
        width, height = self.unit_data.get_pair("unit_size", OIL_PATCH)
        for size in ((64, 64), (9, 32), (32, 9)):
            with self.subTest(size=size):
                result = self.generate(options, size=size)
                oil = [unit for unit in result.units if unit.type_id == OIL_PATCH]
                self.assertEqual(len(oil), 1)
                patch = oil[0]
                self.assertEqual((patch.x % 2, patch.y % 2), (1, 1))
                for y in range(patch.y, patch.y + height):
                    for x in range(patch.x, patch.x + width):
                        self.assertIn(result.materials[y * size[0] + x], {"light_water", "dark_water"})
