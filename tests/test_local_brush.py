import unittest
from unittest.mock import patch
from pudstudio.terrain_autotile import paint_lattice_with_bands
from pudstudio.game_assets import GameTileset
from pudstudio.map_generator import MapGenerationOptions, ProceduralMapGenerator
from pudstudio.map_tools import generated_terrain_issue
from pudstudio.pud_core import UnitRecord

class LocalBrushTests(unittest.TestCase):
    def test_inland_stroke_does_not_rebuild_distant_water(self):
        grid=[["light_ground"]*129 for _ in range(129)]
        for y in range(55,80):
            for x in range(60,90):grid[y][x]="dark_water"
        before=[r[:] for r in grid]
        with patch("pudstudio.terrain_autotile.repair_water_ground_bands",side_effect=AssertionError("Global shoreline rewrite")):
            changed=paint_lattice_with_bands(grid,{(4,4),(5,4),(4,5),(5,5)},"forest",repair_shores=False)
        self.assertTrue(changed)
        self.assertEqual(grid[40:],before[40:])
        self.assertTrue(all(x<20 and y<20 for x,y in changed))

    def test_seed_changes_eight_player_starts(self):
        def starts(seed):return ProceduralMapGenerator(128,128,MapGenerationOptions(seed=seed,player_count=8,start_layout="Corners / edges",classic_battlefield=True))._start_positions()
        self.assertEqual(starts(42),starts(42))
        self.assertNotEqual(starts(42),starts(43))
        self.assertEqual(len(set(starts(43))),8)

    def test_mine_full_footprint_rejects_mud(self):
        u=UnitRecord(2,2,0x5c,15,0)
        t=[0x50]*64;t[4*8+4]=0x30
        self.assertIsNotNone(generated_terrain_issue(u,8,8,t,lambda _: (3,3),lambda _:0))
        t[4*8+4]=0x50
        self.assertIsNone(generated_terrain_issue(u,8,8,t,lambda _: (3,3),lambda _:0))

    def test_smart_coast_uses_light_mud_not_dark_transition(self):
        from unittest.mock import Mock
        a=Mock()
        a.choose_tile_for_corners.return_value=0x330
        a.choose_solid.return_value=0x30
        self.assertEqual(GameTileset.choose_smart_tile(a,("dark_coast","light_coast","dark_coast","light_coast"),3,3),0x30)
        a.choose_solid.assert_called_once_with("light_coast",3,3,False)
