import struct
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

from pudstudio.game_assets import GameAssetError, GameAssetManager, MATERIAL_LABELS
from pudstudio.pud_core import UnitRecord
from pudstudio.pud_studio import PUDStudio


class MapEditorTests(unittest.TestCase):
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
            cls.editor = PUDStudio()
        except tk.TclError as exc:
            if "display" in str(exc).lower():
                raise unittest.SkipTest(f"Tk requires a display: {exc}") from exc
            raise
        cls.addClassCleanup(cls.editor.destroy)
        cls.editor.update()

    def setUp(self):
        self.editor.new_map(24, 16, 0x50, prompt=False)
        self.editor.notebook.select(self.editor.map_tab)
        self.editor._set_edit_mode("Terrain")
        self.editor._set_zoom(8)
        self.editor.placement_mode_var.set("Raw Tile")
        self.editor.brush_size_var.set("1")
        self.editor.layer_combo.set("Terrain")
        self.editor.refresh_map_render()
        self.editor.canvas.xview_moveto(0)
        self.editor.canvas.yview_moveto(0)
        self.editor.update()
        self.editor.brush_var.set("0x71")
        self.editor.set_brush_from_entry()

    def canvas_event(self, sequence, x, y):
        canvas = self.editor.canvas
        size = self.editor.tile_pixels
        canvas.event_generate(
            sequence,
            x=int(x * size + size / 2 - canvas.canvasx(0)),
            y=int(y * size + size / 2 - canvas.canvasy(0)),
        )

    def painted_cells(self):
        width, _ = self.editor.pud.dimensions
        return {
            (index % width, index // width)
            for index, value in enumerate(self.editor.pud.terrain)
            if value != 0x50
        }

    def _open_audit_controls(self):
        self.editor.map_audit_dialog()
        self.editor.update()
        dialog = next(
            child for child in self.editor.winfo_children()
            if isinstance(child, tk.Toplevel) and child.title() == "Map Audit Report"
        )

        def descendants(parent):
            for child in parent.winfo_children():
                yield child
                yield from descendants(child)

        widgets = list(descendants(dialog))
        buttons = {str(widget.cget("text")): widget for widget in widgets if isinstance(widget, ttk.Button)}
        self.addCleanup(buttons["Close"].invoke)
        return dialog, widgets, buttons

    def test_sparse_drag_and_release_make_one_undoable_stroke(self):
        before = self.editor.pud.to_bytes()
        self.canvas_event("<Button-1>", 2, 7)
        self.canvas_event("<B1-Motion>", 10, 7)
        self.canvas_event("<ButtonRelease-1>", 15, 7)

        self.assertEqual(self.painted_cells(), {(x, 7) for x in range(2, 16)})
        self.assertEqual(len(self.editor.undo_stack), 1)
        after = self.editor.pud.to_bytes()
        self.editor.undo()
        self.assertEqual(self.editor.pud.to_bytes(), before)
        self.editor.redo()
        self.assertEqual(self.editor.pud.to_bytes(), after)

    def test_stroke_stops_at_boundary_and_does_not_bridge_reentry(self):
        self.canvas_event("<Button-1>", 2, 6)
        self.canvas_event("<B1-Motion>", -10, 6)
        self.canvas_event("<B1-Motion>", -10, 10)
        self.canvas_event("<B1-Motion>", 2, 10)
        self.canvas_event("<ButtonRelease-1>", 2, 11)

        self.assertEqual(self.painted_cells(), {(0, 6), (1, 6), (2, 6), (2, 10), (2, 11)})
        self.assertEqual(len(self.editor.undo_stack), 1)

    def test_material_brush_updates_gameplay_grids_along_footprint(self):
        self.editor.placement_mode_var.set("Solid Material")
        self.editor.material_var.set(MATERIAL_LABELS["forest"])
        self.editor.brush_size_var.set("3")
        self.editor.layer_combo.set("SQM Pathing")
        self.editor.refresh_map_render()
        self.canvas_event("<Button-1>", 23, 15)
        self.canvas_event("<ButtonRelease-1>", 19, 15)

        expected = {(x, y) for x in range(18, 24) for y in (14, 15)}
        self.assertEqual(self.painted_cells(), expected)
        width, _ = self.editor.pud.dimensions
        sqm = self.editor.pud.grid_words("SQM ")
        regm = self.editor.pud.grid_words("REGM")
        self.assertEqual({(i % width, i // width) for i, value in enumerate(sqm) if value == 0x81}, expected)
        self.assertEqual({(i % width, i // width) for i, value in enumerate(regm) if value == 0xFFFE}, expected)
        self.assertEqual(len(self.editor.undo_stack), 1)

    def test_zoom_keeps_pointer_on_tile_and_renders_only_viewport(self):
        editor = self.editor
        editor.new_map(256, 192, 0x50, prompt=False)
        canvas = editor.canvas
        canvas.xview_moveto(0.32)
        canvas.yview_moveto(0.37)
        editor.update()
        x, y = canvas.winfo_width() // 3, canvas.winfo_height() // 3
        pointer = SimpleNamespace(x=x, y=y)
        tile = editor._tile_from_event(pointer)

        for pixels in (16, 32, 64, 128):
            canvas.event_generate("<MouseWheel>", x=x, y=y, delta=120, state=0x0004)
            editor.update()
            self.assertEqual(editor.tile_pixels, pixels)
            self.assertEqual(editor._tile_from_event(pointer), tile)

        self.assertLess(editor.photo.width(), 2 * canvas.winfo_width() + 2 * editor.tile_pixels)
        self.assertLess(editor.photo.height(), 2 * canvas.winfo_height() + 2 * editor.tile_pixels)
        old_image_bounds = editor._rendered_tile_bounds
        old_minimap_view = editor.minimap_canvas.coords("minimapviewport")
        map_bytes = editor.pud.to_bytes()
        canvas.event_generate("<ButtonPress-2>", x=x, y=y)
        canvas.event_generate("<B2-Motion>", x=x - 300, y=y - 300, state=0x0200)
        canvas.event_generate("<ButtonRelease-2>", x=x - 300, y=y - 300, state=0x0200)
        editor.update()

        self.assertNotEqual(editor._tile_from_event(pointer), tile)
        self.assertNotEqual(editor._rendered_tile_bounds, old_image_bounds)
        self.assertNotEqual(editor.minimap_canvas.coords("minimapviewport"), old_minimap_view)
        origin = canvas.canvasx(0), canvas.canvasy(0)
        canvas.event_generate("<MouseWheel>", x=x, y=y, delta=-120, state=0x0100)
        editor.update()
        self.assertEqual((canvas.canvasx(0), canvas.canvasy(0)), origin)
        self.assertEqual(editor.pud.to_bytes(), map_bytes)
        self.assertFalse(editor.undo_stack)

    def test_fit_map_shows_both_axes_of_rectangular_map(self):
        editor = self.editor
        editor.new_map(48, 256, 0x50, prompt=False)
        editor._set_zoom(64)
        editor.update()

        editor._fit_map()
        editor.update()

        self.assertEqual(editor.canvas.xview(), (0.0, 1.0))
        self.assertEqual(editor.canvas.yview(), (0.0, 1.0))
        self.assertEqual(editor._rendered_tile_bounds, (0, 0, 48, 256))

    def test_tile_navigation_centers_the_target_and_preserves_pending_paste(self):
        editor = self.editor
        editor.new_map(144, 96, 0x50, prompt=False, pristine=True)
        editor._set_edit_mode("Terrain")
        editor.tool_var.set("Select Region")
        editor._tool_changed()
        editor.terrain_selection = (1, 1, 3, 3)
        editor.copy_terrain_region()
        self.addCleanup(editor._reset_terrain_selection)
        editor.start_terrain_paste()
        editor._set_zoom(16)
        editor.notebook.select(editor.advanced_tab)
        editor.update()

        original = editor.pud.to_bytes()
        self.assertTrue(editor._navigate_to_tile(75, 55))
        editor.update()

        canvas = editor.canvas
        self.assertEqual(editor.notebook.select(), str(editor.map_tab))
        self.assertEqual(
            editor._tile_from_event(SimpleNamespace(x=canvas.winfo_width() // 2, y=canvas.winfo_height() // 2)),
            (75, 55),
        )
        self.assertEqual(editor.tool_var.get(), "Paste Region")
        self.assertEqual(editor.terrain_selection, (1, 1, 3, 3))
        self.assertFalse(editor.dirty)
        self.assertFalse(editor.undo_stack)
        self.assertEqual(editor.pud.to_bytes(), original)
        marker = canvas.coords("tilelocator")
        self.assertTrue(marker)

        self.assertFalse(editor._navigate_to_tile(144, 55))
        self.assertEqual(canvas.coords("tilelocator"), marker)
        editor._set_zoom(32)
        self.assertNotEqual(canvas.coords("tilelocator"), marker)
        self.assertTrue(canvas.coords("tilelocator"))
        editor.push_undo()
        editor.undo()
        self.assertFalse(canvas.coords("tilelocator"))

    def test_go_to_tile_dialog_keeps_invalid_input_open(self):
        editor = self.editor
        self.addCleanup(editor.geometry, editor.winfo_geometry())
        width, height = editor.minsize()
        editor.geometry(f"{width}x{height}")
        editor.notebook.select(editor.map_tab)
        editor.update()
        command = next(
            child for frame in editor.winfo_children() if isinstance(frame, ttk.Frame)
            for child in frame.winfo_children()
            if isinstance(child, ttk.Button) and child["text"] == "Go to Tile…"
        )
        for button in command.master.winfo_children():
            if isinstance(button, ttk.Button):
                with self.subTest(button=button["text"]):
                    self.assertTrue(button.winfo_ismapped())
                    self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
        state = {}

        def check_dialog():
            dialog = next(child for child in editor.winfo_children() if isinstance(child, tk.Toplevel))
            frame = next(child for child in dialog.winfo_children() if isinstance(child, ttk.Frame))
            x_entry, y_entry = [child for child in frame.winfo_children() if isinstance(child, ttk.Entry)]
            buttons = next(child for child in frame.winfo_children() if isinstance(child, ttk.Frame))
            go = next(child for child in buttons.winfo_children() if child["text"] == "Go")
            x_entry.insert(0, "24")
            y_entry.insert(0, "15")
            go.invoke()
            state["open"] = dialog.winfo_exists()
            if state["open"]:
                x_entry.delete(0, "end")
                x_entry.insert(0, "23")
                go.invoke()
                if dialog.winfo_exists():
                    dialog.destroy()

        editor.after_idle(check_dialog)
        command.invoke()
        self.assertTrue(state["open"])
        self.assertEqual(editor._located_tile, (23, 15))

    def test_object_navigation_handles_off_map_anchors_and_malformed_dimensions(self):
        editor = self.editor
        self.addCleanup(editor._set_edit_mode, "Terrain")
        editor.pud.units = [
            UnitRecord(4, 6, 0, 0, 0), UnitRecord(25, 15, 0, 0, 0), UnitRecord(12, 5, 0, 0, 0),
        ]
        editor.refresh_units_tree()
        editor.notebook.select(editor.units_tab)
        editor.update()

        editor._select_unit_indices({0, 2}, primary=2)
        editor.jump_to_selected_unit()
        self.assertEqual(editor.notebook.select(), str(editor.map_tab))
        self.assertEqual(editor.selected_unit_indices, {0, 2})
        self.assertEqual(editor.selected_unit_index, 2)
        self.assertTrue(editor.focus_map_object(0))
        self.assertEqual(editor.selected_unit_indices, {0})
        self.assertFalse(editor.focus_map_object(1))
        self.assertEqual(editor.notebook.select(), str(editor.units_tab))
        self.assertEqual(editor.units_tree.selection(), ("1",))
        self.assertFalse(editor.focus_map_object(-1))
        self.assertEqual(editor.units_tree.selection(), ("1",))

        dimensions = bytes(editor.pud.require_chunk("DIM ").data)
        try:
            editor.pud.set_chunk("DIM ", b"\0")
            self.assertFalse(editor.focus_map_object(0))
            self.assertEqual(editor.notebook.select(), str(editor.units_tab))
            self.assertEqual(editor.units_tree.selection(), ("0",))
            self.assertFalse(editor._navigate_to_tile(0, 0))
        finally:
            editor.pud.set_chunk("DIM ", dimensions)

    def test_failed_save_as_preserves_current_map_path_and_existing_files(self):
        editor = self.editor
        with TemporaryDirectory() as directory:
            original = Path(directory) / "original.pud"
            target = Path(directory) / "copy.pud"
            editor.pud.save(original)
            editor.open_path(original)
            original_bytes = original.read_bytes()
            target.write_bytes(original_bytes)
            editor.desc_var.set("Draft description")

            with (
                patch("pudstudio.pud_studio.filedialog.asksaveasfilename", return_value=str(target)),
                patch("pudstudio.pud_studio.messagebox.showerror") as error,
                patch.object(Path, "replace", side_effect=PermissionError("locked")),
            ):
                self.assertFalse(editor.save_as())
            error.assert_called_once()
            self.assertEqual(editor.desc_var.get(), "Draft description")
            self.assertEqual(original.read_bytes(), original_bytes)
            self.assertEqual(target.read_bytes(), original_bytes)
            self.assertEqual(set(Path(directory).iterdir()), {original, target})

            self.assertTrue(editor.save())
            self.assertEqual(editor.pud.source_path, original)
            self.assertNotEqual(original.read_bytes(), original_bytes)
            self.assertEqual(target.read_bytes(), original_bytes)
            editor.undo()
            self.assertTrue(editor.dirty)
            editor.redo()
            self.assertFalse(editor.dirty)

    def test_placement_enforces_stock_coordinate_grids_on_both_axes(self):
        editor = self.editor
        self.addCleanup(editor.check_terrain_var.set, editor.check_terrain_var.get())
        editor.check_terrain_var.set(False)
        flyers = (0x23, 0x28, 0x29, 0x2A, 0x2B, 0x2D, 0x38)
        ships = (*range(0x1A, 0x22), 0x26, 0x27)
        for type_id in (*flyers, *ships):
            with self.subTest(type_id=f"0x{type_id:02X}"):
                self.assertIsNone(editor._placement_issue(UnitRecord(4, 6, type_id, 0, 0)))
                for x, y in ((5, 6), (4, 7)):
                    self.assertRegex(editor._placement_issue(UnitRecord(x, y, type_id, 0, 0)) or "", r"\beven\b")

        self.assertIsNone(editor._placement_issue(UnitRecord(5, 7, 0x5D, 15, 10)))
        for x, y in ((4, 7), (5, 6)):
            self.assertRegex(editor._placement_issue(UnitRecord(x, y, 0x5D, 15, 10)) or "", r"\bodd\b")
        for type_id in (0x00, 0x56, 0x57):
            self.assertIsNone(editor._placement_issue(UnitRecord(4, 7, type_id, 0, 0)))

    def test_hall_and_mine_require_three_clear_tiles_in_both_directions(self):
        editor = self.editor
        mine = UnitRecord(8, 8, 0x5C, 15, 20)
        editor.pud.units = [mine]
        for type_id in (0x4A, 0x4B, 0x58, 0x59, 0x5A, 0x5B):
            with self.subTest(type_id=f"0x{type_id:02X}"):
                self.assertIsNone(editor._placement_issue(UnitRecord(14, 12, type_id, 0, 0)))
                self.assertIsNone(editor._placement_issue(UnitRecord(7, 1, type_id, 0, 0)))
                issue = editor._placement_issue(UnitRecord(13, 8, type_id, 0, 0))
                self.assertRegex(issue or "", r"3 (?:clear )?tiles")

        editor.pud.units = [UnitRecord(2, 3, 0x4A, 0, 0)]
        self.assertRegex(editor._placement_issue(UnitRecord(8, 3, 0x5C, 15, 20)) or "", r"3 (?:clear )?tiles")
        self.assertIsNone(editor._placement_issue(UnitRecord(9, 3, 0x5C, 15, 20)))

    def test_group_placement_checks_candidates_instead_of_old_positions(self):
        editor = self.editor
        editor.pud.units = [
            UnitRecord(2, 2, 0x4A, 0, 0),
            UnitRecord(9, 2, 0x5C, 15, 20),
            UnitRecord(14, 8, 0x23, 0, 0),
        ]
        candidates = {0: UnitRecord(7, 2, 0x4A, 0, 0), 1: UnitRecord(14, 2, 0x5C, 15, 20)}
        self.assertIsNone(editor._group_placement_issue(candidates))
        candidates[1] = UnitRecord(13, 2, 0x5C, 15, 20)
        self.assertRegex(editor._group_placement_issue(candidates) or "", r"3 (?:clear )?tiles")
        self.assertRegex(editor._group_placement_issue({0: UnitRecord(3, 2, 0x4A, 0, 0)}) or "", r"3 (?:clear )?tiles")
        self.assertRegex(editor._group_placement_issue({2: UnitRecord(15, 8, 0x23, 0, 0)}) or "", r"\beven\b")

    def test_audit_and_auto_repair_find_invalid_placements_in_existing_maps(self):
        editor = self.editor
        editor.new_map(32, 24, 0x50, prompt=False)
        land_count = water_count = 32 * 12
        editor.pud.terrain = [0x50] * land_count + [0x20] * water_count
        editor.pud.set_grid_words("SQM ", [1] * land_count + [0x0040] * water_count)
        editor.pud.set_grid_words("REGM", [0x4000] * land_count + [0] * water_count)
        units = [
            UnitRecord(2, 2, 0x4A, 0, 0),
            UnitRecord(8, 2, 0x5C, 15, 20),
            UnitRecord(17, 2, 0x23, 0, 0),
            UnitRecord(14, 15, 0x1A, 0, 0),
            UnitRecord(20, 16, 0x5D, 15, 10),
            UnitRecord(24, 17, 0x56, 0, 10),
        ]
        editor.pud.units = units
        with TemporaryDirectory() as directory:
            path = Path(directory) / "placement.pud"
            editor.pud.save(path)
            editor.open_path(path)
            before = editor.pud.to_bytes()
            self.assertEqual(editor.pud.units, units)

            audit = editor._build_map_audit_text()
            self.assertIn("Objects with a detected issue: 5", audit)
            self.assertRegex(audit, r"#0 0x4A at \(2,2\): .*3 (?:clear )?tiles")
            self.assertRegex(audit, r"#1 0x5C at \(8,2\): .*3 (?:clear )?tiles")
            self.assertRegex(audit, r"#2 0x23 at \(17,2\): .*\beven\b")
            self.assertRegex(audit, r"#3 0x1A at \(14,15\): .*\beven\b")
            self.assertRegex(audit, r"#4 0x5D at \(20,16\): .*\bodd\b")
            self.assertEqual(editor.pud.to_bytes(), before)

            def repair_dialog(dialog):
                try:
                    frame, = dialog.winfo_children()
                    repair, = [
                        widget for row in frame.winfo_children() for widget in row.winfo_children()
                        if isinstance(widget, ttk.Button) and widget.cget("text") == "Repair"
                    ]
                    repair.invoke()
                finally:
                    dialog.destroy()

            with patch.object(tk.Toplevel, "wait_window", repair_dialog):
                editor.auto_repair_objects_dialog()

            self.assertIn("Objects with a detected issue: 0", editor._build_map_audit_text())
            self.assertEqual(editor.pud.units[-1], units[-1])
            self.assertEqual(editor.pud.terrain, [0x50] * land_count + [0x20] * water_count)
            self.assertEqual(len(editor.undo_stack), 1)
            editor.undo()
            self.assertEqual(editor.pud.to_bytes(), before)

    def test_audit_sorts_filters_and_jumps_to_exact_records(self):
        editor = self.editor
        editor.new_map(256, 160, 0x50, prompt=False)
        target = UnitRecord(235, 145, 0x28, 3, 0)
        units = [UnitRecord(2 * index + 1, 3, 0x23, 0, 0) for index in range(51)]
        units.extend((target, UnitRecord(259, 147, 0x23, 0, 0), UnitRecord(2, 10, 0, 0, 0)))
        editor.pud.units = units
        editor.refresh_units_tree()
        editor._set_zoom(64)
        before = editor.pud.to_bytes()
        was_dirty = editor.dirty
        dialog, widgets, buttons = self._open_audit_controls()
        tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
        search = next(widget for widget in widgets if isinstance(widget, ttk.Entry))
        category = next(widget for widget in widgets if isinstance(widget, ttk.Combobox))

        self.assertEqual(tree.get_children(), tuple(str(index) for index in range(53)))
        self.assertTrue(buttons["Show on Map"].instate(["disabled"]))
        tree.tk.call(tree.heading("record", "command"))
        self.assertEqual(tree.get_children()[:3], ("52", "51", "50"))
        tree.tk.call(tree.heading("tile", "command"))
        self.assertEqual(tree.get_children()[:6], ("0", "1", "2", "3", "4", "5"))

        search.insert(0, "235,145")
        self.assertEqual(tree.get_children(), ("51",))
        search.delete(0, "end")
        category.set("Bounds")
        category.event_generate("<<ComboboxSelected>>")
        self.assertEqual(tree.get_children(), ("52",))
        category.set("All categories")
        category.event_generate("<<ComboboxSelected>>")

        buttons["Copy Report"].invoke()
        copied = editor.clipboard_get()
        self.assertIn("Objects with a detected issue: 53", copied)
        self.assertIn("STRUCTURAL VALIDATION", copied)

        tree.selection_set("51")
        tree.focus("51")
        tree.focus_force()
        editor.update()
        tree.event_generate("<Return>")
        editor.update()
        self.assertEqual(dialog.state(), "withdrawn")
        self.assertEqual(editor.notebook.select(), str(editor.map_tab))
        self.assertEqual(editor.edit_mode_var.get(), "Objects")
        self.assertEqual(editor.selected_unit_index, 51)
        self.assertEqual(editor.units_tree.selection(), ("51",))
        canvas = editor.canvas
        self.assertLessEqual(canvas.canvasx(0), target.x * editor.tile_pixels)
        self.assertGreater(canvas.canvasx(canvas.winfo_width()), target.x * editor.tile_pixels)
        self.assertLessEqual(canvas.canvasy(0), target.y * editor.tile_pixels)
        self.assertGreater(canvas.canvasy(canvas.winfo_height()), target.y * editor.tile_pixels)

        editor.map_audit_dialog()
        editor.update()
        self.assertEqual(tree.get_children()[-2:], ("51", "52"))
        tree.selection_set("52")
        editor.update()
        buttons["Show on Map"].invoke()
        editor.update()
        self.assertEqual(editor.notebook.select(), str(editor.units_tab))
        self.assertEqual(editor.units_tree.selection(), ("52",))
        self.assertIn("Object List", editor.status_var.get())
        self.assertEqual(editor.pud.to_bytes(), before)
        self.assertEqual(editor.dirty, was_dirty)
        self.assertFalse(editor.undo_stack)

    def test_audit_refresh_does_not_rebind_selection_after_unit_indices_shift(self):
        editor = self.editor
        duplicate = UnitRecord(9, 3, 0x23, 0, 0)
        units = [UnitRecord(1, 8, 0, 0, 0), duplicate, duplicate, UnitRecord(17, 7, 0x28, 2, 0)]
        editor.pud.units = units
        editor.refresh_units_tree()
        dialog, widgets, buttons = self._open_audit_controls()
        tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
        status = next(
            widget for widget in widgets if isinstance(widget, ttk.Label) and widget.cget("style") == "Status.TLabel"
        )
        tree.selection_set("1")
        editor.update()

        editor.pud.units = units[1:]
        editor.refresh_units_tree()
        editor.update()
        buttons["Show on Map"].invoke()
        self.assertIn("Refresh the audit", status.getvar(status.cget("textvariable")))
        self.assertEqual(dialog.state(), "normal")
        self.assertIsNone(editor.selected_unit_index)

        buttons["Refresh"].invoke()
        self.assertEqual(tree.get_children(), ("0", "1", "2"))
        self.assertEqual(tree.selection(), ())
        self.assertTrue(buttons["Show on Map"].instate(["disabled"]))

        x, y, width, height = tree.bbox("2", "record")
        for time in (1000, 1100):
            tree.event_generate("<ButtonPress-1>", x=x + width // 2, y=y + height // 2, time=time)
            tree.event_generate("<ButtonRelease-1>", x=x + width // 2, y=y + height // 2, time=time + 10)
        editor.update()
        self.assertEqual(dialog.state(), "withdrawn")
        self.assertEqual(editor.units_tree.selection(), ("2",))

    def test_audit_and_validation_remain_readable_with_oversized_dim(self):
        editor = self.editor
        editor.pud.set_chunk("DIM ", struct.pack("<HH", 65535, 65535))
        editor.run_validation()
        structural_report = editor.validation_text.get("1.0", "end-1c")
        self.assertIn("Width 65535 is outside", structural_report)
        self.assertIn("Map metadata is unavailable", structural_report)

        _dialog, widgets, buttons = self._open_audit_controls()
        tree = next(widget for widget in widgets if isinstance(widget, ttk.Treeview))
        report = next(widget for widget in widgets if isinstance(widget, tk.Text))
        self.assertEqual(tree.get_children(), ())
        self.assertTrue(buttons["Show on Map"].instate(["disabled"]))
        full_report = report.get("1.0", "end-1c")
        self.assertIn("STRUCTURAL VALIDATION", full_report)
        self.assertIn("Width 65535 is outside", full_report)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "audit.json"
            with (
                patch("pudstudio.pud_studio.filedialog.asksaveasfilename", return_value=str(path)),
                patch("pudstudio.pud_studio.messagebox.showerror") as error,
            ):
                editor.export_analysis_json()
            error.assert_called_once()
            self.assertFalse(path.exists())
