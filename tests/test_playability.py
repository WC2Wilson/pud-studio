import unittest
from pathlib import Path
from pudstudio.playability import audit_playability
from pudstudio.pud_core import PUDFile, UnitRecord
from pudstudio.map_generator import MapGenerationOptions, ProceduralMapGenerator
from pudstudio.game_assets import GameTileset
from pudstudio.placement import PlacementChecker

class PlayabilityTests(unittest.TestCase):
    def test_buildings_can_block_an_otherwise_connected_route(self):
        w=h=12
        terrain=[0x50]*(w*h)
        walls=[UnitRecord(6,y,0x3A,0,0) for y in range(h)]
        starts=[(2,5),(9,5)]
        result=audit_playability(w,h,terrain,starts,walls,[[],[]],lambda i:(1,1))
        self.assertEqual([r.connected_players for r in result],[1,1])

    def test_mine_access_and_lumber_are_measured_on_final_tiles(self):
        w=h=16
        terrain=[0x50]*(w*h)
        for y in range(h):terrain[y*w+8]=0x700
        mine=UnitRecord(12,7,0x5C,15,0)
        result=audit_playability(w,h,terrain,[(3,7)],[mine],[[mine]],lambda i:(1,1))[0]
        self.assertEqual(result.reachable_mines,0)
        self.assertEqual(result.mine_walk,-1)
        self.assertEqual(result.reachable_trees,16)
        terrain[7*w+8]=0x50
        result=audit_playability(w,h,terrain,[(3,7)],[mine],[[mine]],lambda i:(1,1))[0]
        self.assertEqual(result.reachable_mines,1)
        self.assertGreater(result.mine_walk,0)

    def test_playable_skirmish_real_unit_footprints(self):
        template=PUDFile.load(Path(__file__).resolve().parents[1]/"pudstudio/defaults/blank_template.pud")
        opts=MapGenerationOptions(seed=42,player_count=4,water_percent=25,starting_base_style="Economy",workers_per_player=4,minimum_forest_tiles_per_player=40,quality_attempts=2)
        g=ProceduralMapGenerator(64,64,opts,footprint_for=lambda i:template.udta.get_pair("unit_size",i),movement_for=lambda i:template.udta.get("movement_type",i)).generate()
        self.assertEqual(g.critical_issues,0,g.warnings)
        self.assertEqual(sum(u.type_id in (2,3) for u in g.units),16)
        for row in g.playability:
            self.assertEqual(row.connected_players,4)
            self.assertGreaterEqual(row.reachable_mines,1)
            self.assertGreaterEqual(row.reachable_trees,40)
            self.assertGreaterEqual(row.building_sites,6)
            self.assertGreaterEqual(row.reachable_expansions,1)
        p=PUDFile.blank_from_template(template,64,64,0x50)
        p.terrain=g.terrain;p.units=list(g.units)
        grids=[GameTileset.movement_values_for_tile(t) for t in g.terrain]
        p.set_grid_words("SQM ",[a for a,b in grids]);p.set_grid_words("REGM",[b for a,b in grids])
        self.assertEqual(PlacementChecker(p,{}).findings(),[])

    def test_naval_basin_requires_maneuvering_room(self):
        g=ProceduralMapGenerator(32,32,MapGenerationOptions())
        def rect(x,y,w,h):
            return {yy*32+xx for yy in range(y,y+h) for xx in range(x,x+w)}
        self.assertFalse(g._naval_basin_usable(rect(2,2,6,6)))
        self.assertFalse(g._naval_basin_usable(rect(2,2,1,28)))
        self.assertTrue(g._naval_basin_usable(rect(2,2,8,8)))

    def test_automatic_oil_skips_small_decorative_lakes(self):
        g=ProceduralMapGenerator(32,32,MapGenerationOptions(oil_per_water_body=1,oil_patches=0),footprint_for=lambda i:(3,3))
        for y in range(2,8):
            for x in range(2,8):g.grid[y*32+x]="dark_water"
        for y in range(14,26):
            for x in range(14,26):g.grid[y*32+x]="dark_water"
        units=[]
        self.assertEqual(g._place_oil_patches(units),(1,1))
        self.assertEqual(len(units),1)
        self.assertGreaterEqual(units[0].x,14)

    def test_classic_duel_has_two_distinct_routes_and_verified_pads(self):
        template=PUDFile.load(Path(__file__).resolve().parents[1]/"pudstudio/defaults/blank_template.pud")
        opts=MapGenerationOptions(seed=42,player_count=2,water_percent=0,classic_battlefield=True,neutral_mines=3,quality_attempts=1)
        gen=ProceduralMapGenerator(64,64,opts,footprint_for=lambda i:template.udta.get_pair("unit_size",i))
        g=gen.generate()
        ground={(i%64,i//64) for i,t in enumerate(g.terrain) if GameTileset.movement_values_for_tile(t)[0]==1 and not gen.occupancy[i]}
        paths=gen._classic_route_paths(ground,g.starts)
        self.assertEqual(len(paths),2)
        self.assertGreater(len(set(paths[1])-set(paths[0])),12)
        self.assertEqual(g.counts["reserved_expansion_pads"],3,g.warnings)

    def test_default_eight_player_battlefield_has_eight_economies(self):
        template=PUDFile.load(Path(__file__).resolve().parents[1]/"pudstudio/defaults/blank_template.pud")
        o=MapGenerationOptions(seed=42,player_count=8,start_layout="Corners / edges",start_margin=14,clear_radius=7,path_width=3,water_percent=0,forest_percent=43,forest_blob_size=11,mountain_percent=4,minimum_forest_tiles_per_player=80,starting_forest_distance=10,mine_distance=8,neutral_mines=12,classic_battlefield=True,generation_style="Balanced natural",fairness_mode="Competitive",quality_attempts=3)
        g=ProceduralMapGenerator(128,128,o,footprint_for=lambda i:template.udta.get_pair("unit_size",i),movement_for=lambda i:template.udta.get("movement_type",i)).generate()
        self.assertEqual(len(g.starts),8)
        self.assertEqual(g.counts["gold_mines"],20)
        self.assertEqual(g.counts["verified_starting_hall_sites"],8)
        self.assertEqual(g.counts["reserved_expansion_pads"],12)
        self.assertEqual(g.counts["regional_expansion_coverage"],8)
        self.assertEqual(g.critical_issues,0,g.warnings)
        for r in g.playability:
            self.assertGreaterEqual(r.reachable_trees,80)
            self.assertGreaterEqual(r.lumber_walk,0)
            self.assertEqual(r.connected_players,8)
