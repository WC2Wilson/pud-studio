from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from pudstudio.game_assets import GameAssetError, GameAssetManager
from pudstudio.pud_core import PUDFile, UnitRecord
from pudstudio.pud_studio import PUDStudio


class TerrainRegionEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_tileset = patch.object(
            GameAssetManager, "load_tileset", side_effect=GameAssetError("No test game assets")
        )
        load_tileset.start()
        cls.addClassCleanup(load_tileset.stop)
        load_sprites = patch.object(PUDStudio, "_start_saved_unit_assets_background")
        load_sprites.start()
        cls.addClassCleanup(load_sprites.stop)
        try:
            with patch.object(PUDStudio, "_maximize_window"):
                cls.editor = PUDStudio()
        except tk.TclError as exc:
            if "display" in str(exc).lower():
                raise unittest.SkipTest(f"Tk requires a display: {exc}") from exc
            raise
        cls.addClassCleanup(cls.editor.destroy)
        cls.editor.update()

    def setUp(self):
        self.editor.new_map(24, 16, 0x50, prompt=False, pristine=True)
        self.editor._set_edit_mode("Terrain")
        self.editor._set_zoom(8)
        self.editor.update()
        self.editor.canvas.focus_force()
        self.editor.update()

    def canvas_event(self, sequence, x, y):
        canvas = self.editor.canvas
        size = self.editor.tile_pixels
        canvas.event_generate(
            sequence,
            x=int((x + 0.5) * size - canvas.canvasx(0)),
            y=int((y + 0.5) * size - canvas.canvasy(0)),
        )

    def select_region(self, start, end):
        self.editor.tool_var.set("Select Region")
        self.editor._tool_changed()
        self.canvas_event("<Button-1>", *start)
        self.canvas_event("<B1-Motion>", *end)
        self.canvas_event("<ButtonRelease-1>", *end)

    def read_layer(self, tag):
        if tag == "OILM":
            return self.editor.pud.grid_bytes(tag)
        return self.editor.pud.grid_words(tag)

    def test_region_controls_are_visible_at_minimum_window_size(self):
        editor = self.editor
        self.addCleanup(editor.geometry, editor.geometry())
        width, height = editor.minsize()
        editor.geometry(f"{width}x{height}")
        editor.update()
        bottom = editor.winfo_rooty() + editor.winfo_height()

        for button in (editor.tool_buttons["Select Region"], editor.copy_region_button, editor.paste_region_button):
            with self.subTest(button=button.cget("text")):
                self.assertTrue(button.winfo_ismapped())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), bottom)

    def test_reverse_selection_and_keyboard_paste_preserve_exact_map_data(self):
        editor = self.editor
        source = [(x, y) for y in range(6, 8) for x in range(2, 5)]
        layers = {
            "MTXM": (0x50, [0x60, 0x70, 0x80, 0x90, 0x20, 0xA0]),
            "SQM ": (0x0001, [0x81, 0x81, 0x8D, 0x82, 0x40, 0x101]),
            "REGM": (0x4000, [0xFFFE, 0xFFFD, 0x4321, 0x0010, 0, 0xABCD]),
            "OILM": (0, [0, 4, 3, 0, 11, 9]),
        }
        for tag, (fill, values) in layers.items():
            grid = [fill] * (24 * 16)
            for (x, y), value in zip(source, values):
                grid[y * 24 + x] = value
            if tag == "OILM":
                editor.pud.set_grid_bytes(tag, grid)
            else:
                editor.pud.set_grid_words(tag, grid)
        units = [UnitRecord(3, 6, 0, 0, 0), UnitRecord(10, 9, 1, 1, 0)]
        editor.pud.units = units
        editor.pud.set_chunk("TEST", b"\xfe\x00\xab")
        with TemporaryDirectory() as directory:
            self.assertTrue(editor._save_to_path(Path(directory) / "region-source.pud"))
            baseline = editor.pud.to_bytes()
            self.select_region((4, 7), (2, 6))

            self.assertEqual(editor.terrain_selection, (2, 6, 5, 8))
            self.assertTrue(editor.canvas.find_withtag("terrainselection"))
            self.assertEqual(editor.pud.to_bytes(), baseline)
            self.assertFalse(editor.dirty)
            self.assertFalse(editor.undo_stack)

            editor.canvas.event_generate("<Control-KeyPress-c>")
            self.assertIsNotNone(editor.terrain_clipboard)
            editor.canvas.event_generate("<Control-KeyPress-v>")
            self.assertEqual(editor.tool_var.get(), "Paste Region")
            self.canvas_event("<Motion>", 9, 9)
            self.assertTrue(editor.canvas.find_withtag("terrainpastepreview"))
            self.canvas_event("<Button-1>", 9, 9)
            self.canvas_event("<ButtonRelease-1>", 9, 9)

            for tag, (fill, values) in layers.items():
                with self.subTest(layer=tag):
                    expected = [fill] * (24 * 16)
                    for (x, y), value in zip(source, values):
                        expected[y * 24 + x] = value
                        expected[(y + 3) * 24 + x + 7] = value
                    self.assertEqual(self.read_layer(tag), expected)
            self.assertEqual(editor.pud.units, units)
            self.assertEqual(bytes(editor.pud.require_chunk("TEST").data), b"\xfe\x00\xab")
            self.assertEqual(len(editor.undo_stack), 1)
            self.assertTrue(editor.dirty)
            pasted = editor.pud.to_bytes()

            editor.zoom_combo.focus_force()
            editor.update()
            editor.zoom_combo.event_generate("<Escape>")
            self.assertNotEqual(editor.tool_var.get(), "Paste Region")
            self.assertFalse(editor.canvas.find_withtag("terrainpastepreview"))
            editor.undo()
            self.assertEqual(editor.pud.to_bytes(), baseline)
            self.assertFalse(editor.dirty)
            editor.redo()
            self.assertEqual(editor.pud.to_bytes(), pasted)

    def test_clipboard_survives_new_and_open_with_tileset_and_bounds_checks(self):
        editor = self.editor
        terrain = editor.pud.terrain
        terrain[6 * 24 + 2] = 0x78
        editor.pud.terrain = terrain
        self.select_region((2, 6), (3, 7))
        editor.copy_terrain_region()
        copied = editor.terrain_clipboard
        self.assertIsNotNone(copied)

        editor.new_map(24, 16, 0x50, prompt=False, era=1, pristine=True)
        editor.update()
        self.assertIs(editor.terrain_clipboard, copied)
        self.assertIsNone(editor.terrain_selection)
        wrong_era = editor.pud.to_bytes()
        editor.start_terrain_paste()
        self.assertNotEqual(editor.tool_var.get(), "Paste Region")
        self.assertEqual(editor.pud.to_bytes(), wrong_era)
        self.assertFalse(editor.undo_stack)

        self.select_region((5, 6), (6, 7))
        with TemporaryDirectory() as directory:
            target = Path(directory) / "matching-era.pud"
            new_pud = PUDFile.blank_from_template(editor.template, 24, 16, 0x50)
            new_pud.era = 1
            new_pud.erax = 0
            new_pud.save(target)
            editor.open_path(target)
            editor.update()
            self.assertIs(editor.terrain_clipboard, copied)
            self.assertIsNone(editor.terrain_selection)
            self.assertFalse(editor.canvas.find_withtag("terrainselection"))

            baseline = editor.pud.to_bytes()
            editor.start_terrain_paste()
            self.assertEqual(editor.tool_var.get(), "Paste Region")
            self.canvas_event("<Button-1>", 23, 15)
            self.canvas_event("<ButtonRelease-1>", 23, 15)
            self.assertEqual(editor.pud.to_bytes(), baseline)
            self.assertFalse(editor.undo_stack)

            self.canvas_event("<Button-1>", 22, 14)
            self.canvas_event("<ButtonRelease-1>", 22, 14)
            self.assertEqual(editor.pud.terrain[14 * 24 + 22], 0x78)
            self.assertEqual(len(editor.undo_stack), 1)
            first_stamp = editor.pud.to_bytes()

            self.canvas_event("<Button-1>", 22, 14)
            self.canvas_event("<ButtonRelease-1>", 22, 14)
            self.assertEqual(len(editor.undo_stack), 1)
            self.canvas_event("<Button-1>", 19, 14)
            self.canvas_event("<ButtonRelease-1>", 19, 14)
            self.assertEqual(editor.pud.terrain[14 * 24 + 19], 0x78)
            self.assertEqual(len(editor.undo_stack), 2)
            editor.undo()
            self.assertEqual(editor.pud.to_bytes(), first_stamp)

    def test_clipboard_shortcuts_respect_native_entries_and_object_mode(self):
        editor = self.editor
        self.select_region((2, 6), (3, 7))
        editor.copy_terrain_region()
        copied = editor.terrain_clipboard
        self.assertIsNotNone(copied)

        entry = ttk.Entry(editor)
        self.addCleanup(entry.destroy)
        entry.place(x=5, y=5, width=180)
        entry.insert(0, "Entry text")
        entry.selection_range(0, "end")
        editor.update()
        entry.focus_force()
        editor.update()
        entry.event_generate("<Control-KeyPress-c>")
        self.assertEqual(editor.clipboard_get(), "Entry text")
        entry.icursor("end")
        entry.selection_clear()
        entry.event_generate("<Control-KeyPress-v>")
        self.assertEqual(entry.get(), "Entry textEntry text")
        self.assertNotEqual(editor.tool_var.get(), "Paste Region")
        self.assertIs(editor.terrain_clipboard, copied)

        editor.pud.units = [UnitRecord(4, 6, 0, 0, 0)]
        editor.refresh_units_tree()
        editor._select_unit_indices([0])
        editor.canvas.focus_force()
        editor.update()
        editor.canvas.event_generate("<Control-KeyPress-c>")
        self.assertEqual(len(editor.object_clipboard), 1)
        self.canvas_event("<Motion>", 12, 10)
        editor.canvas.event_generate("<Control-KeyPress-v>")
        self.assertEqual(editor.pud.units, [UnitRecord(4, 6, 0, 0, 0), UnitRecord(12, 10, 0, 0, 0)])
        self.assertIs(editor.terrain_clipboard, copied)
