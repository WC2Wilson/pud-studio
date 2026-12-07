import struct
import unittest
from pathlib import Path

from pudstudio.pud_core import PUDFile, PUDFormatError, UnitRecord
from pudstudio.terrain_region import TerrainRegion


LAYERS = ("MTXM", "SQM ", "REGM", "OILM")
TEMPLATE = Path(__file__).resolve().parents[1] / "pudstudio" / "defaults" / "blank_template.pud"


class TerrainRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = PUDFile.load(TEMPLATE)

    def make_map(self, width=5, height=4):
        pud = PUDFile.blank_from_template(self.template, width, height)
        pud.era = 0
        pud.erax = None
        count = width * height
        pud.terrain = [0x0900 + index for index in range(count)]
        pud.set_grid_words("SQM ", [0x8000 | index for index in range(count)])
        pud.set_grid_words("REGM", [0xFFFE - index for index in range(count)])
        pud.set_grid_bytes("OILM", [index for index in range(count)])
        return pud

    def test_copy_packs_exact_rows_and_is_independent_of_the_source(self):
        pud = self.make_map()
        original = pud.to_bytes()
        region = TerrainRegion.copy_from(pud, (1, 1, 4, 3))

        self.assertEqual((region.width, region.height, region.era), (3, 2, pud.effective_era))
        self.assertEqual(pud.to_bytes(), original)
        indices = (6, 7, 8, 11, 12, 13)
        expected = (
            struct.pack("<6H", *(0x0900 + index for index in indices)),
            struct.pack("<6H", *(0x8000 | index for index in indices)),
            struct.pack("<6H", *(0xFFFE - index for index in indices)),
            bytes(indices),
        )
        self.assertEqual(region.layers, expected)
        for tag in LAYERS:
            pud.require_chunk(tag).data[:] = b""
        self.assertEqual(region.layers, expected)

    def test_paste_stages_all_four_layers_and_preserves_other_bytes(self):
        source = self.make_map()
        target = self.make_map(6, 5)
        target.units = [UnitRecord(2, 1, 0, 0, 0)]
        target.set_chunk("XTRA", b"custom record")
        target.trailing = b"\xee\xff"
        tail = b"\xaa\x00\xbb"
        target.require_chunk("SQM ").data.extend(tail)
        region = TerrainRegion.copy_from(source, (1, 1, 4, 3))
        original = target.to_bytes()

        self.assertIsNone(region.paste_issue(target, 3, 3))
        updates = region.paste_updates(target, 3, 3)
        self.assertEqual(target.to_bytes(), original)
        self.assertEqual(set(updates), set(LAYERS))
        for tag in LAYERS:
            with self.subTest(tag=tag):
                cell_bytes = 1 if tag == "OILM" else 2
                expected = bytearray(target.require_chunk(tag).data)
                for source_index, target_index in zip((6, 7, 8, 11, 12, 13), (21, 22, 23, 27, 28, 29)):
                    expected[target_index * cell_bytes:(target_index + 1) * cell_bytes] = (
                        source.require_chunk(tag).data[source_index * cell_bytes:(source_index + 1) * cell_bytes]
                    )
                self.assertEqual(updates[tag], expected)
                target.set_chunk(tag, updates[tag])
        self.assertEqual(target.require_chunk("SQM ").data[-len(tail):], tail)
        self.assertEqual(target.units, [UnitRecord(2, 1, 0, 0, 0)])
        self.assertEqual(target.require_chunk("XTRA").data, b"custom record")
        self.assertEqual(target.trailing, b"\xee\xff")

    def test_overlapping_paste_uses_the_original_source_cells(self):
        pud = self.make_map()
        region = TerrainRegion.copy_from(pud, (0, 0, 3, 2))
        updates = region.paste_updates(pud, 1, 1)
        pud.set_chunk("OILM", updates["OILM"])
        self.assertEqual(pud.grid_bytes("OILM"), [
            0, 1, 2, 3, 4,
            5, 0, 1, 2, 9,
            10, 5, 6, 7, 14,
            15, 16, 17, 18, 19,
        ])

    def test_identical_rows_return_only_layers_that_need_to_change(self):
        pud = self.make_map()
        region = TerrainRegion.copy_from(pud, (1, 1, 4, 3))
        self.assertEqual(region.paste_updates(pud, 1, 1), {})

        pud.require_chunk("OILM").data[6] = 99
        self.assertEqual(set(region.paste_updates(pud, 1, 1)), {"OILM"})
        self.assertEqual(pud.require_chunk("OILM").data[6], 99)

    def test_effective_tileset_must_match(self):
        source = self.make_map()
        source.era = 0
        source.erax = 2
        target = self.make_map()
        target.era = 2
        region = TerrainRegion.copy_from(source, (0, 0, 1, 1))
        self.assertIsNone(region.paste_issue(target, 0, 0))

        target.erax = 1
        self.assertIn("same tileset", region.paste_issue(target, 0, 0))
        with self.assertRaisesRegex(ValueError, "same tileset"):
            region.paste_updates(target, 0, 0)

    def test_rejects_empty_selection_overflow_and_malformed_layers(self):
        pud = self.make_map()
        for bounds in ((1, 1, 1, 3), (-1, 0, 1, 1), (0, 0, 6, 4)):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                TerrainRegion.copy_from(pud, bounds)

        region = TerrainRegion.copy_from(pud, (0, 0, 3, 2))
        for x, y in ((-1, 0), (0, -1), (3, 0), (0, 3)):
            with self.subTest(x=x, y=y):
                self.assertIn("does not fit", region.paste_issue(pud, x, y))
                with self.assertRaisesRegex(ValueError, "does not fit"):
                    region.paste_updates(pud, x, y)

        pud.require_chunk("REGM").data.pop()
        self.assertIn("REGM", region.paste_issue(pud, 0, 0))
        with self.assertRaisesRegex(PUDFormatError, "REGM"):
            TerrainRegion.copy_from(pud, (0, 0, 3, 2))
        original = pud.to_bytes()
        with self.assertRaisesRegex(ValueError, "REGM"):
            region.paste_updates(pud, 0, 0)
        self.assertEqual(pud.to_bytes(), original)

        pud.remove_chunk_at(pud.chunk_indices("MTXM")[0])
        self.assertIn("MTXM", region.paste_issue(pud, 0, 0))
        with self.assertRaisesRegex(PUDFormatError, "MTXM"):
            TerrainRegion.copy_from(pud, (0, 0, 3, 2))


if __name__ == "__main__":
    unittest.main()
