from pathlib import Path
import struct
import unittest
from unittest.mock import PropertyMock, patch

from pudstudio.pud_core import PUDFile, PUDFormatError, UnitRecord, render_layer


TEMPLATE = Path(__file__).resolve().parents[1] / "pudstudio" / "defaults" / "blank_template.pud"


class ValidationDimensionsTests(unittest.TestCase):
    def setUp(self):
        self.pud = PUDFile.blank_from_template(PUDFile.load(TEMPLATE), 32, 16, 0x50)

    def test_validation_checks_structure_without_reading_grids_at_oversized_dimensions(self):
        self.pud.set_chunk("DIM ", struct.pack("<HH", 65535, 65535))
        self.pud.units = [UnitRecord(10, 10, 0, 255, 0)]

        with (
            patch.object(PUDFile, "terrain", new_callable=PropertyMock) as terrain,
            patch.object(self.pud, "grid_words") as words,
        ):
            issues = self.pud.validate()
            with self.assertRaisesRegex(PUDFormatError, "outside the supported range"):
                self.pud.analysis_summary()
            terrain.assert_not_called()
            words.assert_not_called()

        errors = [(issue.chunk, issue.message) for issue in issues if issue.severity == "error"]
        self.assertTrue(any(tag == "DIM " and "Width 65535" in message for tag, message in errors))
        self.assertTrue(any(tag == "DIM " and "Height 65535" in message for tag, message in errors))
        self.assertTrue(any(tag == "MTXM" for tag, _ in errors))
        self.assertIn(("UNIT", "Record 0 has owner 255."), errors)

    def test_readers_and_renderer_reject_invalid_dimensions_before_allocation(self):
        for dimensions in ((0, 16), (32, 0), (65535, 16), (32, 65535)):
            with self.subTest(dimensions=dimensions):
                self.pud.set_chunk("DIM ", struct.pack("<HH", *dimensions))
                for read in (
                    lambda: self.pud.terrain,
                    lambda: self.pud.grid_words("REGM"),
                    lambda: self.pud.grid_bytes("OILM"),
                ):
                    with self.assertRaisesRegex(PUDFormatError, "outside the supported range"):
                        read()
                with patch("pudstudio.pud_core.Image.new") as image:
                    with self.assertRaises(PUDFormatError):
                        render_layer(self.pud, "Terrain", 8)
                    image.assert_not_called()

    def test_short_dim_chunk_can_be_reported_without_map_metadata(self):
        self.pud.set_chunk("DIM ", b"\x20\x00")

        issues = self.pud.validate()
        self.assertTrue(any(issue.chunk == "DIM " and issue.severity == "error" for issue in issues))
        with self.assertRaisesRegex(PUDFormatError, "shorter than four bytes"):
            self.pud.analysis_summary()

    def test_supported_rectangular_map_keeps_terrain_findings_and_summary(self):
        self.pud.terrain = [0x70, *self.pud.terrain[1:]]

        summary = self.pud.analysis_summary()

        self.assertEqual(summary["dimensions"], [32, 16])
        self.assertEqual(summary["unique_tile_ids"], 2)
        self.assertTrue(any("Terrain/gameplay mismatch" in issue["message"] for issue in summary["validation"]))
