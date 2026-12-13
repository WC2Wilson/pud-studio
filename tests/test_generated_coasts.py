import unittest
from collections import Counter
from pudstudio.map_generator import MapGenerationOptions, ProceduralMapGenerator
from pudstudio.game_assets import GameTileset

class GeneratedCoastTests(unittest.TestCase):
    def test_light_mud_only_and_water_edges_remain(self):
        for seed in (1, 42, 2026):
            for compact in (True, False):
                with self.subTest(seed=seed, compact=compact):
                    result = ProceduralMapGenerator(64, 48, MapGenerationOptions(
                        seed=seed, water_percent=35, compact_shores=compact,
                        minimum_forest_tiles_per_player=0, guarantee_connected_starts=False,
                    )).generate()
                    self.assertTrue(any(t >> 8 == 2 for t in result.terrain))
                    self.assertTrue(any(0x30 <= t <= 0x3f for t in result.terrain))
                    self.assertFalse(any(0x40 <= t <= 0x4f or t >> 8 == 3 for t in result.terrain))
                    self.assertTrue(all(GameTileset.known_tile_corner_materials(t) for t in result.terrain))

    def test_progress_and_reproducible_seed(self):
        options = MapGenerationOptions(seed=17, quality_attempts=2)
        events = []
        a = ProceduralMapGenerator(48, 48, options).generate(progress=lambda i,n: events.append((i,n)))
        b = ProceduralMapGenerator(48, 48, options).generate()
        self.assertEqual(events, [(1,2),(2,2)])
        self.assertEqual(a.terrain, b.terrain)
        self.assertEqual(a.units, b.units)

    def test_final_tile_connectivity_detects_forest_transition_barrier(self):
        g = ProceduralMapGenerator(8,8,MapGenerationOptions())
        tiles = [0x50]*64
        for y in range(8):
            tiles[y*8+4] = 0x700
        self.assertFalse(g._final_tile_connectivity(tiles,[(2,3),(6,3)]))
        tiles[4*8+4] = 0x50
        self.assertTrue(g._final_tile_connectivity(tiles,[(2,3),(6,3)]))

    def test_generated_water_uses_stock_variants(self):
        for natural in (True, False):
            g=ProceduralMapGenerator(32,32,MapGenerationOptions(seed=42,natural_tile_variants=natural))
            g.grid=["dark_water"]*1024
            tiles=set(g._terrain())
            self.assertEqual(tiles, set(range(0x20,0x24)) if natural else {0x20})

    def test_mutated_resource_amounts_are_valid(self):
        from pudstudio.generator_randomize import randomized_generation_values, mutate_generation_values
        for seed in range(40):
            current=randomized_generation_values(seed,"Wild")
            result=mutate_generation_values(current,seed+100,"Balanced",intensity=25)
            self.assertEqual(result["gold_amount"] % 2500,0)
            self.assertEqual(result["oil_amount"] % 2500,0)

    def test_generated_water_avoids_broken_hd_transition(self):
        for seed in (1,42,2026):
            result=ProceduralMapGenerator(64,64,MapGenerationOptions(seed=seed,water_percent=35)).generate()
            self.assertFalse(any(t in (0x160,0x161,0x130) for t in result.terrain))
            self.assertTrue(any(t>>8==1 for t in result.terrain))
            self.assertTrue(any(0x20<=t<=0x23 for t in result.terrain))
            self.assertTrue(any(t>>8==2 for t in result.terrain))

    def test_repair_changes_only_water_nodes_and_is_idempotent(self):
        grid=[["dark_water","dark_water","light_water"],
              ["dark_water","light_water","light_water"],
              ["dark_water","dark_water","light_water"],
              ["light_coast","light_coast","light_ground"]]
        ProceduralMapGenerator._repair_generated_water_corners(grid)
        self.assertEqual(grid[-1],["light_coast","light_coast","light_ground"])
        before=[r[:] for r in grid]
        ProceduralMapGenerator._repair_generated_water_corners(grid)
        self.assertEqual(grid,before)

    def test_two_separate_lakes_get_one_shore_each(self):
        g=ProceduralMapGenerator(48,32,MapGenerationOptions(seed=7))
        for y in range(8,24):
            for x in range(4,18):
                g.grid[y*48+x]="dark_water"
        for y in range(10,17):
            for x in range(31,38):
                g.grid[y*48+x]="light_water"
        # Simulate a stale outer ring left by a prior normalization.
        for y in range(3,29):
            g.grid[y*48+24]="light_coast"
        g._normalize_feature_edges()
        for y in range(3,29):g.grid[y*48+24]="light_coast"
        tiles=g._terrain()
        self.assertTrue(all(0x50<=tiles[y*48+24]<=0x5f for y in range(5,27)))
        self.assertTrue(any(t>>8==2 for t in tiles))
        self.assertTrue(any(0x20<=t<=0x23 for t in tiles))
        self.assertTrue(all(0x10<=tiles[y*48+x]<=0x13 or 0x20<=tiles[y*48+x]<=0x23 or tiles[y*48+x]>>8==1 for y in range(12,15) for x in range(33,36)))

    def test_classic_battlefield_has_dirt_routes_and_resources(self):
        opts=MapGenerationOptions(seed=42,classic_battlefield=True,water_percent=0,forest_percent=34,mountain_percent=5,quality_attempts=2)
        g=ProceduralMapGenerator(64,64,opts).generate()
        self.assertTrue(any(0x30<=t<=0x3f for t in g.terrain))
        self.assertTrue(any(t>>8==4 for t in g.terrain))
        self.assertTrue(g.counts["connected_starts"])
        self.assertFalse(any(t>>8==2 for t in g.terrain))
