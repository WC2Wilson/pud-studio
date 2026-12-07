import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

from pudstudio.game_assets import GameAssetError, GameAssetManager
from pudstudio.pud_core import UnitRecord
from pudstudio.pud_studio import PLAYER_LABELS, PUDStudio


class ObjectListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for patcher in (
            patch.object(GameAssetManager, "load_tileset", side_effect=GameAssetError("No test game assets")),
            patch.object(PUDStudio, "_start_saved_unit_assets_background"),
        ):
            patcher.start()
            cls.addClassCleanup(patcher.stop)
        try:
            cls.editor = PUDStudio()
        except tk.TclError as exc:
            if "display" in str(exc).lower():
                raise unittest.SkipTest(f"Tk requires a display: {exc}") from exc
            raise
        cls.addClassCleanup(cls._destroy_editor)
        cls.editor.update()

    @classmethod
    def _destroy_editor(cls):
        for timer in cls.editor.tk.splitlist(cls.editor.tk.call("after", "info")):
            cls.editor.after_cancel(timer)
        cls.editor.destroy()

    def setUp(self):
        self.editor.new_map(32, 32, 0x50, prompt=False, pristine=True)
        self.editor.pud.units = [
            UnitRecord(4, 5, 0, 0, 0),
            UnitRecord(6, 8, 3, 0, 0),
            UnitRecord(9, 10, 0, 1, 0),
        ]
        self.editor._clear_units_filters()
        self.editor.notebook.select(self.editor.units_tab)
        self.editor.update()

    def filter_owner(self, owner):
        editor = self.editor
        filters = editor.units_tree.master.master.winfo_children()[0]
        combo = next(widget for widget in filters.winfo_children() if isinstance(widget, ttk.Combobox))
        combo.set(PLAYER_LABELS[owner])
        combo.event_generate("<<ComboboxSelected>>")
        editor.update()

    def test_search_and_owner_filters_compose_using_original_record_ids(self):
        editor = self.editor
        before = editor.pud.to_bytes()
        editor.units_search_var.set("  fOOtMaN ")
        self.assertEqual(editor.units_tree.get_children(), ("0", "2"))
        editor.units_search_var.set("0x00")
        self.filter_owner(1)
        self.assertEqual(editor.units_tree.get_children(), ("2",))
        self.assertEqual(editor.units_match_count_var.get(), "1 of 3 objects")
        editor._clear_units_filters()
        editor.units_search_var.set("3")
        self.assertEqual(editor.units_tree.get_children(), ("1",))
        self.assertEqual(editor.pud.to_bytes(), before)
        self.assertFalse(editor.undo_stack)

    def test_filter_removes_hidden_selection_from_copy_and_delete(self):
        editor = self.editor
        before = editor.pud.units
        editor._select_unit_indices([0, 1, 2], primary=2)
        editor.units_search_var.set("Peon")
        editor.update()
        self.assertEqual(editor.units_tree.selection(), ("1",))
        self.assertEqual(editor.selected_unit_indices, {1})
        self.assertEqual(editor.selected_unit_index, 1)
        self.assertEqual(editor.unit_vars["x"].get(), "6")

        editor.copy_selected_objects()
        self.assertEqual([unit.type_id for unit in editor.object_clipboard], [3])
        editor.delete_unit()
        self.assertEqual(editor.pud.units, [before[0], before[2]])
        editor.undo()
        self.assertEqual(editor.pud.units, before)

    def test_map_object_focus_reveals_a_filtered_out_record(self):
        editor = self.editor
        editor.units_search_var.set("Peon")
        self.filter_owner(0)
        self.assertEqual(editor.units_tree.get_children(), ("1",))
        self.assertTrue(editor.focus_map_object(2))
        editor.update()
        self.assertEqual(editor.units_search_var.get(), "")
        self.assertEqual(editor.units_owner_filter_var.get(), "Any owner")
        self.assertEqual(editor.units_tree.selection(), ("2",))
        self.assertEqual(editor.selected_unit_index, 2)
        self.assertEqual(editor.unit_vars["y"].get(), "10")

    def test_update_targets_visible_record_and_keeps_filter_if_edit_hides_row(self):
        editor = self.editor
        before = editor.pud.units
        self.filter_owner(1)
        editor._select_unit_index(2)
        editor.unit_vars["owner"].set(PLAYER_LABELS[0])
        editor.update_unit()
        editor.update()

        self.assertEqual(editor.pud.units, [before[0], before[1], UnitRecord(9, 10, 0, 0, 0)])
        self.assertEqual(editor.units_owner_filter_var.get(), PLAYER_LABELS[1])
        self.assertEqual(editor.units_tree.get_children(), ())
        self.assertEqual(editor.selected_unit_indices, set())

    def test_update_follows_the_record_shown_in_the_form_when_focus_moves(self):
        editor = self.editor
        before = editor.pud.units
        editor._select_unit_indices([0, 1, 2], primary=2)
        editor.units_tree.focus("1")
        editor.unit_vars["x"].set("11")
        editor.update_unit()
        editor.update()

        self.assertEqual(editor.pud.units, [before[0], before[1], UnitRecord(11, 10, 0, 1, 0)])
        self.assertEqual(editor.units_tree.selection(), ("2",))
