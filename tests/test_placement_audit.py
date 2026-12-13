from collections import Counter
from pathlib import Path
import struct
import unittest

from pudstudio.placement import PlacementChecker
from pudstudio.pud_core import PUDFile, UnitRecord


class ReadCountingMap(PUDFile):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reads = Counter()

    @property
    def units(self):
        self.reads["UNIT"] += 1
        return super().units

    @property
    def udta(self):
        self.reads["UDTA"] += 1
        return super().udta

    def grid_words(self, tag, default=0):
        self.reads[tag.strip()] += 1
        return super().grid_words(tag, default=default)


class PlacementAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        template = Path(__file__).resolve().parents[1] / "pudstudio" / "defaults" / "blank_template.pud"
        cls.template = PUDFile.load(template)

    def make_map(self, units, *, width=64, height=64):
        pud = PUDFile.blank_from_template(self.template, width, height, 0x50)
        pud.units = units
        return pud

    def test_returns_all_findings_in_unit_order(self):
        aircraft = [UnitRecord(2 * index + 1, 4, 0x23, 0, 0) for index in range(80)]
        pud = self.make_map(aircraft, width=256)
        baseline = pud.to_bytes()
        checker = PlacementChecker(pud, {})

        findings = checker.findings()

        self.assertEqual([finding.unit_index for finding in findings], list(range(80)))
        self.assertEqual([finding.unit for finding in findings], aircraft)
        self.assertEqual({finding.rule for finding in findings}, {"Grid alignment"})
        self.assertEqual([finding.unit_index for finding in checker.findings((79, 5, 1))], [1, 5, 79])
        self.assertEqual(pud.to_bytes(), baseline)

    def test_valid_placement_scan_reuses_unit_data_and_regions(self):
        units = [UnitRecord(index % 256, index // 256, 0, 0, 0) for index in range(300)]
        source = self.make_map(units, width=256, height=256)
        pud = ReadCountingMap.from_bytes(source.to_bytes())

        self.assertEqual(PlacementChecker(pud, {}).findings(), [])
        self.assertEqual(pud.reads, {"UNIT": 1, "UDTA": 1, "REGM": 1})

    def test_preserves_neighbor_order_and_same_neighbor_rule_priority(self):
        hall = UnitRecord(12, 12, 0x4A, 0, 0)
        overlapping_footman = UnitRecord(13, 13, 0x00, 0, 0)
        near_mine = UnitRecord(18, 12, 0x5C, 15, 0)
        pud = self.make_map([overlapping_footman, near_mine, hall])
        checker = PlacementChecker(pud, {0: "Footman"})

        overlap = checker.issue_for(hall, ignore_index=2)
        clearance = checker.issue_for(hall, ignore_index=2, ignore_indices={0})

        self.assertEqual(overlap.rule, "Overlap")
        self.assertIn("Footman at (13, 13)", overlap.message)
        self.assertEqual(clearance.rule, "Clearance")
        self.assertIn("gold mine at (18, 12)", clearance.message)

        pud.units = [UnitRecord(15, 12, 0x5C, 15, 0), overlapping_footman, hall]
        self.assertEqual(PlacementChecker(pud, {}).issue_for(hall, ignore_index=2).rule, "Clearance")

    def test_bounds_grid_and_land_water_checks_use_the_same_rules(self):
        units = [
            UnitRecord(65, 8, 0x23, 0, 0),
            UnitRecord(7, 8, 0x23, 0, 0),
            UnitRecord(36, 8, 0, 0, 0),
            UnitRecord(8, 8, 0x1A, 0, 0),
            UnitRecord(22, 8, 0, 0, 0),
            UnitRecord(46, 8, 0x1A, 0, 0),
        ]
        pud = self.make_map(units)
        pud.set_grid_words("REGM", ([0x4000] * 32 + [0] * 32) * 64)

        findings = PlacementChecker(pud, {}).findings()

        self.assertEqual(
            [(finding.unit_index, finding.rule) for finding in findings],
            [(0, "Bounds"), (1, "Grid alignment"), (2, "Terrain"), (3, "Terrain")],
        )
        self.assertIn("entirely on land", findings[2].message)
        self.assertIn("entirely on water", findings[3].message)

    def test_unsupported_dimensions_do_not_decode_map_arrays(self):
        source = self.make_map([UnitRecord(4, 4, 0, 0, 0)])
        pud = ReadCountingMap.from_bytes(source.to_bytes())
        pud.set_chunk("DIM ", struct.pack("<HH", 257, 64))
        checker = PlacementChecker(pud, {})

        self.assertEqual(checker.findings(), [])
        self.assertEqual(checker.issue_for(UnitRecord(4, 4, 0, 0, 0)).rule, "Bounds")
        self.assertFalse(pud.reads)

    def test_same_owner_start_marker_inside_hall_is_not_an_overlap(self):
        hall = UnitRecord(12,12,0x4A,0,0)
        marker = UnitRecord(14,14,0x5E,0,0)
        self.assertEqual(PlacementChecker(self.make_map([hall,marker]),{}).findings(),[])
        foreign_marker = UnitRecord(14,14,0x5E,1,0)
        self.assertEqual(len(PlacementChecker(self.make_map([hall,foreign_marker]),{}).findings()),2)
