"""Exercise real generator UI in an extracted, frozen release."""
import traceback
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk, messagebox
from unittest.mock import patch

from .game_assets import GameAssetManager, GameAssetError
from .pud_studio import PUDStudio

def run():
    log = Path(sys.argv[sys.argv.index("--release-gui-test")+1]) if len(sys.argv)>sys.argv.index("--release-gui-test")+1 else Path("release-gui-test.log")
    editor=None
    errors=[]
    stages=[]
    try:
        def children(w):
            for c in w.winfo_children():
                yield c
                yield from children(c)
        def fail(*args,**kwargs):
            errors.append(str(args))
        with patch.object(GameAssetManager,"load_tileset",side_effect=GameAssetError("Smoke test without external assets")), patch.object(PUDStudio,"_start_saved_unit_assets_background"), patch.object(messagebox,"showerror",side_effect=fail), patch.object(messagebox,"showinfo"):
            editor=PUDStudio()
            def close_dialogs():
                for c in list(editor.winfo_children()):
                    if isinstance(c,tk.Toplevel):c.destroy()
            def callback_error(t,v,tb):
                errors.append("".join(traceback.format_exception(t,v,tb)))
                close_dialogs()
            editor.report_callback_exception=callback_error
            editor.new_map(48,48,0x50,prompt=False,pristine=True)
            editor.update()
            before=editor.pud.to_bytes()
            def window(prefix):
                return next((c for c in children(editor) if isinstance(c,tk.Toplevel) and c.title().startswith(prefix)),None)
            def button(w,label):
                return next(c for c in children(w) if isinstance(c,ttk.Button) and c.cget("text")==label)
            def preview():
                p=window("World preview")
                if p is None:
                    if errors:close_dialogs()
                    else:editor.after(100,preview)
                    return
                stages.append("preview displayed")
                button(p,"Apply this world").invoke()
            def drive():
                d=window("Generate Realistic")
                if d is None or not d.winfo_ismapped():
                    editor.after(50,drive)
                    return
                seed_button=button(d,"New Seed")
                seed=next(c for c in seed_button.master.winfo_children() if isinstance(c,ttk.Entry) and c.grid_info().get("column")==3)
                initial=seed.get()
                assert 0<=int(initial)<2**31
                seed_button.invoke()
                assert seed.get()!=initial
                stages.append("generator opened and seed changed")
                button(d,"Fast").invoke()
                editor.after(100,preview)
                button(d,"Preview & Generate").invoke()
                assert editor.pud.to_bytes()!=before, "world not applied"
                stages.append("world applied")
            def timeout():
                errors.append("GUI smoke test timeout")
                close_dialogs()
            editor.after(50,drive)
            timer=editor.after(60000,timeout)
            editor.generate_custom_map_dialog()
            editor.after_cancel(timer)
            if errors:raise RuntimeError("\n".join(errors))
            assert stages==["generator opened and seed changed","preview displayed","world applied"], stages
            editor.undo()
            assert editor.pud.to_bytes()==before
            stages.append("undo restored map")
        log.write_text("PASS\n"+"\n".join(stages),encoding="utf-8")
        return 0
    except Exception:
        log.write_text("FAIL\n"+"\n".join(stages)+"\n"+traceback.format_exc(),encoding="utf-8")
        return 1
    finally:
        if editor is not None:
            try:editor.destroy()
            except tk.TclError:pass
