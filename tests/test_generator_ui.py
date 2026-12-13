import tkinter as tk
from tkinter import ttk
import unittest
import time
from unittest.mock import patch
from pudstudio.game_assets import GameAssetManager, GameAssetError
from pudstudio.pud_studio import PUDStudio
from pudstudio.map_generator import ProceduralMapGenerator

def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)

class GeneratorUITests(unittest.TestCase):
    def test_preview_back_apply_and_undo(self):
        with patch.object(GameAssetManager,"load_tileset",side_effect=GameAssetError("No test assets")), patch.object(PUDStudio,"_start_saved_unit_assets_background"), patch("pudstudio.pud_studio.messagebox.showinfo"), patch("pudstudio.pud_studio.messagebox.showerror") as error:
            try:
                editor = PUDStudio()
            except tk.TclError as exc:
                if "display" in str(exc).lower():
                    self.skipTest(str(exc))
                raise
            try:
                editor.new_map(48,48,0x50,prompt=False,pristine=True)
                editor.update()
                before = editor.pud.to_bytes()
                state = []
                errors = []
                def window(prefix):
                    return next((c for c in descendants(editor) if isinstance(c,tk.Toplevel) and c.title().startswith(prefix)),None)
                def button(w,text):
                    return next(c for c in descendants(w) if isinstance(c,ttk.Button) and c.cget("text")==text)
                def choose(text,attempt=0):
                    preview = window("World preview")
                    if preview is not None:
                        button(preview,text).invoke()
                        state.append(text)
                    elif attempt < 600:
                        editor.after(50,lambda:choose(text,attempt+1))
                def drive():
                    dialog=window("Generate Realistic")
                    if dialog is None or not dialog.winfo_ismapped():
                        editor.after(50,drive)
                        return
                    try:
                        combos=[c for c in descendants(dialog) if isinstance(c,ttk.Combobox)]
                        preset=next(c for c in combos if "Classic BNE Battlefield" in c.cget("values"))
                        players=next(c for c in combos if tuple(c.cget("values"))==tuple(str(i) for i in range(1,9)))
                        self.assertEqual(preset.get(),"Classic BNE Battlefield")
                        self.assertEqual(players.get(),"8")
                        sizes=[c for c in combos if "256" in c.cget("values") and "128" in c.cget("values")]
                        self.assertEqual([c.get() for c in sizes],["128","128"])
                        button(dialog,"Fast").invoke()
                        button(dialog,"Terrain").invoke()
                        editor.update()
                        self.assertTrue(button(dialog,"Preview & Generate").winfo_ismapped())
                        primary = button(dialog,"Preview & Generate")
                        self.assertGreaterEqual(primary.winfo_width(), primary.winfo_reqwidth())
                        editor.after(50,lambda:choose("Back to settings"))
                        button(dialog,"Preview & Generate").invoke()
                        self.assertEqual(editor.pud.to_bytes(),before)
                        editor.after(50,lambda:choose("Apply this world"))
                        button(dialog,"Preview & Generate").invoke()
                        self.assertNotEqual(editor.pud.to_bytes(),before)
                    except Exception as exc:
                        errors.append(exc)
                        if dialog.winfo_exists():
                            dialog.destroy()
                editor.after(50,drive)
                timeout=editor.after(60000,lambda:[c.destroy() for c in editor.winfo_children() if isinstance(c,tk.Toplevel)])
                editor.generate_custom_map_dialog()
                editor.after_cancel(timeout)
                if errors:
                    raise errors[0]
                error.assert_not_called()
                self.assertEqual(state,["Back to settings","Apply this world"])
                editor.undo()
                self.assertEqual(editor.pud.to_bytes(),before)
            finally:
                editor.destroy()

    def test_cancel_running_generation_preserves_map(self):
        def slow_generate(_self, progress=None):
            progress(1,2)
            time.sleep(0.25)
            progress(2,2)
            raise AssertionError("Cancellation should stop before the next candidate")
        with patch.object(GameAssetManager,"load_tileset",side_effect=GameAssetError("No test assets")), patch.object(PUDStudio,"_start_saved_unit_assets_background"), patch.object(ProceduralMapGenerator,"generate",slow_generate), patch("pudstudio.pud_studio.messagebox.showerror") as error:
            try:
                editor=PUDStudio()
            except tk.TclError as exc:
                if "display" in str(exc).lower():
                    self.skipTest(str(exc))
                raise
            try:
                editor.new_map(48,48,0x50,prompt=False,pristine=True)
                editor.update()
                before=editor.pud.to_bytes()
                errors=[]
                def button(w,text):
                    return next(c for c in descendants(w) if isinstance(c,ttk.Button) and c.cget("text")==text)
                def drive():
                    dialog=next((c for c in descendants(editor) if isinstance(c,tk.Toplevel) and c.title().startswith("Generate Realistic")),None)
                    if dialog is None or not dialog.winfo_ismapped():
                        editor.after(50,drive)
                        return
                    try:
                        editor.after(70,lambda:button(dialog,"Stop").invoke())
                        button(dialog,"Preview & Generate").invoke()
                        self.assertEqual(editor.pud.to_bytes(),before)
                        self.assertFalse(editor.undo_stack)
                        self.assertEqual(str(button(dialog,"Preview & Generate").cget("state")),"normal")
                        button(dialog,"Cancel").invoke()
                    except Exception as exc:
                        errors.append(exc)
                        if dialog.winfo_exists():
                            dialog.destroy()
                editor.after(50,drive)
                timeout=editor.after(15000,lambda:[c.destroy() for c in editor.winfo_children() if isinstance(c,tk.Toplevel)])
                editor.generate_custom_map_dialog()
                editor.after_cancel(timeout)
                if errors:
                    raise errors[0]
                error.assert_not_called()
                self.assertEqual(editor.pud.to_bytes(),before)
            finally:
                editor.destroy()
