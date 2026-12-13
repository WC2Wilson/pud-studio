import unittest
from types import SimpleNamespace
from pudstudio.map_tools import remap_terrain_for_era
from pudstudio.game_assets import GameTileset

class EraConversionTests(unittest.TestCase):
    def test_swamp_variants_remap_without_changing_geometry(self):
        source=[0x14,0x24,0x33,0x43,0x53,0x63,0x70,0x338,0x44b]
        available={0x10,0x20,0x30,0x40,0x50,0x60,0x70,0x330,0x440}
        dest=SimpleNamespace(can_decode=lambda t:t in available)
        result=remap_terrain_for_era(source,dest)
        self.assertEqual(result,[0x10,0x20,0x30,0x40,0x50,0x60,0x70,0x330,0x440])
        for a,b in zip(source,result):
            self.assertEqual(GameTileset.known_tile_corner_materials(a),GameTileset.known_tile_corner_materials(b))
            self.assertEqual(GameTileset.movement_values_for_tile(a),GameTileset.movement_values_for_tile(b))
        self.assertEqual(source[4],0x53)
    def test_unrepresentable_shape_rejected(self):
        with self.assertRaises(ValueError):
            remap_terrain_for_era([0x338],SimpleNamespace(can_decode=lambda t:t==0x320))
