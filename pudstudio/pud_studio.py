from __future__ import annotations

import json
import os
import re
import struct
import sys
import queue
import threading
import traceback
import webbrowser
from datetime import datetime
from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    Image = None
    ImageDraw = None
    ImageTk = None

from .pud_core import (
    CLASSIC_MAP_DIMENSION,
    CONTROLLER_NAMES,
    MAP_SIZE_PRESETS,
    MAX_MAP_DIMENSION,
    MIN_MAP_DIMENSION,
    SIDE_NAMES,
    Chunk,
    PUDFile,
    PUDFormatError,
    UnitRecord,
    UDTAData,
    UGRDData,
    ValidationIssue,
    RESOURCE_STEP,
    render_layer,
)

from .unit_assets import UnitAssetManager
from .metadata import (
    PROJECTILE_NAMES, RIGHT_CLICK_ACTIONS, UNITDATA_INTERNAL_NAMES,
    UPGRADE_INTERNAL_NAMES, choice_text, choice_values,
)

from .game_assets import (
    CATEGORY_LABELS,
    ERA_NAMES,
    MATERIAL_LABELS,
    SOLID_GROUPS,
    GameAssetError,
    GameAssetManager,
    GameTileset,
)
from .image_clipboard import copy_image
from .image_tiles import GraphicTileMatcher, PLAYABILITY_PROFILES
from .map_generator import MapGenerationOptions, ProceduralMapGenerator
from .generator_randomize import (
    PROFILES as RANDOMIZER_PROFILES,
    mutate_generation_values,
    randomized_generation_values,
)
from .map_tools import (
    connected_region_sizes,
    fairness_spread,
    hall_mine_clearance_issue,
    line_cells,
    material_grid,
    matching_unit_indices,
    nearest_legal_position,
    resize_grid_anchored,
    resize_units_anchored,
    scale_grid_nearest,
    scale_terrain_geometry,
    scale_units_proportional,
    decorate_solid_terrain,
    DECORATABLE_MATERIALS,
    combine_grids_2x2,
    combine_units_2x2,
    repair_dark_grass_sqm,
    resource_totals,
    start_fairness_metrics,
    transform_grid,
    transform_units,
)
from .placement import PlacementChecker, PlacementFinding, rectangles_overlap
from .terrain_autotile import (
    invalid_lattice_tiles,
    lattice_from_material_grid,
    legalize_lattice,
    paint_lattice_with_bands,
    repair_water_ground_bands,
)
from .terrain_region import TerrainRegion


APP_VERSION = "0.42"
APP_CHANNEL = "Development Preview"
APP_TITLE = f"PUD Studio {APP_VERSION} {APP_CHANNEL}"

UI_BACKGROUND = "#15191f"
UI_PANEL = "#1d232b"
UI_RAISED = "#252d37"
UI_FIELD = "#11161c"
UI_TEXT = "#e7edf4"
UI_MUTED = "#9aa8b7"
UI_ACCENT = "#3c8dde"
UI_SELECTED = "#2f6fae"
MAP_SIZE_VALUES = tuple(str(value) for value in MAP_SIZE_PRESETS)
ZOOM_TILE_PIXELS = (4, 8, 16, 32, 64, 128)

TERRAIN_BRUSH_TOOLS = ("Brush", "Fill", "Rectangle", "Picker")
TERRAIN_TOOLS = (*TERRAIN_BRUSH_TOOLS, "Select Region", "Paste Region")
OBJECT_TOOLS = ("Place Object", "Select / Drag Objects", "Delete Object")
TEXT_INPUT_CLASSES = {"Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox"}
PACKAGE_DIR = Path(__file__).resolve().parent
ASSET_DIR = PACKAGE_DIR / "assets"
DEFAULT_DIR = PACKAGE_DIR / "defaults"

# Warcraft II owner colors. The first eight entries are the actual fixed
# player-slot colors used by normal PUD maps: Red, Blue, Green, Violet,
# Orange, Black, White, and Yellow. Remaining entries are guarded neutral/
# rescue colors rather than modulo-shifted player colors.
PLAYER_COLORS = [
    "#E31B23", "#005BFF", "#18A84A", "#8A3CC7",
    "#F08A24", "#202020", "#F2F2F2", "#E6D21A",
    "#8A542E", "#55BFFF", "#087A3C", "#F05AA6",
    "#8C8C8C", "#22D6D6", "#D5A51E", "#555555",
]



def player_color(owner: int) -> str:
    """Return the fixed Warcraft II color for a valid PUD owner slot."""
    try:
        index = int(owner)
    except (TypeError, ValueError):
        return PLAYER_COLORS[15]
    if 0 <= index < len(PLAYER_COLORS):
        return PLAYER_COLORS[index]
    return PLAYER_COLORS[15]

PLAYER_LABELS = (
    "0 — Player 1 (Red)",
    "1 — Player 2 (Blue)",
    "2 — Player 3 (Green)",
    "3 — Player 4 (Violet)",
    "4 — Player 5 (Orange)",
    "5 — Player 6 (Black)",
    "6 — Player 7 (White)",
    "7 — Player 8 (Yellow)",
    "8 — Neutral / Rescue 1",
    "9 — Neutral / Rescue 2",
    "10 — Neutral / Rescue 3",
    "11 — Neutral / Rescue 4",
    "12 — Neutral 12",
    "13 — Neutral 13",
    "14 — Neutral 14",
    "15 — Neutral 15",
)

OBJECT_CATEGORY_ORDER = (
    "Favorites",
    "Workers",
    "Land Units",
    "Heroes",
    "Air Units",
    "Naval Units",
    "Buildings",
    "Resources",
    "Start Locations",
    "Critters / Neutral",
    "Unknown / Reserved",
)

UPGRADE_NAMES = (
    "Sword 1", "Sword 2", "Axe 1", "Axe 2", "Arrow 1", "Arrow 2", "Spear 1", "Spear 2",
    "Human Shield 1", "Human Shield 2", "Orc Shield 1", "Orc Shield 2",
    "Human Ship Cannon 1", "Human Ship Cannon 2", "Orc Ship Cannon 1", "Orc Ship Cannon 2",
    "Human Ship Armor 1", "Human Ship Armor 2", "Orc Ship Armor 1", "Orc Ship Armor 2",
    "Catapult 1", "Catapult 2", "Ballista 1", "Ballista 2", "Train Rangers", "Longbow",
    "Ranger Scouting", "Ranger Marksmanship", "Train Berserkers", "Lighter Axes",
    "Berserker Scouting", "Berserker Regeneration", "Train Ogre-Mages", "Train Paladins",
    "Holy Vision", "Healing", "Exorcism", "Flame Shield", "Fireball", "Slow", "Invisibility",
    "Polymorph", "Blizzard", "Eye of Kilrogg", "Bloodlust", "Raise Dead", "Death Coil",
    "Whirlwind", "Haste", "Unholy Armor", "Runes", "Death and Decay",
)


@dataclass
class _MapDocument:
    """The file and clean revision shared by one map's history entries."""

    path: Path | None = None
    clean_bytes: bytes | None = None
    metadata_draft: tuple[str | None, ...] = (None, None, None)


class PUDStudio(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1560x1000")
        self.minsize(1180, 760)
        self._configure_style()
        self.after_idle(self._maximize_window)

        if Image is None or ImageTk is None:
            messagebox.showerror("Missing dependency", "Pillow is required. Run: pip install Pillow")
            self.destroy()
            return

        self.unit_names = self._load_unit_names()
        self.template = self._load_template()
        self.game_asset_manager = GameAssetManager()
        self.unit_asset_manager = UnitAssetManager(self.unit_names)
        self._unit_load_queue: queue.Queue = queue.Queue()
        self._unit_load_thread: threading.Thread | None = None
        self._unit_load_request_id = 0
        self._unit_load_notice = False
        self.atlas: GameTileset | None = None

        self.pud: PUDFile | None = None
        self._document = _MapDocument()
        self.dirty = False
        self._metadata_form_document = self._document
        self._metadata_form_baseline = ("", "", "")

        self.undo_stack: list[tuple[_MapDocument, bytes]] = []
        self.redo_stack: list[tuple[_MapDocument, bytes]] = []
        self.max_undo = 30
        self._brush_stroke_map: PUDFile | None = None
        self._brush_stroke_tile: tuple[int, int] | None = None

        self.tile_pixels = 8
        self.layer = "Terrain"
        self.tool = "Brush"
        self.brush_tile = 0x50
        self.grid_enabled = False
        self.units_enabled = True
        self.photo = None
        self._rendered_tile_bounds: tuple[int, int, int, int] | None = None
        self._canvas_panning = False
        self.rectangle_start = None
        self.rectangle_preview = None
        self.terrain_clipboard: TerrainRegion | None = None
        self.terrain_selection: tuple[int, int, int, int] | None = None
        self._terrain_select_start: tuple[int, int] | None = None
        self._terrain_paste_pointer: tuple[int, int] | None = None
        self.selected_unit_index: int | None = None
        self.selected_unit_indices: set[int] = set()
        self.moving_unit_index: int | None = None
        self._object_drag_start_tile: tuple[int, int] | None = None
        self._object_drag_origins: dict[int, tuple[int, int]] = {}
        self._object_drag_candidates: dict[int, UnitRecord] = {}
        self._object_drag_issue: str | None = None
        self._object_marquee_start: tuple[int, int] | None = None
        self._object_grid_snapshot: dict[str, bytes | None] | None = None
        self._object_gesture_undo_depth = 0
        self._object_gesture_dirty = False
        self.object_clipboard: list[UnitRecord] = []
        self.object_clipboard_origin: tuple[int, int] = (0, 0)
        self.last_cursor_tile: tuple[int, int] | None = None
        self._located_tile: tuple[int, int] | None = None
        self._tile_locator_after_id: str | None = None
        self.unit_canvas_photos: list[object] = []
        self.unit_preview_photo = None
        self._unit_data_is_resource = False

        # Professional live-view state.  Range values come directly from the
        # current map's UDTA data, so custom unit data is visualized too.
        self.attack_range_var = tk.BooleanVar(value=True)
        self.sight_range_var = tk.BooleanVar(value=True)
        self.ai_range_var = tk.BooleanVar(value=False)
        self.buildability_overlay_var = tk.BooleanVar(value=False)
        self.brush_preview_enabled_var = tk.BooleanVar(value=True)
        self.canvas_hud_var = tk.StringVar(value="Hover the map for live terrain/gameplay details")
        self.status_context_var = tk.StringVar(value="")
        self._render_after_id = None
        self._viewport_after_id = None
        self._paint_render_delay_ms = 65

        # Shared object-placement state is created before the Map tab so the
        # visual object palette can drive the same fields as the advanced UNIT
        # record editor.
        self.unit_vars = {name: tk.StringVar() for name in ("x", "y", "type", "owner", "data")}
        self.unit_vars["x"].set("0")
        self.unit_vars["y"].set("0")
        self.unit_vars["type"].set(f"0x00 — {self.unit_names.get(0, 'Footman')}")
        self.unit_vars["owner"].set(PLAYER_LABELS[0])
        self.unit_vars["data"].set("0x0000")
        self.prevent_overlap_var = tk.BooleanVar(value=True)
        self.check_terrain_var = tk.BooleanVar(value=True)
        self.object_palette_photos: list[object] = []
        self.object_favorites: set[int] = set()

        self.palette_category_map: dict[str, str] = {}
        self._smart_corner_cache: list[list[str]] | None = None
        self._smart_corner_cache_key: tuple[int, int, int] | None = None

        self._build_menu()
        self._build_ui()
        self._bind_shortcuts()
        self.bind_all("<F1>", lambda _event: self.open_help())

        self.new_map(128, 128, 0x50, prompt=False, era=0, pristine=True)
        self.after(50, self._try_open_cli_path)
        self.after(250, self._start_saved_unit_assets_background)

    def _configure_style(self):
        """Apply a compact dark editor theme instead of the platform defaults."""
        self.configure(background="#15191f")
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        background = UI_BACKGROUND
        panel = UI_PANEL
        raised = UI_RAISED
        field = UI_FIELD
        text = UI_TEXT
        muted = UI_MUTED
        accent = UI_ACCENT
        selected = UI_SELECTED

        # Native Tk widgets do not inherit ttk styling. Keep every custom
        # dialog/list/text/canvas consistent with the dark editor theme.
        for pattern, value in (
            ("*Toplevel.background", background),
            ("*Menu.background", panel),
            ("*Menu.foreground", text),
            ("*Menu.activeBackground", selected),
            ("*Menu.activeForeground", "#ffffff"),
            ("*Listbox.background", field),
            ("*Listbox.foreground", text),
            ("*Listbox.selectBackground", selected),
            ("*Listbox.selectForeground", "#ffffff"),
            ("*Listbox.highlightBackground", "#36414d"),
            ("*Text.background", field),
            ("*Text.foreground", text),
            ("*Text.insertBackground", text),
            ("*Text.selectBackground", selected),
            ("*Text.selectForeground", "#ffffff"),
            ("*Canvas.background", background),
        ):
            self.option_add(pattern, value)

        style.configure(".", background=background, foreground=text, bordercolor="#36414d")
        style.configure("TFrame", background=background)
        style.configure("Panel.TFrame", background=panel)
        style.configure("TLabel", background=background, foreground=text)
        style.configure("Muted.TLabel", background=background, foreground=muted)
        style.configure("Title.TLabel", background=background, foreground="#ffffff", font=("TkDefaultFont", 11, "bold"))
        style.configure("Header.TLabel", background=panel, foreground="#ffffff", font=("TkDefaultFont", 12, "bold"))
        style.configure("Status.TLabel", background="#10151b", foreground=text, padding=(8, 5))
        style.configure("StatusMuted.TLabel", background="#10151b", foreground=muted, padding=(8, 5))
        style.configure("TLabelFrame", background=background, foreground=text, bordercolor="#394552", relief="solid")
        style.configure("TLabelFrame.Label", background=background, foreground="#d6e3f0", font=("TkDefaultFont", 9, "bold"))
        style.configure("TButton", background=raised, foreground=text, borderwidth=1, padding=(9, 6))
        style.map("TButton", background=[("active", "#344150"), ("pressed", "#202832")])
        style.configure("Accent.TButton", background=accent, foreground="#ffffff", padding=(10, 7), font=("TkDefaultFont", 9, "bold"))
        style.map("Accent.TButton", background=[("active", "#58a4eb"), ("pressed", "#2d72b2")])
        style.configure("Danger.TButton", background="#7a3338", foreground="#ffffff")
        style.map("Danger.TButton", background=[("active", "#954148")])
        style.configure("Tool.TRadiobutton", background=background, foreground=text, padding=(6, 5))
        style.map("Tool.TRadiobutton", background=[("selected", selected)], foreground=[("selected", "#ffffff")])
        style.configure("TCheckbutton", background=background, foreground=text)
        style.configure("TEntry", fieldbackground=field, foreground=text, insertcolor=text, bordercolor="#3a4652")
        style.configure("TCombobox", fieldbackground=field, background=raised, foreground=text, arrowcolor=text, bordercolor="#3a4652")
        style.map("TCombobox", fieldbackground=[("readonly", field)], foreground=[("readonly", text)])
        style.configure("Treeview", background=field, fieldbackground=field, foreground=text, rowheight=34, bordercolor="#34404c")
        style.configure("Object.Treeview", background=field, fieldbackground=field, foreground=text, rowheight=46, bordercolor="#34404c")
        style.configure("Treeview.Heading", background=raised, foreground="#dce7f2", padding=(6, 6), relief="flat")
        style.map("Treeview", background=[("selected", selected)], foreground=[("selected", "#ffffff")])
        style.map("Treeview.Heading", background=[("active", "#344150")])
        style.configure("TNotebook", background=background, borderwidth=0)
        style.configure("TNotebook.Tab", background="#202730", foreground=muted, padding=(14, 8))
        style.map("TNotebook.Tab", background=[("selected", panel), ("active", "#2a3440")], foreground=[("selected", "#ffffff")])
        style.configure("Horizontal.TScrollbar", background=raised, troughcolor=field)
        style.configure("Vertical.TScrollbar", background=raised, troughcolor=field)

    def _maximize_window(self):
        """Start maximized on Windows while keeping a safe cross-platform fallback."""
        try:
            if sys.platform.startswith("win"):
                self.state("zoomed")
            else:
                self.attributes("-zoomed", True)
        except tk.TclError:
            try:
                sw = self.winfo_screenwidth()
                sh = self.winfo_screenheight()
                self.geometry(f"{sw}x{max(760, sh - 40)}+0+0")
            except tk.TclError:
                pass

    def _create_dialog(self, parent=None) -> tk.Toplevel:
        """Create a themed application dialog with consistent dark surfaces."""
        parent = parent or self
        dialog = tk.Toplevel(parent)
        dialog.configure(background=UI_BACKGROUND)
        return dialog

    def _prompt_string(self, title: str, prompt: str, initialvalue: str = "") -> str | None:
        """Dark themed replacement for tkinter.simpledialog.askstring."""
        dialog = self._create_dialog(self)
        dialog.title(title)
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)
        result: dict[str, str | None] = {"value": None}
        value_var = tk.StringVar(value=initialvalue)

        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=prompt, wraplength=460, justify="left").pack(anchor="w")
        entry = ttk.Entry(frame, textvariable=value_var, width=58)
        entry.pack(fill="x", pady=(10, 14))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")

        def accept():
            result["value"] = value_var.get()
            dialog.destroy()

        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text="OK", command=accept, style="Accent.TButton").pack(side="right")
        dialog.bind("<Return>", lambda _event: accept())
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        entry.focus_set()
        entry.selection_range(0, "end")
        dialog.wait_window()
        return result["value"]

    def _help_file(self) -> Path | None:
        candidates = []
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            candidates.extend((exe_dir / "Help" / "PUD_Studio_Help.html", exe_dir / "Help" / "index.html"))
        project_root = PACKAGE_DIR.parent
        candidates.extend((project_root / "Help" / "PUD_Studio_Help.html", project_root / "Help" / "index.html"))
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return None

    def open_help(self, anchor: str = ""):
        path = self._help_file()
        if path is None:
            messagebox.showerror("Help unavailable", "The offline help file is missing from this installation.", parent=self)
            return
        target = path.resolve().as_uri()
        if anchor:
            target += "#" + anchor.lstrip("#")
        try:
            webbrowser.open(target)
        except Exception as exc:
            messagebox.showerror("Help unavailable", str(exc), parent=self)

    def report_callback_exception(self, exc_type, exc_value, exc_traceback):
        """Write unexpected GUI exceptions to a supportable crash log."""
        details = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        try:
            log_dir = Path.home() / ".pudstudio" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            log_path = log_dir / f"pudstudio_crash_{stamp}.log"
            log_path.write_text(
                f"{APP_TITLE}\nPython: {sys.version}\nPlatform: {sys.platform}\n\n{details}",
                encoding="utf-8",
            )
            message = f"PUD Studio encountered an unexpected error.\n\nA crash log was written to:\n{log_path}"
        except Exception:
            message = "PUD Studio encountered an unexpected error.\n\n" + details[-1800:]
        messagebox.showerror("Unexpected error", message, parent=self)

    def _load_unit_names(self) -> dict[int, str]:
        path = ASSET_DIR / "unit_names.json"
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {int(key): value for key, value in raw.items()}

    def _load_template(self) -> PUDFile:
        path = DEFAULT_DIR / "blank_template.pud"
        if not path.exists():
            raise FileNotFoundError(f"Missing template: {path}")
        return PUDFile.load(path)

    def _load_default_atlas(self):
        """Legacy compatibility hook; Beta 0.3 never loads bundled/BMP-derived tiles."""
        return None

    @staticmethod
    def _combo_int(text: str, default=None):
        text = (text or "").strip()
        if not text or text == "None":
            return default
        token = text.split("—", 1)[0].strip()
        try:
            return int(token, 0)
        except ValueError:
            return default

    @staticmethod
    def _era_combo_text(value: int) -> str:
        return f"{value} — {ERA_NAMES.get(value, 'Unknown')}"

    def _default_solid_tile(self, material: str, era: int) -> int:
        if self.atlas and self.atlas.era == era:
            return self.atlas.choose_solid(material, 0, 0, randomize=False)
        return SOLID_GROUPS.get(material, SOLID_GROUPS["light_ground"]) << 4

    def _update_unit_name_from_combo(self):
        type_id = self._combo_int(self.unit_vars["type"].get(), None)
        self.unit_name_var.set(self.unit_names.get(type_id, "Unknown unit type") if type_id is not None else "")

    def _unit_type_changed(self):
        self._update_unit_name_from_combo()
        type_id = self._combo_int(self.unit_vars["type"].get(), None)
        if type_id is None:
            return
        is_resource = type_id in (0x56, 0x57, 0x5C, 0x5D)
        was_resource = getattr(self, "_unit_data_is_resource", False)
        self.unit_data_label.configure(text="Resource amount:" if is_resource else "UNIT options / data:")
        try:
            current = int(self.unit_vars["data"].get().replace(",", "") or "0", 0)
            if is_resource and not was_resource and current <= 0xFFFF:
                self.unit_vars["data"].set(str(current * RESOURCE_STEP))
            elif was_resource and not is_resource and current % RESOURCE_STEP == 0:
                self.unit_vars["data"].set(f"0x{current // RESOURCE_STEP:04X}")
        except ValueError:
            pass
        self._unit_data_is_resource = is_resource
        self._refresh_unit_preview(type_id)

    def _refresh_unit_preview(self, type_id: int):
        image = self.unit_asset_manager.image_for(type_id, 128)
        if image is None:
            self.unit_preview_photo = None
            self.unit_preview_label.configure(image="", text="No matching unit image found")
            return
        self.unit_preview_photo = ImageTk.PhotoImage(image)
        self.unit_preview_label.configure(
            image=self.unit_preview_photo,
            text=self.unit_asset_manager.source_label_for(type_id),
            compound="top",
        )

    def _start_unit_assets_background(self, root: str | Path | None = None, *, notice: bool = False):
        """Index HD unit metadata without ever blocking Tk's UI thread."""
        target_value = root or self.unit_asset_manager.root or self.game_asset_manager.root
        if not target_value:
            return
        target = Path(target_value).expanduser().resolve()
        if not target.exists():
            return
        if root is None and self.unit_asset_manager.indexed:
            return

        self._unit_load_request_id += 1
        request_id = self._unit_load_request_id
        self._unit_load_notice = bool(notice)
        palette = list(self.atlas.palette) if self.atlas else None
        settings_path = self.unit_asset_manager.settings_path
        era = self.pud.effective_era if self.pud else 0

        # Never leave an indexed-but-unprepared manager active while a new root
        # or era is being prepared. That would make a click decode a giant PNG
        # on Tk's UI thread.
        if root is not None:
            placeholder = UnitAssetManager(self.unit_names, settings_path=settings_path)
            placeholder.root = target.resolve()
            placeholder.set_era(era)
            self.unit_asset_manager = placeholder
            if hasattr(self, "canvas"):
                self.draw_units()
            if hasattr(self, "object_palette_tree"):
                self.refresh_object_palette()

        def worker():
            manager = UnitAssetManager(self.unit_names, settings_path=settings_path)
            try:
                manager.set_era(era)
                count = manager.configure(target, palette)
                prepared = manager.prepare_editor_frames(256)
                self._unit_load_queue.put((request_id, "ok", manager, count, prepared))
            except Exception as exc:
                self._unit_load_queue.put((request_id, "error", exc, 0, 0))

        self._unit_load_thread = threading.Thread(
            target=worker, name=f"PUDStudioUnitIndex-{request_id}", daemon=True
        )
        self._unit_load_thread.start()
        self.status_var.set("Map ready. Indexing Remastered HD unit metadata in the background…")
        self.after(75, self._poll_unit_assets_background)

    def _start_saved_unit_assets_background(self):
        self._start_unit_assets_background()

    def _poll_unit_assets_background(self):
        handled_latest = False
        while True:
            try:
                request_id, kind, payload, count, prepared = self._unit_load_queue.get_nowait()
            except queue.Empty:
                break
            if request_id != self._unit_load_request_id:
                continue
            handled_latest = True
            if kind == "ok":
                self.unit_asset_manager = payload
                self.draw_units()
                self.refresh_object_palette()
                self.after_idle(self._refresh_minimap)
                type_id = self._combo_int(self.unit_vars["type"].get(), None)
                if type_id is not None:
                    self.after_idle(lambda value=type_id: self._refresh_unit_preview(value))
                self.status_var.set(
                    f"Remastered HD graphics ready: {prepared:,} editor frames prepared from "
                    f"{count:,} source frames across {self.unit_asset_manager.hd_atlas_count:,} atlases."
                )
                if self._unit_load_notice:
                    messagebox.showinfo(
                        "HD unit graphics ready",
                        f"Remastered HD unit graphics are ready.\n"
                        f"Atlases: {self.unit_asset_manager.hd_atlas_count:,}\n"
                        f"Source frames cataloged: {count:,}\n"
                        f"Editor frames prepared: {prepared:,}\n\n"
                        "Large atlas sheets were decoded in the background.",
                    )
            else:
                self.status_var.set(f"Remastered HD unit graphics unavailable: {payload}")
                if self._unit_load_notice:
                    messagebox.showerror("HD unit graphics unavailable", str(payload))
        if not handled_latest and self._unit_load_thread and self._unit_load_thread.is_alive():
            self.after(75, self._poll_unit_assets_background)

    def configure_unit_images(self):
        folder = filedialog.askdirectory(
            title="Select Warcraft II Remastered HD unit folder or x86 folder",
            initialdir=str(self.unit_asset_manager.root or self.game_asset_manager.root or Path.home()),
        )
        if not folder:
            return
        self._start_unit_assets_background(folder, notice=True)

    def configure_game_assets(self):
        folder = filedialog.askdirectory(
            title="Select Warcraft II Remastered x86 folder",
            initialdir=str(self.game_asset_manager.root or Path.home()),
        )
        if not folder:
            return
        try:
            report = self.game_asset_manager.configure(folder)
            self.asset_status_var.set(report.text().splitlines()[1] + " — " + report.text().splitlines()[2])
            if not self.load_assets_for_current_map(show_errors=True):
                return
            self._start_unit_assets_background(folder, notice=False)
            messagebox.showinfo(
                "Remastered HD assets configured",
                report.text()
                + "\n\nTerrain is using Remastered HD graphics only."
                + "\nUnit/building HD frames are preparing in the background and will be reused from the persistent cache.",
            )
        except Exception as exc:
            messagebox.showerror("Remastered HD assets not found", str(exc))

    def auto_detect_game_assets(self):
        report = self.game_asset_manager.auto_detect()
        if not report:
            messagebox.showinfo(
                "No Remastered HD files found",
                "Auto-detection did not find a complete Remastered HD terrain atlas plus CV4/VX4 lookup data. "
                "Use Configure Warcraft II Game Folder and select the x86 folder.",
            )
            return
        self.asset_status_var.set(report.text().splitlines()[1] + " — " + report.text().splitlines()[2])
        if self.load_assets_for_current_map(show_errors=True):
            self._start_unit_assets_background(report.root, notice=False)
        messagebox.showinfo("Remastered HD assets detected", report.text())

    def show_asset_report(self):
        report = self.game_asset_manager.report
        if not report:
            messagebox.showinfo("Game asset report", "No Warcraft II game asset folder is configured.")
            return
        unit_root = str(self.unit_asset_manager.root) if self.unit_asset_manager.root else "not configured"
        messagebox.showinfo(
            "Game asset report",
            report.text()
            + f"\n\nUnit/building image root: {unit_root}"
            + f"\nIndexed frames/files: {self.unit_asset_manager.file_count:,}"
            + f"\nRemastered HD atlases: {self.unit_asset_manager.hd_atlas_count:,}"
            + f"\nRemastered HD frames: {self.unit_asset_manager.hd_frame_count:,}"
            + f"\nBuilt-in unit sprite index entries: {self.unit_asset_manager.sprite_index_count:,}",
        )

    def clear_game_assets(self):
        self.game_asset_manager.clear()
        self.unit_asset_manager.clear()
        self.atlas = None
        self.asset_status_var.set("Game graphics unavailable. Smart Terrain paints solid tiles.")
        self.refresh_palette()
        self.refresh_object_palette()
        self.refresh_map_render()
        self.refresh_map_stats()

    def load_assets_for_current_map(self, show_errors: bool = False):
        if not self.pud:
            return False
        era = self.pud.effective_era
        try:
            self.atlas = self.game_asset_manager.load_tileset(era)
            previous_era = self.unit_asset_manager.era
            unit_root = self.unit_asset_manager.root or self.game_asset_manager.root
            needs_unit_rebuild = self.unit_asset_manager.indexed and previous_era != era
            if needs_unit_rebuild:
                settings_path = self.unit_asset_manager.settings_path
                placeholder = UnitAssetManager(self.unit_names, settings_path=settings_path)
                placeholder.root = unit_root
                placeholder.set_era(era)
                placeholder.set_palette(self.atlas.palette)
                self.unit_asset_manager = placeholder
            else:
                self.unit_asset_manager.set_era(era)
                self.unit_asset_manager.set_palette(self.atlas.palette)
            self.asset_status_var.set(
                f"Loaded {ERA_NAMES.get(era, era)} game tiles — {self.game_asset_manager.report.mode if self.game_asset_manager.report else 'game files'}"
            )
            self._invalidate_smart_cache()
            if hasattr(self, "palette_tree"):
                self.refresh_palette()
                self.refresh_map_render()
                self._update_tile_preview(self.brush_tile)
                self.refresh_map_stats()
            if needs_unit_rebuild and unit_root:
                self.after_idle(lambda root=unit_root: self._start_unit_assets_background(root, notice=False))
            return True
        except Exception as exc:
            self.atlas = None
            root_text = str(self.game_asset_manager.root) if self.game_asset_manager.root else "not configured"
            self.asset_status_var.set(f"Game graphics unavailable ({root_text}). Smart Terrain paints solid tiles.")
            if show_errors:
                messagebox.showerror("Tileset unavailable", str(exc))
            return False

    def _set_smart_material(self, material_key: str):
        label = MATERIAL_LABELS.get(material_key)
        if label is None:
            return
        self.placement_mode_var.set("Smart Terrain")
        self.material_var.set(label)
        self.status_var.set(f"Smart Terrain preset: {label}.")

    def _brush_size(self) -> int:
        try:
            return max(1, int(self.brush_size_var.get()))
        except Exception:
            return 1

    def _selected_material(self) -> str:
        return self.material_key_by_label.get(self.material_var.get(), "light_ground")

    def _invalidate_smart_cache(self):
        self._smart_corner_cache = None
        self._smart_corner_cache_key = None

    def _build_corner_lattice(self) -> list[list[str]]:
        if not self.pud or not self.atlas:
            return []
        width, height = self.pud.dimensions
        key = (id(self.pud), width, height)
        if self._smart_corner_cache is not None and self._smart_corner_cache_key == key:
            return [row[:] for row in self._smart_corner_cache]

        votes = [[Counter() for _ in range(width + 1)] for _ in range(height + 1)]
        terrain = self.pud.terrain
        for y in range(height):
            for x in range(width):
                tl, tr, bl, br = self.atlas.tile_corner_materials(terrain[y * width + x])
                votes[y][x][tl] += 1
                votes[y][x + 1][tr] += 1
                votes[y + 1][x][bl] += 1
                votes[y + 1][x + 1][br] += 1

        lattice = []
        for row in votes:
            lattice.append([
                counter.most_common(1)[0][0] if counter else "light_ground"
                for counter in row
            ])
        self._smart_corner_cache = [row[:] for row in lattice]
        self._smart_corner_cache_key = key
        return lattice

    def _sync_movement_for_cells(self, terrain: list[int], cells: set[tuple[int, int]], force: bool = False):
        if not self.pud or not cells or not (force or self.sync_movement_var.get()):
            return
        width, height = self.pud.dimensions
        sqm = self.pud.grid_words("SQM ", default=1)
        regm = self.pud.grid_words("REGM", default=0x4000)
        for x, y in cells:
            if not (0 <= x < width and 0 <= y < height):
                continue
            index = y * width + x
            tile_id = terrain[index]
            if self.atlas:
                values = self.atlas.movement_values(self.atlas.tile_corner_materials(tile_id))
            else:
                values = GameTileset.movement_values_for_tile(tile_id)
            sqm[index], regm[index] = values
        self.pud.set_grid_words("SQM ", sqm)
        self.pud.set_grid_words("REGM", regm)

    def _apply_cells(self, cells: list[tuple[int, int]]):
        if not self.pud:
            return
        width, height = self.pud.dimensions
        cells_set = {(x, y) for x, y in cells if 0 <= x < width and 0 <= y < height}
        if not cells_set:
            return

        mode = self.placement_mode_var.get()
        terrain = self.pud.terrain

        if mode == "Raw Tile":
            for x, y in cells_set:
                terrain[y * width + x] = self.brush_tile
            self.pud.terrain = terrain
            self._invalidate_smart_cache()
            return

        material = self._selected_material()
        randomize = self.random_variants_var.get()

        if mode == "Solid Material" or self.atlas is None:
            default_tile = self._default_solid_tile(material, self.pud.effective_era)
            for x, y in cells_set:
                terrain[y * width + x] = (
                    self.atlas.choose_solid(material, x, y, randomize) if self.atlas else default_tile
                )
            self.pud.terrain = terrain
            self._sync_movement_for_cells(terrain, cells_set)
            self._invalidate_smart_cache()
            return

        lattice = self._build_corner_lattice()
        painted_nodes: set[tuple[int, int]] = set()
        for x, y in cells_set:
            painted_nodes.update(((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1)))

        changed_nodes = paint_lattice_with_bands(lattice, painted_nodes, material)
        affected: set[tuple[int, int]] = set()
        for nx, ny in changed_nodes | painted_nodes:
            for yy in (ny - 1, ny):
                for xx in (nx - 1, nx):
                    if 0 <= xx < width and 0 <= yy < height:
                        affected.add((xx, yy))

        for x, y in affected:
            corners = (lattice[y][x], lattice[y][x + 1], lattice[y + 1][x], lattice[y + 1][x + 1])
            terrain[y * width + x] = self.atlas.choose_tile_for_corners(corners, x, y, randomize)

        self.pud.terrain = terrain
        self._sync_movement_for_cells(terrain, affected)
        self._smart_corner_cache = [row[:] for row in lattice]
        self._smart_corner_cache_key = (id(self.pud), width, height)

    def _apply_fill(self, start_x: int, start_y: int):
        if not self.pud:
            return
        mode = self.placement_mode_var.get()
        if mode == "Raw Tile":
            self._flood_fill(start_x, start_y, self.brush_tile)
            self._invalidate_smart_cache()
            return

        width, height = self.pud.dimensions
        terrain = self.pud.terrain
        if self.atlas:
            target_material = self.atlas.dominant_material(
                self.atlas.tile_corner_materials(terrain[start_y * width + start_x])
            )
            def matches(x, y):
                material = self.atlas.dominant_material(self.atlas.tile_corner_materials(terrain[y * width + x]))
                return material == target_material
        else:
            target_tile = terrain[start_y * width + start_x]
            target_material = GameTileset.material_from_tile_id(target_tile)
            def matches(x, y):
                tile_id = terrain[y * width + x]
                if target_material is not None:
                    return GameTileset.material_from_tile_id(tile_id) == target_material
                return tile_id == target_tile

        visited = set()
        queue = deque([(start_x, start_y)])
        while queue:
            x, y = queue.popleft()
            if (x, y) in visited or not matches(x, y):
                continue
            visited.add((x, y))
            if x > 0: queue.append((x - 1, y))
            if x + 1 < width: queue.append((x + 1, y))
            if y > 0: queue.append((x, y - 1))
            if y + 1 < height: queue.append((x, y + 1))
        self._apply_cells(list(visited))

    def _apply_rectangle(self, x1: int, y1: int, x2: int, y2: int):
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        self._apply_cells([(x, y) for y in range(top, bottom + 1) for x in range(left, right + 1)])

    def _try_open_cli_path(self):
        if len(sys.argv) > 1:
            path = Path(sys.argv[1])
            if path.exists():
                self.open_path(path)

    # ------------------------------------------------------------------
    # Menu and layout
    # ------------------------------------------------------------------

    def _build_menu(self):
        menu = tk.Menu(self)

        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="New…", accelerator="Ctrl+N", command=self.new_map_dialog)
        file_menu.add_command(label="Open…", accelerator="Ctrl+O", command=self.open_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Save", accelerator="Ctrl+S", command=self.save)
        file_menu.add_command(label="Save As…", accelerator="Ctrl+Shift+S", command=self.save_as)
        file_menu.add_separator()
        file_menu.add_command(label="Import Graphic as Game Tiles…", command=self.import_graphic_as_tiles)
        file_menu.add_command(label="Export Full Map PNG…", command=self.export_map_png)
        file_menu.add_command(label="Export Map PNG to Clipboard", accelerator="Ctrl+Shift+C", command=self.export_map_png_to_clipboard)
        self.export_outlines_var = tk.BooleanVar(value=True)
        self.export_resources_var = tk.BooleanVar(value=True)
        self.export_starts_var = tk.BooleanVar(value=True)
        export_options = tk.Menu(file_menu, tearoff=False)
        export_options.add_checkbutton(label="Show player outlines", variable=self.export_outlines_var)
        export_options.add_checkbutton(label="Show resource amounts", variable=self.export_resources_var)
        export_options.add_checkbutton(label="Show starting locations", variable=self.export_starts_var)
        export_options.add_separator()
        export_options.add_command(label="Clean artwork (no overlays)", command=lambda: self._set_export_overlays(False))
        export_options.add_command(label="Map analysis (all overlays)", command=lambda: self._set_export_overlays(True))
        file_menu.add_cascade(label="Map PNG Options", menu=export_options)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.on_exit)
        menu.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menu, tearoff=False)
        edit_menu.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
        edit_menu.add_command(label="Redo", accelerator="Ctrl+Y", command=self.redo)
        edit_menu.add_separator()
        edit_menu.add_command(label="Copy Selected Objects", accelerator="Ctrl+C", command=self.copy_selected_objects)
        edit_menu.add_command(label="Paste Objects", accelerator="Ctrl+V", command=self.paste_objects)
        edit_menu.add_command(label="Duplicate Selected Objects", accelerator="Ctrl+D", command=self.duplicate_selected_objects)
        edit_menu.add_command(label="Delete Selected Objects", accelerator="Delete", command=self.delete_unit)
        edit_menu.add_separator()
        edit_menu.add_command(
            label="Terrain Editing Mode", accelerator="Ctrl+1",
            command=lambda: self._set_edit_mode("Terrain"),
        )
        edit_menu.add_command(
            label="Unit / Building Editing Mode", accelerator="Ctrl+2",
            command=lambda: self._set_edit_mode("Objects"),
        )
        menu.add_cascade(label="Edit", menu=edit_menu)

        assets_menu = tk.Menu(menu, tearoff=False)
        assets_menu.add_command(label="Configure Warcraft II Game Folder…", command=self.configure_game_assets)
        assets_menu.add_command(label="Configure Unit / Building Graphics…", command=self.configure_unit_images)
        assets_menu.add_command(label="Auto-detect Game Files", command=self.auto_detect_game_assets)
        assets_menu.add_command(label="Reload Current Tileset", command=lambda: self.load_assets_for_current_map(show_errors=True))
        assets_menu.add_command(label="Show Asset Report", command=self.show_asset_report)
        assets_menu.add_separator()
        assets_menu.add_command(label="Clear Configured Game Folder", command=self.clear_game_assets)
        menu.add_cascade(label="Game Assets", menu=assets_menu)

        tools_menu = tk.Menu(menu, tearoff=False)
        tools_menu.add_command(label="Round-Trip Integrity Test", command=self.roundtrip_test)
        tools_menu.add_command(label="Run Validation", accelerator="F5", command=self.run_validation)
        tools_menu.add_command(label="Repair Smart Terrain / Shorelines", command=self.repair_smart_terrain)
        tools_menu.add_command(label="Replace Terrain Material…", command=self.replace_terrain_material_dialog)
        tools_menu.add_command(label="Generate Custom Map…", command=self.generate_custom_map_dialog)
        tools_menu.add_separator()
        tools_menu.add_command(label="Resize / Crop / Pad Map…", command=self.resize_map_dialog)
        tools_menu.add_command(label="Scale a PUD File…", command=self.scale_map_dialog)
        tools_menu.add_command(label="Decorate Solid Terrain…", command=self.decorate_terrain_dialog)
        tools_menu.add_command(label="Combine Four Maps (2×2)…", command=self.combine_four_maps_dialog)
        tools_menu.add_command(label="Rotate / Flip Entire Map…", command=self.transform_map_dialog)
        tools_menu.add_separator()
        tools_menu.add_command(label="Bulk Object Tools…", command=self.bulk_object_tools_dialog)
        tools_menu.add_command(label="Auto-Repair Object Placement…", command=self.auto_repair_objects_dialog)
        tools_menu.add_command(label="Map Audit Report…", accelerator="Shift+F5", command=self.map_audit_dialog)
        tools_menu.add_separator()
        tools_menu.add_command(label="Repair Tree / Rock Gameplay Flags", command=self.repair_tree_rock_flags)
        tools_menu.add_command(label="Repair Dark Grass Buildability", command=self.repair_dark_grass_buildability)
        tools_menu.add_command(label="Rebuild SQM as Passable", command=self.rebuild_sqm_passable)
        menu.add_cascade(label="Tools", menu=tools_menu)

        help_menu = tk.Menu(menu, tearoff=False)
        help_menu.add_command(label="User Guide", accelerator="F1", command=self.open_help)
        help_menu.add_command(label="Getting Started", command=lambda: self.open_help("getting-started"))
        help_menu.add_command(label="Game Asset Setup", command=lambda: self.open_help("game-assets"))
        help_menu.add_command(label="Keyboard Shortcuts", command=lambda: self.open_help("keyboard-shortcuts"))
        help_menu.add_command(label="Troubleshooting", command=lambda: self.open_help("troubleshooting"))
        help_menu.add_separator()
        help_menu.add_command(label="About PUD Studio", command=self.show_about)
        menu.add_cascade(label="Help", menu=help_menu)

        self.config(menu=menu)

    def _build_ui(self):
        # Persistent command strip keeps the primary editor actions visible in
        # every workspace instead of burying them in menus.
        commandbar = ttk.Frame(self, style="Panel.TFrame", padding=(8, 6))
        commandbar.pack(side="top", fill="x")
        ttk.Label(commandbar, text=f"PUD Studio {APP_VERSION}", style="Header.TLabel").pack(side="left", padx=(2, 10))
        ttk.Button(commandbar, text="New", width=0, command=self.new_map_dialog).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Open", width=0, command=self.open_dialog).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Save", width=0, command=self.save, style="Accent.TButton").pack(side="left", padx=2)
        ttk.Separator(commandbar, orient="vertical").pack(side="left", fill="y", padx=8, pady=2)
        ttk.Button(commandbar, text="Undo", width=0, command=self.undo).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Redo", width=0, command=self.redo).pack(side="left", padx=2)
        ttk.Separator(commandbar, orient="vertical").pack(side="left", fill="y", padx=8, pady=2)
        ttk.Button(commandbar, text="Generate World", width=0, command=self.generate_custom_map_dialog).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Validate", width=0, command=self.run_validation).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Map Audit", width=0, command=self.map_audit_dialog).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Go to Tile…", width=0, command=self.go_to_tile_dialog).pack(side="left", padx=2)
        ttk.Button(commandbar, text="Help  F1", width=0, command=self.open_help).pack(side="right", padx=2)
        # Respect native font metrics and high-DPI scaling when sizing the command strip.
        commandbar.update_idletasks()
        min_width, min_height = self.minsize()
        self.minsize(max(min_width, commandbar.winfo_reqwidth()), min_height)

        self.status_var = tk.StringVar(value="Ready")
        statusbar = ttk.Frame(self, style="Panel.TFrame")
        statusbar.pack(side="bottom", fill="x")
        ttk.Label(statusbar, textvariable=self.status_var, anchor="w", style="Status.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Label(statusbar, textvariable=self.status_context_var, anchor="e", style="StatusMuted.TLabel").pack(side="right")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)

        self.map_tab = ttk.Frame(self.notebook)
        self.units_tab = ttk.Frame(self.notebook)
        self.players_tab = ttk.Frame(self.notebook)
        self.advanced_tab = ttk.Frame(self.notebook)

        self.notebook.add(self.map_tab, text="Map Editor")
        self.notebook.add(self.units_tab, text="Object List")
        self.notebook.add(self.players_tab, text="Players")
        self.notebook.add(self.advanced_tab, text="Advanced Data")

        self.advanced_notebook = ttk.Notebook(self.advanced_tab)
        self.advanced_notebook.pack(fill="both", expand=True)
        self.udta_tab = ttk.Frame(self.advanced_notebook)
        self.ugrd_tab = ttk.Frame(self.advanced_notebook)
        self.chunks_tab = ttk.Frame(self.advanced_notebook)
        self.validation_tab = ttk.Frame(self.advanced_notebook)
        self.advanced_notebook.add(self.udta_tab, text="Unit Data (UDTA)")
        self.advanced_notebook.add(self.ugrd_tab, text="Upgrade Data (UGRD)")
        self.advanced_notebook.add(self.chunks_tab, text="Chunks / Hex")
        self.advanced_notebook.add(self.validation_tab, text="Validation / Analysis")

        self._build_map_tab()
        self._build_units_tab()
        self._build_udta_tab()
        self._build_ugrd_tab()
        self._build_players_tab()
        self._build_chunks_tab()
        self._build_validation_tab()

    def _bind_shortcuts(self):
        self.bind_all("<Control-n>", lambda _e: self.new_map_dialog())
        self.bind_all("<Control-o>", lambda _e: self.open_dialog())
        self.bind_all("<Control-s>", lambda _e: self.save())
        self.bind_all("<Control-Shift-S>", lambda _e: self.save_as())
        self.bind_all("<Control-Shift-C>", lambda _e: self.export_map_png_to_clipboard())
        self.bind_all("<Control-z>", lambda _e: self.undo())
        self.bind_all("<Control-y>", lambda _e: self.redo())
        self.bind_all("<Control-c>", self._shortcut_copy)
        self.bind_all("<Control-v>", self._shortcut_paste)
        self.bind_all("<Control-d>", self._shortcut_duplicate_objects)
        self.bind_all("<Delete>", self._shortcut_delete_objects)
        self.bind_all("<Control-Key-1>", lambda _e: self._set_edit_mode("Terrain"))
        self.bind_all("<Control-Key-2>", lambda _e: self._set_edit_mode("Objects"))
        self.bind_all("<Control-g>", lambda _e: self.generate_custom_map_dialog())
        self.bind("<Control-l>", self.go_to_tile_dialog)
        self.bind("<Escape>", self._cancel_terrain_region)
        self.bind("<F5>", self.run_validation)
        self.bind("<Shift-F5>", lambda _event: self.map_audit_dialog())

    # ------------------------------------------------------------------
    # Map tab
    # ------------------------------------------------------------------

    def _make_scrollable_map_panel(self, parent, width: int, name: str):
        """Create a side panel with its own visible horizontal and vertical scrollbars.

        The map canvas keeps its independent map scrollbars. These panel scrollbars
        are specifically for controls that do not fit on smaller displays or at
        high Windows display scaling.
        """
        shell = ttk.Frame(parent, width=width + 20)
        panel_canvas = tk.Canvas(shell, width=width, highlightthickness=0, borderwidth=0)
        vbar = ttk.Scrollbar(shell, orient="vertical", command=panel_canvas.yview)
        hbar = ttk.Scrollbar(shell, orient="horizontal", command=panel_canvas.xview)
        panel_canvas.configure(xscrollcommand=hbar.set, yscrollcommand=vbar.set)
        panel_canvas.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        shell.rowconfigure(0, weight=1)
        shell.columnconfigure(0, weight=1)

        inner = ttk.Frame(panel_canvas, width=width)
        window_id = panel_canvas.create_window((0, 0), window=inner, anchor="nw")

        def update_scrollregion(_event=None):
            panel_canvas.configure(scrollregion=panel_canvas.bbox("all"))

        def resize_inner(event):
            # Fill available width, but retain the requested minimum so the
            # horizontal bar becomes useful when the pane is narrowed.
            requested = max(width, inner.winfo_reqwidth())
            panel_canvas.itemconfigure(window_id, width=max(event.width, requested))
            update_scrollregion()

        inner.bind("<Configure>", update_scrollregion)
        panel_canvas.bind("<Configure>", resize_inner)

        setattr(self, f"{name}_panel_canvas", panel_canvas)
        setattr(self, f"{name}_panel_vbar", vbar)
        setattr(self, f"{name}_panel_hbar", hbar)
        return shell, inner

    def _build_map_tab(self):
        outer = ttk.Panedwindow(self.map_tab, orient="horizontal")
        outer.pack(fill="both", expand=True, padx=4, pady=4)

        left = ttk.Frame(outer, width=370)
        center = ttk.Frame(outer)
        right_shell, right = self._make_scrollable_map_panel(outer, 310, "right")
        outer.add(left, weight=0)
        outer.add(center, weight=1)
        outer.add(right_shell, weight=0)

        # The left side is task-oriented. Terrain and object placement each get
        # their own workspace instead of sharing one long stack of unrelated controls.
        self.left_mode_notebook = ttk.Notebook(left)
        self.left_mode_notebook.pack(fill="both", expand=True)
        terrain_page = ttk.Frame(self.left_mode_notebook)
        objects_page = ttk.Frame(self.left_mode_notebook)
        self.left_mode_notebook.add(terrain_page, text="Terrain")
        self.left_mode_notebook.add(objects_page, text="Units & Buildings")
        self.left_mode_notebook.bind("<<NotebookTabChanged>>", self._left_mode_tab_changed)
        terrain_scroll, terrain_panel = self._make_scrollable_map_panel(terrain_page, 342, "terrain")

        # ----------------------------- Terrain palette -----------------------------
        ttk.Label(terrain_panel, text="Terrain Palette", style="Title.TLabel").pack(anchor="w", padx=10, pady=(10, 2))
        self.asset_status_var = tk.StringVar(value="No Warcraft II game tileset loaded")
        ttk.Label(terrain_panel, textvariable=self.asset_status_var, style="Muted.TLabel", wraplength=310).pack(
            anchor="w", padx=10, pady=(0, 6)
        )
        ttk.Button(terrain_panel, text="Configure Warcraft II Game Folder", command=self.configure_game_assets).pack(
            fill="x", padx=10, pady=(0, 8)
        )

        self.palette_category_var = tk.StringVar(value=CATEGORY_LABELS["used"])
        self.palette_category_map = {label: key for key, label in CATEGORY_LABELS.items()}
        category_combo = ttk.Combobox(
            terrain_panel,
            state="readonly",
            textvariable=self.palette_category_var,
            values=list(CATEGORY_LABELS.values()),
        )
        category_combo.pack(fill="x", padx=10, pady=(0, 6))
        category_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_palette())

        palette_frame = ttk.Frame(terrain_panel)
        palette_frame.pack(fill="x", padx=10, pady=(0, 6))
        self.palette_tree = ttk.Treeview(palette_frame, columns=("id", "use", "kind"), show="headings", height=5)
        self.palette_tree.heading("id", text="Tile")
        self.palette_tree.heading("use", text="Used")
        self.palette_tree.heading("kind", text="Terrain family")
        self.palette_tree.column("id", width=70, anchor="center")
        self.palette_tree.column("use", width=46, anchor="e")
        self.palette_tree.column("kind", width=160, anchor="w")
        self.palette_tree.pack(side="left", fill="both", expand=True)
        palette_scroll = ttk.Scrollbar(palette_frame, orient="vertical", command=self.palette_tree.yview)
        palette_scroll.pack(side="right", fill="y")
        self.palette_tree.configure(yscrollcommand=palette_scroll.set)
        self.palette_tree.bind("<<TreeviewSelect>>", self._palette_selected)

        preview_row = ttk.Frame(terrain_panel)
        preview_row.pack(fill="x", padx=10, pady=(0, 6))
        self.tile_preview_label = ttk.Label(preview_row, text="Select a tile")
        self.tile_preview_label.pack(side="left")
        self.tile_preview_photo = None

        terrain_actions = ttk.LabelFrame(terrain_page, text="Paint Terrain")
        self.placement_mode_var = tk.StringVar(value="Smart Terrain")
        ttk.Combobox(
            terrain_actions,
            state="readonly",
            textvariable=self.placement_mode_var,
            values=("Smart Terrain", "Solid Material", "Raw Tile"),
        ).grid(row=0, column=0, columnspan=4, sticky="ew", padx=6, pady=6)

        self.material_var = tk.StringVar(value=MATERIAL_LABELS["light_ground"])
        self.material_key_by_label = {label: key for key, label in MATERIAL_LABELS.items()}
        material_combo = ttk.Combobox(
            terrain_actions,
            state="readonly",
            textvariable=self.material_var,
            values=list(MATERIAL_LABELS.values()),
        )
        material_combo.grid(row=1, column=0, columnspan=4, sticky="ew", padx=6, pady=(0, 6))

        for column, (label, material_key) in enumerate((
            ("Land", "light_ground"), ("Water", "dark_water"),
            ("Trees", "forest"), ("Rock", "mountains"),
        )):
            ttk.Button(
                terrain_actions,
                text=label,
                width=0,
                command=lambda key=material_key: self._set_smart_material(key),
            ).grid(row=2, column=column, sticky="ew", padx=3, pady=3)
            terrain_actions.columnconfigure(column, weight=1)

        ttk.Label(terrain_actions, text="Brush").grid(row=3, column=0, sticky="w", padx=6, pady=5)
        self.brush_size_var = tk.StringVar(value="3")
        ttk.Combobox(
            terrain_actions,
            state="readonly",
            textvariable=self.brush_size_var,
            values=("1", "3", "5", "7", "9"),
            width=6,
        ).grid(row=3, column=1, sticky="ew", padx=3, pady=5)
        self.brush_var = tk.StringVar(value="0x0050")
        ttk.Entry(terrain_actions, textvariable=self.brush_var, width=10).grid(row=3, column=2, sticky="ew", padx=3, pady=5)
        ttk.Button(terrain_actions, text="Use ID", width=0, command=self.set_brush_from_entry).grid(
            row=3, column=3, sticky="ew", padx=3, pady=5
        )

        self.random_variants_var = tk.BooleanVar(value=True)
        self.sync_movement_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(terrain_actions, text="Natural visual variants", variable=self.random_variants_var).grid(
            row=4, column=0, columnspan=4, sticky="w", padx=6, pady=2
        )
        ttk.Checkbutton(terrain_actions, text="Keep movement maps synchronized", variable=self.sync_movement_var).grid(
            row=5, column=0, columnspan=4, sticky="w", padx=6, pady=2
        )

        self.tool_var = tk.StringVar(value="Brush")
        self.tool_buttons = {}
        terrain_tools = ttk.LabelFrame(terrain_page, text="Terrain Tools")
        for column, name in enumerate(TERRAIN_BRUSH_TOOLS):
            button = ttk.Radiobutton(
                terrain_tools,
                text=name,
                variable=self.tool_var,
                value=name,
                command=self._tool_changed,
                style="Tool.TRadiobutton",
            )
            button.grid(row=0, column=column, sticky="ew", padx=2, pady=4)
            terrain_tools.columnconfigure(column, weight=1)
            self.tool_buttons[name] = button

        region_tools = ttk.LabelFrame(terrain_page, text="Terrain Region")
        select_region = ttk.Radiobutton(
            region_tools, text="Select Region", variable=self.tool_var, value="Select Region",
            command=self._tool_changed, style="Tool.TRadiobutton",
        )
        select_region.pack(side="left", expand=True, fill="x", padx=3, pady=4)
        self.tool_buttons["Select Region"] = select_region
        self.copy_region_button = ttk.Button(region_tools, text="Copy", width=0, command=self.copy_terrain_region)
        self.copy_region_button.pack(side="left", expand=True, fill="x", padx=3, pady=4)
        self.paste_region_button = ttk.Button(region_tools, text="Paste", width=0, command=self.start_terrain_paste)
        self.paste_region_button.pack(side="left", expand=True, fill="x", padx=3, pady=4)

        # Keep the editing controls visible while the palette scrolls.
        region_tools.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        terrain_tools.pack(side="bottom", fill="x", padx=10, pady=6)
        terrain_actions.pack(side="bottom", fill="x", padx=10, pady=6)
        terrain_scroll.pack(fill="both", expand=True)

        # ------------------------------ Object palette ------------------------------
        ttk.Label(objects_page, text="Place Units & Buildings", style="Title.TLabel").pack(
            anchor="w", padx=10, pady=(10, 2)
        )
        ttk.Label(
            objects_page,
            text="Choose an object below, then click the map. The green box is the real footprint.",
            style="Muted.TLabel",
            wraplength=335,
        ).pack(anchor="w", padx=10, pady=(0, 8))

        search_row = ttk.Frame(objects_page)
        search_row.pack(fill="x", padx=10, pady=(0, 6))
        self.object_search_var = tk.StringVar()
        object_search = ttk.Entry(search_row, textvariable=self.object_search_var)
        object_search.pack(side="left", fill="x", expand=True)
        ttk.Button(search_row, text="Clear", command=lambda: self.object_search_var.set("")).pack(side="left", padx=(5, 0))
        self.object_search_var.trace_add("write", lambda *_args: self.refresh_object_palette())

        filter_row = ttk.Frame(objects_page)
        filter_row.pack(fill="x", padx=10, pady=(0, 6))
        self.object_category_var = tk.StringVar(value="All Objects")
        object_category = ttk.Combobox(
            filter_row,
            state="readonly",
            textvariable=self.object_category_var,
            values=("All Objects",) + OBJECT_CATEGORY_ORDER,
            width=17,
        )
        object_category.pack(side="left", fill="x", expand=True)
        object_category.bind("<<ComboboxSelected>>", lambda _e: self.refresh_object_palette())
        self.object_owner_var = tk.StringVar(value=PLAYER_LABELS[0])
        owner_combo = ttk.Combobox(
            filter_row,
            state="readonly",
            textvariable=self.object_owner_var,
            values=PLAYER_LABELS,
            width=18,
        )
        owner_combo.pack(side="left", fill="x", expand=True, padx=(6, 0))
        owner_combo.bind("<<ComboboxSelected>>", self._object_owner_changed)

        object_tree_frame = ttk.Frame(objects_page)
        object_tree_frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        self.object_palette_tree = ttk.Treeview(
            object_tree_frame, show="tree", selectmode="browse", height=8, style="Object.Treeview"
        )
        self.object_palette_tree.column("#0", width=315, stretch=True)
        self.object_palette_tree.pack(side="left", fill="both", expand=True)
        object_scroll = ttk.Scrollbar(object_tree_frame, orient="vertical", command=self.object_palette_tree.yview)
        object_scroll.pack(side="right", fill="y")
        self.object_palette_tree.configure(yscrollcommand=object_scroll.set)
        self.object_palette_tree.bind("<<TreeviewSelect>>", self._object_palette_selected)
        self.object_palette_tree.bind("<Double-1>", lambda _e: self._choose_object_for_placement())

        object_preview = ttk.LabelFrame(objects_page, text="Selected Object")
        object_preview.pack(fill="x", padx=10, pady=6)
        self.object_palette_preview_label = ttk.Label(object_preview, text="Select a unit or building")
        self.object_palette_preview_label.pack(side="left", padx=8, pady=8)
        self.object_palette_preview_photo = None
        self.object_palette_info_var = tk.StringVar(value="")
        ttk.Label(object_preview, textvariable=self.object_palette_info_var, justify="left", wraplength=225).pack(
            side="left", fill="x", expand=True, padx=(0, 8), pady=8
        )

        object_buttons = ttk.Frame(objects_page)
        object_buttons.pack(fill="x", padx=10, pady=(2, 6))
        ttk.Button(
            object_buttons,
            text="Place Selected",
            command=self._choose_object_for_placement,
            style="Accent.TButton",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", padx=2, pady=2)
        ttk.Button(
            object_buttons,
            text="Select / Move",
            command=lambda: self._set_object_tool("Select / Drag Objects"),
        ).grid(row=1, column=0, sticky="ew", padx=2, pady=2)
        ttk.Button(
            object_buttons,
            text="Delete Tool",
            command=lambda: self._set_object_tool("Delete Object"),
            style="Danger.TButton",
        ).grid(row=1, column=1, sticky="ew", padx=2, pady=2)
        ttk.Button(object_buttons, text="★ Favorite", command=self._toggle_object_favorite).grid(
            row=2, column=0, sticky="ew", padx=2, pady=2
        )
        ttk.Button(object_buttons, text="Open Object List", command=lambda: self.notebook.select(self.units_tab)).grid(
            row=2, column=1, sticky="ew", padx=2, pady=2
        )
        object_buttons.columnconfigure(0, weight=1)
        object_buttons.columnconfigure(1, weight=1)

        placement_checks = ttk.Frame(objects_page)
        placement_checks.pack(fill="x", padx=10, pady=(0, 8))
        ttk.Checkbutton(placement_checks, text="Prevent overlap", variable=self.prevent_overlap_var).pack(side="left")
        ttk.Checkbutton(placement_checks, text="Check land / water", variable=self.check_terrain_var).pack(
            side="left", padx=(12, 0)
        )

        # ------------------------------ Center canvas ------------------------------
        modebar = ttk.Frame(center)
        modebar.pack(fill="x", padx=4, pady=(0, 4))
        self.edit_mode_var = tk.StringVar(value="Terrain")
        ttk.Radiobutton(
            modebar,
            text="Terrain  Ctrl+1",
            variable=self.edit_mode_var,
            value="Terrain",
            command=self._edit_mode_changed,
            style="Tool.TRadiobutton",
        ).pack(side="left", padx=(4, 2), pady=3)
        ttk.Radiobutton(
            modebar,
            text="Units & Buildings  Ctrl+2",
            variable=self.edit_mode_var,
            value="Objects",
            command=self._edit_mode_changed,
            style="Tool.TRadiobutton",
        ).pack(side="left", padx=2, pady=3)
        self.grid_var = tk.BooleanVar(value=False)
        self.units_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(modebar, text="Grid", variable=self.grid_var, command=self._toggle_grid).pack(side="left", padx=2)
        ttk.Checkbutton(modebar, text="Objects", variable=self.units_var, command=self._toggle_units).pack(side="left", padx=2)

        toolbar = ttk.Frame(center)
        toolbar.pack(fill="x", padx=4, pady=(0, 4))
        ttk.Label(toolbar, text="Layer").pack(side="left")
        self.layer_combo = ttk.Combobox(
            toolbar,
            state="readonly",
            width=14,
            values=("Terrain", "Buildability", "SQM Pathing", "Oil Map", "Region Map"),
        )
        self.layer_combo.set("Terrain")
        self.layer_combo.pack(side="left", padx=(4, 8))
        self.layer_combo.bind("<<ComboboxSelected>>", self._layer_changed)
        ttk.Label(toolbar, text="Zoom").pack(side="left")
        self.zoom_combo = ttk.Combobox(
            toolbar,
            state="readonly",
            width=8,
            values=tuple(f"{pixels * 3.125:g}%" for pixels in ZOOM_TILE_PIXELS),
        )
        self.zoom_combo.set("25%")
        self.zoom_combo.pack(side="left", padx=(4, 3))
        self.zoom_combo.bind("<<ComboboxSelected>>", self._zoom_changed)
        ttk.Button(toolbar, text="Fit Map", width=0, command=self._fit_map).pack(side="left", padx=(0, 4))

        overlaybar = ttk.Frame(center)
        overlaybar.pack(fill="x", padx=4, pady=(0, 4))
        ttk.Label(overlaybar, text="Ranges", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        ttk.Checkbutton(overlaybar, text="Attack", variable=self.attack_range_var, command=self._overlay_toggle_changed).pack(side="left", padx=2)
        ttk.Checkbutton(overlaybar, text="Sight", variable=self.sight_range_var, command=self._overlay_toggle_changed).pack(side="left", padx=2)
        ttk.Checkbutton(overlaybar, text="AI", variable=self.ai_range_var, command=self._overlay_toggle_changed).pack(side="left", padx=2)
        ttk.Separator(overlaybar, orient="vertical").pack(side="left", fill="y", padx=4, pady=2)
        ttk.Checkbutton(overlaybar, text="Buildability", variable=self.buildability_overlay_var, command=self._overlay_toggle_changed).pack(side="left", padx=2)
        ttk.Checkbutton(overlaybar, text="Brush preview", variable=self.brush_preview_enabled_var, command=self._overlay_toggle_changed).pack(side="left", padx=2)

        canvas_frame = ttk.Frame(center)
        canvas_frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(
            canvas_frame,
            background="#101419",
            highlightthickness=1,
            highlightbackground="#34404c",
            highlightcolor="#3c8dde",
        )
        self.map_hbar = ttk.Scrollbar(canvas_frame, orient="horizontal", command=self.canvas.xview)
        self.map_vbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=self._canvas_xscroll, yscrollcommand=self._canvas_yscroll)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.map_vbar.grid(row=0, column=1, sticky="ns")
        self.map_hbar.grid(row=1, column=0, sticky="ew")
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)

        self.canvas_hud = tk.Label(
            canvas_frame, textvariable=self.canvas_hud_var, justify="left", anchor="nw",
            background="#0c1218", foreground="#e9f2f9", padx=9, pady=6,
            relief="solid", borderwidth=1, font=("TkDefaultFont", 9),
        )
        self.canvas_hud.place(x=10, y=10)

        self.canvas.bind("<Button-1>", self._canvas_left_down)
        self.canvas.bind("<B1-Motion>", self._canvas_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self._canvas_left_up)
        self.canvas.bind("<ButtonPress-2>", self._canvas_pan_start)
        self.canvas.bind("<B2-Motion>", self._canvas_pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self._canvas_pan_end)
        self.canvas.bind("<Button-3>", self._canvas_right_click)
        self.canvas.bind("<Motion>", self._canvas_motion)
        self.canvas.bind("<MouseWheel>", self._canvas_mousewheel)
        self.canvas.bind("<Button-4>", lambda event: self._canvas_mousewheel(event, direction=-1))
        self.canvas.bind("<Button-5>", lambda event: self._canvas_mousewheel(event, direction=1))
        self.canvas.bind("<Leave>", self._canvas_leave)
        self.canvas.bind("<Configure>", self._schedule_viewport_refresh)

        self.object_context_menu = tk.Menu(
            self.canvas,
            tearoff=False,
            background="#202730",
            foreground="#edf3f8",
            activebackground="#2f6fae",
            activeforeground="#ffffff",
        )
        self.object_context_menu.add_command(label="Copy", command=self.copy_selected_objects)
        self.object_context_menu.add_command(label="Paste Here", command=self.paste_objects)
        self.object_context_menu.add_command(label="Duplicate", command=self.duplicate_selected_objects)
        self.object_context_menu.add_separator()
        self.object_context_menu.add_command(label="Delete", command=self.delete_unit)

        # ------------------------------- Right panel -------------------------------
        metadata = ttk.LabelFrame(right, text="Map")
        metadata.pack(fill="x", padx=8, pady=8)
        self.desc_var = tk.StringVar()
        ttk.Entry(metadata, textvariable=self.desc_var).grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=6)
        era_values = tuple(f"{key} — {value}" for key, value in ERA_NAMES.items())
        self.era_var = tk.StringVar()
        self.erax_var = tk.StringVar()
        ttk.Combobox(metadata, state="readonly", textvariable=self.era_var, values=era_values, width=16).grid(
            row=1, column=0, sticky="ew", padx=(6, 3), pady=(0, 6)
        )
        ttk.Combobox(
            metadata,
            state="readonly",
            textvariable=self.erax_var,
            values=("None",) + era_values,
            width=16,
        ).grid(row=1, column=1, sticky="ew", padx=(3, 6), pady=(0, 6))
        ttk.Button(metadata, text="Apply Map Settings", command=self.apply_metadata).grid(
            row=2, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 6)
        )
        for variable in (self.desc_var, self.era_var, self.erax_var):
            variable.trace_add("write", lambda *_args: self._update_title())
        metadata.columnconfigure(0, weight=1)
        metadata.columnconfigure(1, weight=1)

        minimap = ttk.LabelFrame(right, text="Mini Map")
        minimap.pack(fill="x", padx=8, pady=8)
        mini_toolbar = ttk.Frame(minimap)
        mini_toolbar.pack(fill="x", padx=6, pady=(6, 0))
        self.minimap_mode_var = tk.StringVar(value="Exact Tiles + Sprites")
        ttk.Combobox(
            mini_toolbar,
            state="readonly",
            width=20,
            textvariable=self.minimap_mode_var,
            values=("Exact Tiles + Sprites", "Exact Terrain Only", "Buildability Heat Map"),
        ).pack(side="left", fill="x", expand=True)
        self.minimap_mode_var.trace_add("write", lambda *_args: self.after_idle(self._refresh_minimap))
        self.minimap_owner_outline_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            mini_toolbar,
            text="Owners",
            variable=self.minimap_owner_outline_var,
            command=self._refresh_minimap,
        ).pack(side="left", padx=(6, 0))
        self.minimap_canvas = tk.Canvas(
            minimap,
            width=286,
            height=205,
            background="#0b0f13",
            highlightthickness=1,
            highlightbackground="#3a4652",
            cursor="fleur",
        )
        self.minimap_canvas.pack(fill="x", padx=6, pady=6)
        self.minimap_canvas.bind("<Button-1>", self._minimap_pan)
        self.minimap_canvas.bind("<B1-Motion>", self._minimap_pan)
        self.minimap_canvas.bind("<Configure>", lambda _e: self.after_idle(self._refresh_minimap))
        self.minimap_photo = None
        self._minimap_geometry = None

        selected_frame = ttk.LabelFrame(right, text="Selection")
        selected_frame.pack(fill="x", padx=8, pady=8)
        self.object_inspector_var = tk.StringVar(value="Nothing selected")
        ttk.Label(selected_frame, textvariable=self.object_inspector_var, justify="left", wraplength=280).pack(
            anchor="w", padx=8, pady=8
        )
        selected_buttons = ttk.Frame(selected_frame)
        selected_buttons.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(selected_buttons, text="Copy", command=self.copy_selected_objects).pack(side="left", fill="x", expand=True, padx=2)
        ttk.Button(selected_buttons, text="Duplicate", command=self.duplicate_selected_objects).pack(side="left", fill="x", expand=True, padx=2)
        ttk.Button(selected_buttons, text="Delete", command=self.delete_unit, style="Danger.TButton").pack(side="left", fill="x", expand=True, padx=2)

        stats = ttk.LabelFrame(right, text="Map Summary")
        stats.pack(fill="x", padx=8, pady=8)
        self.map_stats_var = tk.StringVar(value="")
        ttk.Label(stats, textvariable=self.map_stats_var, justify="left", wraplength=280).pack(
            anchor="w", padx=8, pady=8
        )

        quick = ttk.LabelFrame(right, text="Map Tools")
        quick.pack(fill="x", padx=8, pady=8)
        ttk.Button(quick, text="Picture → Playable Map…", command=self.import_graphic_as_tiles, style="Accent.TButton").pack(
            fill="x", padx=6, pady=4
        )
        ttk.Button(quick, text="Generate Custom Map", command=self.generate_custom_map_dialog).pack(fill="x", padx=6, pady=4)
        ttk.Button(quick, text="Repair Terrain & Shores", command=self.repair_smart_terrain).pack(fill="x", padx=6, pady=4)
        ttk.Button(quick, text="Validate Map", command=self.run_validation).pack(fill="x", padx=6, pady=4)
        ttk.Button(quick, text="Export Map PNG", command=self.export_map_png).pack(fill="x", padx=6, pady=4)
        ttk.Button(quick, text="Export Map PNG to Clipboard", command=self.export_map_png_to_clipboard).pack(fill="x", padx=6, pady=4)

        self.refresh_object_palette()
        self._edit_mode_changed()

    def _left_mode_tab_changed(self, _event=None):
        if not hasattr(self, "left_mode_notebook"):
            return
        selected = self.left_mode_notebook.index(self.left_mode_notebook.select())
        desired = "Terrain" if selected == 0 else "Objects"
        if hasattr(self, "edit_mode_var") and self.edit_mode_var.get() != desired:
            self.edit_mode_var.set(desired)
            self._edit_mode_changed()

    def _object_category(self, type_id: int, name: str) -> str:
        lower = name.casefold()
        if type_id in self.object_favorites:
            favorite = True
        else:
            favorite = False
        if type_id in (0x56, 0x57, 0x5C, 0x5D):
            category = "Resources"
        elif type_id in (0x5E, 0x5F):
            category = "Start Locations"
        elif any(token in lower for token in ("peasant", "peon")):
            category = "Workers"
        elif any(token in lower for token in ("gryphon", "dragon", "flying machine", "zeppelin")):
            category = "Air Units"
        elif any(token in lower for token in (
            "tanker", "transport", "destroyer", "battleship", "juggern", "submarine", "turtle", "ship"
        )):
            category = "Naval Units"
        elif any(token in lower for token in (
            "lothar", "uther", "dane", "alleria", "turalyon", "kurdran", "khadgar", "grom", "zuljin",
            "dentarg", "teron", "cho'gall", "deathwing", "gul'dan", "hero"
        )):
            category = "Heroes"
        elif any(token in lower for token in ("sheep", "seal", "boar", "critter", "skeleton", "daemon")):
            category = "Critters / Neutral"
        else:
            try:
                footprint = self._object_footprint(type_id)
            except Exception:
                footprint = (1, 1)
            building_words = (
                "hall", "keep", "castle", "fortress", "farm", "barracks", "mill", "smith", "tower",
                "shipyard", "foundry", "refinery", "platform", "stables", "aviary", "church", "altar",
                "temple", "roost", "mound", "inventor", "academy", "building", "wall"
            )
            if footprint != (1, 1) or any(token in lower for token in building_words):
                category = "Buildings"
            elif not name or "unknown" in lower or "reserved" in lower:
                category = "Unknown / Reserved"
            else:
                category = "Land Units"
        return "Favorites" if favorite and self.object_category_var.get() == "Favorites" else category

    def _object_palette_icon_image(self, type_id: int, category: str, owner: int | None = None):
        """Return a 42x42 palette icon using prepared Remastered HD art.

        Beta 0.34 intentionally used synthetic ID placeholders in the object
        tree because decoding the original giant atlas PNGs from Tk's UI thread
        was too expensive.  The current loader already prepares the representative
        HD frames in a worker thread and keeps them in a compact persistent cache,
        so the palette can safely use those prepared frames directly.
        """
        if owner is None:
            try:
                owner = self._combo_int(self.object_owner_var.get(), 0)
            except Exception:
                owner = 0
        try:
            sprite = self.unit_asset_manager.image_for(type_id, 38, owner=int(owner))
        except Exception:
            sprite = None

        image = Image.new("RGBA", (42, 42), (18, 23, 29, 255))
        if sprite is not None:
            sprite = sprite.convert("RGBA").copy()
            if sprite.width > 38 or sprite.height > 38:
                sprite.thumbnail((38, 38), Image.Resampling.LANCZOS)
            # Keep the art centered in the Treeview row. Buildings, ships and
            # tall units retain their aspect ratio instead of being stretched.
            x = (42 - sprite.width) // 2
            y = (42 - sprite.height) // 2
            image.alpha_composite(sprite, (x, y))
            return image

        # True last-resort fallback for reserved/unknown object IDs only.
        seed = (type_id * 2654435761) & 0xFFFFFF
        color = (55 + ((seed >> 16) & 0x7F), 55 + ((seed >> 8) & 0x7F), 55 + (seed & 0x7F), 255)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((2, 2, 39, 39), radius=6, fill=color, outline=(220, 230, 240, 220), width=1)
        label = "B" if category == "Buildings" else "R" if category == "Resources" else f"{type_id:02X}"
        draw.text((21, 21), label, anchor="mm", fill=(10, 14, 18, 255))
        return image

    def _object_palette_icon(self, type_id: int, category: str, owner: int | None = None):
        return ImageTk.PhotoImage(self._object_palette_icon_image(type_id, category, owner))

    def refresh_object_palette(self):
        if not hasattr(self, "object_palette_tree"):
            return
        previous_type = None
        selection = self.object_palette_tree.selection()
        if selection:
            previous_type = self._object_type_from_palette_iid(selection[0])
        self.object_palette_tree.delete(*self.object_palette_tree.get_children())
        self.object_palette_photos = []
        query = self.object_search_var.get().strip().casefold() if hasattr(self, "object_search_var") else ""
        category_filter = self.object_category_var.get() if hasattr(self, "object_category_var") else "All Objects"

        grouped: dict[str, list[tuple[int, str]]] = {category: [] for category in OBJECT_CATEGORY_ORDER}
        for type_id in sorted(self.unit_names):
            name = self.unit_names.get(type_id, f"Unknown type 0x{type_id:02X}")
            category = self._object_category(type_id, name)
            if category_filter == "Favorites":
                if type_id not in self.object_favorites:
                    continue
                category = "Favorites"
            elif category_filter != "All Objects" and category != category_filter:
                continue
            if query and query not in name.casefold() and query not in f"{type_id:02x}" and query not in category.casefold():
                continue
            grouped.setdefault(category, []).append((type_id, name))

        order = ("Favorites",) if category_filter == "Favorites" else OBJECT_CATEGORY_ORDER
        inserted = 0
        for category in order:
            items = grouped.get(category, [])
            if not items:
                continue
            parent = self.object_palette_tree.insert("", "end", iid=f"group:{category}", text=f"{category}  ({len(items)})", open=True)
            for type_id, name in items:
                icon = self._object_palette_icon(type_id, category)
                self.object_palette_photos.append(icon)
                footprint = self._object_footprint(type_id)
                star = "★ " if type_id in self.object_favorites else ""
                iid = f"object:{type_id}"
                self.object_palette_tree.insert(
                    parent,
                    "end",
                    iid=iid,
                    text=f"{star}{name}    [0x{type_id:02X}]    {footprint[0]}×{footprint[1]}",
                    image=icon,
                )
                inserted += 1
        if previous_type is not None and self.object_palette_tree.exists(f"object:{previous_type}"):
            iid = f"object:{previous_type}"
            self.object_palette_tree.selection_set(iid)
            self.object_palette_tree.see(iid)
        elif inserted == 0:
            self.object_palette_tree.insert("", "end", text="No matching objects")

    @staticmethod
    def _object_type_from_palette_iid(iid: str | None) -> int | None:
        if not iid or not iid.startswith("object:"):
            return None
        try:
            return int(iid.split(":", 1)[1])
        except ValueError:
            return None

    def _object_palette_selected(self, _event=None):
        selection = self.object_palette_tree.selection()
        type_id = self._object_type_from_palette_iid(selection[0] if selection else None)
        if type_id is None:
            return
        name = self.unit_names.get(type_id, f"Unknown type 0x{type_id:02X}")
        self.unit_vars["type"].set(f"0x{type_id:02X} — {name}")
        self.unit_vars["owner"].set(self.object_owner_var.get())
        is_resource = type_id in (0x56, 0x57, 0x5C, 0x5D)
        # Let the shared record editor perform its encoded-data/resource-amount
        # conversion first. Setting 50,000 before that conversion would be
        # mistaken for encoded UNIT data and multiplied by 2,500 again.
        self._unit_type_changed()
        if is_resource:
            try:
                current_amount = int(self.unit_vars["data"].get().replace(",", "") or "0", 0)
            except ValueError:
                current_amount = 0
            if current_amount <= 0:
                self.unit_vars["data"].set("50000")
        else:
            self.unit_vars["data"].set("0x0000")
        footprint = self._object_footprint(type_id)
        category = self._object_category(type_id, name)
        movement = "Placement is checked against land/water and object overlap."
        self.object_palette_info_var.set(
            f"{name}\nType 0x{type_id:02X} • {category}\nFootprint {footprint[0]}×{footprint[1]}\n{movement}"
        )
        preview = self.unit_asset_manager.image_for(type_id, 72, owner=self._combo_int(self.object_owner_var.get(), 0) if hasattr(self, "object_owner_var") else 0)
        if preview is None:
            self.object_palette_preview_photo = self._object_palette_icon(type_id, category)
        else:
            self.object_palette_preview_photo = ImageTk.PhotoImage(preview)
        self.object_palette_preview_label.configure(image=self.object_palette_preview_photo, text="")

    def _object_owner_changed(self, _event=None):
        self.unit_vars["owner"].set(self.object_owner_var.get())
        self._refresh_object_inspector()
        # Palette thumbnails use the same Remastered team-color masks as map
        # objects, so changing the owner should immediately recolor them too.
        self.refresh_object_palette()

    def _choose_object_for_placement(self):
        selection = self.object_palette_tree.selection() if hasattr(self, "object_palette_tree") else ()
        type_id = self._object_type_from_palette_iid(selection[0] if selection else None)
        if type_id is None:
            self.status_var.set("Choose a unit, building, resource, or start location first.")
            return
        self._object_palette_selected()
        self._set_object_tool("Place Object")
        name = self.unit_names.get(type_id, f"type 0x{type_id:02X}")
        self.status_var.set(f"Placing {name}. Click the map repeatedly; switch to Select / Move when finished.")
        self.canvas.focus_set()

    def _set_object_tool(self, tool: str):
        self.edit_mode_var.set("Objects")
        self.tool_var.set(tool if tool in OBJECT_TOOLS else "Select / Drag Objects")
        self._edit_mode_changed()
        if hasattr(self, "left_mode_notebook"):
            self.left_mode_notebook.select(1)

    def _toggle_object_favorite(self):
        selection = self.object_palette_tree.selection() if hasattr(self, "object_palette_tree") else ()
        type_id = self._object_type_from_palette_iid(selection[0] if selection else None)
        if type_id is None:
            return
        if type_id in self.object_favorites:
            self.object_favorites.remove(type_id)
        else:
            self.object_favorites.add(type_id)
        self.refresh_object_palette()
        iid = f"object:{type_id}"
        if self.object_palette_tree.exists(iid):
            self.object_palette_tree.selection_set(iid)
            self.object_palette_tree.see(iid)
            self._object_palette_selected()

    def _refresh_object_inspector(self):
        if not hasattr(self, "object_inspector_var"):
            return
        if not self.pud or not self.selected_unit_indices:
            self.object_inspector_var.set("Nothing selected\nChoose Select / Move, then click or drag around objects.")
            return
        indices = sorted(index for index in self.selected_unit_indices if 0 <= index < len(self.pud.units))
        if not indices:
            self.object_inspector_var.set("Nothing selected")
            return
        if len(indices) > 1:
            owners = sorted({self.pud.units[index].owner for index in indices})
            self.object_inspector_var.set(
                f"{len(indices)} objects selected\nOwners: {', '.join(str(owner + 1) for owner in owners)}\nDrag any selected object to move the group."
            )
            return
        unit = self.pud.units[indices[0]]
        name = self.unit_names.get(unit.type_id, f"Type 0x{unit.type_id:02X}")
        footprint = self._object_footprint(unit.type_id)
        data_text = f"Resource: {unit.resource_amount:,}" if unit.is_resource_node else f"Data: 0x{unit.data:04X}"
        try:
            udta = self.pud.udta
            attack_range = udta.get("attack_range", unit.type_id)
            sight_range = udta.get("sight_range", unit.type_id)
            player_ai = udta.get("player_ai_range", unit.type_id)
            computer_ai = udta.get("computer_ai_range", unit.type_id)
            can_attack = bool(udta.get("flags", unit.type_id) & (1 << 19))
            range_text = (
                f"\nSight {sight_range} • Attack {attack_range if can_attack else 0} • "
                f"AI human/computer {player_ai}/{computer_ai}"
            )
        except Exception:
            range_text = ""
        self.object_inspector_var.set(
            f"{name}\nPlayer {unit.owner + 1} • ({unit.x}, {unit.y})\n"
            f"Type 0x{unit.type_id:02X} • {footprint[0]}×{footprint[1]}\n{data_text}{range_text}"
        )

    def _build_units_tab(self):
        left = ttk.Frame(self.units_tab)
        left.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        right = ttk.LabelFrame(self.units_tab, text="Unit Record")
        right.pack(side="right", fill="y", padx=8, pady=8)

        filters = ttk.Frame(left)
        filters.pack(fill="x", pady=(0, 6))
        self.units_search_var = tk.StringVar()
        self.units_owner_filter_var = tk.StringVar(value="Any owner")
        self.units_match_count_var = tk.StringVar()
        ttk.Label(filters, text="Name or type ID").pack(side="left", padx=(0, 5))
        ttk.Entry(filters, textvariable=self.units_search_var, width=18).pack(side="left", fill="x", expand=True)
        owner_filter = ttk.Combobox(
            filters, state="readonly", textvariable=self.units_owner_filter_var,
            values=("Any owner", *PLAYER_LABELS), width=21,
        )
        owner_filter.pack(side="left", padx=6)
        ttk.Button(filters, text="Clear filters", width=0, command=self._clear_units_filters).pack(side="left")
        ttk.Label(filters, textvariable=self.units_match_count_var, style="Muted.TLabel").pack(side="right", padx=(6, 0))

        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        columns = ("index", "x", "y", "type", "name", "owner", "data")
        self.units_tree = ttk.Treeview(list_frame, columns=columns, show="headings", selectmode="extended")
        headings = {
            "index": "#", "x": "X", "y": "Y", "type": "Type", "name": "Name", "owner": "Owner", "data": "Amount / Data"
        }
        widths = {"index": 50, "x": 60, "y": 60, "type": 80, "name": 260, "owner": 80, "data": 100}
        for col in columns:
            self.units_tree.heading(col, text=headings[col])
            self.units_tree.column(col, width=widths[col], anchor="center" if col != "name" else "w")
        self.units_tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.units_tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.units_tree.configure(yscrollcommand=scrollbar.set)
        self.units_tree.bind("<<TreeviewSelect>>", self._unit_selected)
        self.units_tree.bind("<Double-1>", self._jump_to_clicked_unit)
        self.units_tree.bind("<Return>", lambda _event: self.jump_to_selected_unit())
        self.units_search_var.trace_add("write", lambda *_args: self._filter_units_list())
        owner_filter.bind("<<ComboboxSelected>>", lambda _event: self._filter_units_list())

        ttk.Label(right, text="X:").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(right, textvariable=self.unit_vars["x"], width=26).grid(row=0, column=1, padx=8, pady=6)
        ttk.Label(right, text="Y:").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(right, textvariable=self.unit_vars["y"], width=26).grid(row=1, column=1, padx=8, pady=6)

        ttk.Label(right, text="Unit type:").grid(row=2, column=0, sticky="w", padx=8, pady=6)
        unit_values = [f"0x{type_id:02X} — {self.unit_names.get(type_id, 'Unknown / reserved')}" for type_id in range(256)]
        self.unit_type_combo = ttk.Combobox(
            right,
            state="readonly",
            textvariable=self.unit_vars["type"],
            values=unit_values,
            width=38,
        )
        self.unit_type_combo.grid(row=2, column=1, padx=8, pady=6)
        self.unit_type_combo.bind("<<ComboboxSelected>>", lambda _e: self._unit_type_changed())

        ttk.Label(right, text="Owner:").grid(row=3, column=0, sticky="w", padx=8, pady=6)
        owner_values = PLAYER_LABELS
        self.unit_owner_combo = ttk.Combobox(
            right,
            state="readonly",
            textvariable=self.unit_vars["owner"],
            values=owner_values,
            width=26,
        )
        self.unit_owner_combo.grid(row=3, column=1, padx=8, pady=6)

        self.unit_data_label = ttk.Label(right, text="Extra data:")
        self.unit_data_label.grid(row=4, column=0, sticky="w", padx=8, pady=6)
        self.unit_data_entry = ttk.Entry(right, textvariable=self.unit_vars["data"], width=26)
        self.unit_data_entry.grid(row=4, column=1, padx=8, pady=6)

        self.unit_name_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.unit_name_var, wraplength=340).grid(row=5, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 2))
        self.unit_preview_label = ttk.Label(right, text="Real image preview")
        self.unit_preview_label.grid(row=6, column=0, columnspan=2, pady=5)

        ttk.Checkbutton(right, text="Prevent object overlap", variable=self.prevent_overlap_var).grid(row=7, column=0, columnspan=2, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(right, text="Check land / water placement", variable=self.check_terrain_var).grid(row=8, column=0, columnspan=2, sticky="w", padx=8, pady=2)

        ttk.Button(right, text="Add Unit / Building", command=self.add_unit).grid(row=9, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(right, text="Update Selected", command=self.update_unit).grid(row=10, column=0, columnspan=2, sticky="ew", padx=8, pady=5)

        object_buttons = ttk.Frame(right)
        object_buttons.grid(row=11, column=0, columnspan=2, sticky="ew", padx=8, pady=3)
        ttk.Button(object_buttons, text="Copy", command=self.copy_selected_objects).grid(row=0, column=0, sticky="ew", padx=2)
        ttk.Button(object_buttons, text="Paste", command=self.paste_objects).grid(row=0, column=1, sticky="ew", padx=2)
        ttk.Button(object_buttons, text="Duplicate", command=self.duplicate_selected_objects).grid(row=0, column=2, sticky="ew", padx=2)
        for column in range(3):
            object_buttons.columnconfigure(column, weight=1)

        ttk.Button(right, text="Delete Selected", command=self.delete_unit).grid(row=12, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(right, text="Edit Objects on Map", command=self.jump_to_selected_unit).grid(row=13, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(right, text="Use Map Cursor Tile", command=self.use_cursor_for_unit).grid(row=14, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(right, text="Configure Real Unit Images", command=self.configure_unit_images).grid(row=15, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(right, text="Bulk Object Tools", command=self.bulk_object_tools_dialog).grid(row=16, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Label(
            right,
            text="Object mode locks terrain. Drag objects to move; drag empty space to marquee-select.",
            wraplength=330,
            justify="left",
        ).grid(row=17, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 4))

    def _build_udta_tab(self):
        shell = ttk.Frame(self.udta_tab)
        shell.pack(fill="both", expand=True)

        self.udta_canvas = tk.Canvas(shell, highlightthickness=0, borderwidth=0)
        self.udta_scrollbar = ttk.Scrollbar(shell, orient="vertical", command=self.udta_canvas.yview)
        self.udta_canvas.configure(yscrollcommand=self.udta_scrollbar.set)
        self.udta_scrollbar.pack(side="right", fill="y")
        self.udta_canvas.pack(side="left", fill="both", expand=True)

        outer = ttk.Frame(self.udta_canvas)
        window_id = self.udta_canvas.create_window((0, 0), window=outer, anchor="nw")
        outer.bind(
            "<Configure>",
            lambda _e: self.udta_canvas.configure(scrollregion=self.udta_canvas.bbox("all")),
        )
        self.udta_canvas.bind(
            "<Configure>",
            lambda event: self.udta_canvas.itemconfigure(window_id, width=event.width),
        )

        def on_mousewheel(event):
            delta = -1 if event.delta > 0 else 1
            self.udta_canvas.yview_scroll(delta * 3, "units")

        self.udta_canvas.bind("<Enter>", lambda _e: self.udta_canvas.bind_all("<MouseWheel>", on_mousewheel))
        self.udta_canvas.bind("<Leave>", lambda _e: self.udta_canvas.unbind_all("<MouseWheel>"))

        content = ttk.Frame(outer)
        content.pack(fill="both", expand=True, padx=10, pady=10)

        top = ttk.Frame(content)
        top.pack(fill="x")
        self.udta_type_var = tk.StringVar()
        ttk.Label(top, text="Unit / building type:").pack(side="left")
        values = [
            f"0x{type_id:02X} — {self.unit_names.get(type_id, 'Unknown / reserved')} [{UNITDATA_INTERNAL_NAMES[type_id]}]"
            for type_id in range(110)
        ]
        combo = ttk.Combobox(top, state="readonly", textvariable=self.udta_type_var, values=values, width=46)
        combo.pack(side="left", padx=8)
        combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_udta_editor())
        self.udta_default_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Use Blizzard default unit data", variable=self.udta_default_var).pack(side="left", padx=12)

        body = ttk.Frame(content)
        body.pack(fill="both", expand=True, pady=10)
        stats = ttk.LabelFrame(body, text="Editable UDTA values")
        flags = ttk.LabelFrame(body, text="Behavior flags")
        stats.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        flags.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        body.columnconfigure(0, weight=2)
        body.columnconfigure(1, weight=1)

        self.udta_vars: dict[str, tk.StringVar] = {}
        field_rows = (
            ("build_group", "Build group (gwBuildGroup)"),
            ("unmask_range", "Sight / unmask range"),
            ("hit_points", "Hit points"),
            ("magic_points", "Magic points"),
            ("steps_cost", "Build steps (6 = 1 sec)"),
            ("stone_cost", "Gold / stone cost (actual)"),
            ("lumber_cost", "Lumber cost (actual)"),
            ("oil_cost", "Oil cost (actual)"),
            ("matrix_range", "Map / action range"),
            ("computer_ai_range", "Computer AI range"),
            ("player_ai_range", "Player AI range"),
            ("armor", "Armor"),
            ("multi_select", "Can be multi-selected"),
            ("kill_priority", "Kill priority"),
            ("strength", "Basic damage / strength"),
            ("pierce", "Piercing damage"),
            ("has_attack_upgrade", "Uses attack upgrades"),
            ("has_armor_upgrade", "Uses armor upgrades"),
            ("score", "Score for killing unit"),
            ("bullet", "Projectile / bullet type"),
            ("decay", "Decay rate"),
            ("repair_priority", "Repair priority"),
            ("right_click_action", "Right-click action (mobile types 0x00-0x39)"),
            ("allowed_targets", "Allowed targets (land=1 sea=2 air=4)"),
        )
        self.udta_choice_widgets: dict[str, ttk.Combobox] = {}
        for row, (key, label) in enumerate(field_rows):
            self.udta_vars[key] = tk.StringVar()
            ttk.Label(stats, text=label + ":").grid(row=row, column=0, sticky="w", padx=8, pady=3)
            if key == "bullet":
                widget = ttk.Combobox(
                    stats, state="normal", textvariable=self.udta_vars[key],
                    values=choice_values(PROJECTILE_NAMES), width=30,
                )
                self.udta_choice_widgets[key] = widget
            elif key == "right_click_action":
                widget = ttk.Combobox(
                    stats, state="normal", textvariable=self.udta_vars[key],
                    values=choice_values(RIGHT_CLICK_ACTIONS), width=30,
                )
                self.udta_choice_widgets[key] = widget
            else:
                widget = ttk.Entry(stats, textvariable=self.udta_vars[key], width=18)
            widget.grid(row=row, column=1, sticky="ew", padx=8, pady=3)

        pair_start = len(field_rows)
        for offset, (key, label) in enumerate((("matrix_size", "Map-tile footprint"), ("selection_size", "Selection box (pixels)"))):
            self.udta_vars[key + "_x"] = tk.StringVar()
            self.udta_vars[key + "_y"] = tk.StringVar()
            row = pair_start + offset
            ttk.Label(stats, text=label + ":").grid(row=row, column=0, sticky="w", padx=8, pady=3)
            pair = ttk.Frame(stats)
            pair.grid(row=row, column=1, sticky="ew", padx=8, pady=3)
            ttk.Entry(pair, textvariable=self.udta_vars[key + "_x"], width=7).pack(side="left")
            ttk.Label(pair, text=" × ").pack(side="left")
            ttk.Entry(pair, textvariable=self.udta_vars[key + "_y"], width=7).pack(side="left")

        move_row = pair_start + 2
        self.udta_vars["unit_class"] = tk.StringVar()
        ttk.Label(stats, text="Movement type:").grid(row=move_row, column=0, sticky="w", padx=8, pady=3)
        ttk.Combobox(
            stats, state="readonly", textvariable=self.udta_vars["unit_class"],
            values=("0 — Land", "1 — Air", "2 — Naval"), width=18,
        ).grid(row=move_row, column=1, sticky="ew", padx=8, pady=3)
        stats.columnconfigure(1, weight=1)

        self.udta_flag_vars: dict[int, tk.BooleanVar] = {}
        shown_bits = tuple(sorted(UDTAData.FLAG_NAMES))
        for position, bit in enumerate(shown_bits):
            var = tk.BooleanVar()
            self.udta_flag_vars[bit] = var
            label = UDTAData.FLAG_NAMES.get(bit, f"flag_{bit}").replace("_", " ").title()
            row, column = position % 14, position // 14
            ttk.Checkbutton(flags, text=f"Bit {bit}: {label}", variable=var).grid(row=row, column=column, sticky="w", padx=8, pady=2)

        group_tables = ttk.LabelFrame(content, text="Graphics group-file tables from UNITDATA.ARR")
        group_tables.pack(fill="x", pady=(0, 10))
        self.udta_group_index_var = tk.StringVar(value="0")
        ttk.Label(group_tables, text="Group index (0-126):").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        group_combo = ttk.Combobox(
            group_tables, state="readonly", textvariable=self.udta_group_index_var,
            values=tuple(str(index) for index in range(UDTAData.GROUP_COUNT)), width=10,
        )
        group_combo.grid(row=0, column=1, sticky="w", padx=8, pady=5)
        group_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_udta_group_editor())
        self.udta_group_vars = {
            key: tk.StringVar() for key in (
                "load_always_group_file", "summer_group_file", "snow_group_file", "swamp_group_file"
            )
        }
        for row, (key, label) in enumerate((
            ("load_always_group_file", "Always-loaded file ID"),
            ("summer_group_file", "Summer file ID"),
            ("snow_group_file", "Snow file ID"),
            ("swamp_group_file", "Swamp file ID"),
        ), start=1):
            ttk.Label(group_tables, text=label + ":").grid(row=row, column=0, sticky="w", padx=8, pady=4)
            ttk.Entry(group_tables, textvariable=self.udta_group_vars[key], width=18).grid(row=row, column=1, sticky="w", padx=8, pady=4)
        ttk.Label(
            group_tables,
            text="These four 127-entry tables were previously mislabeled as one obsolete array. 0xFFFF means no file.",
            wraplength=720, justify="left",
        ).grid(row=1, column=2, rowspan=3, sticky="w", padx=12, pady=4)
        ttk.Button(group_tables, text="Apply Group Table Entry", command=self.apply_udta_group_changes).grid(
            row=4, column=2, sticky="e", padx=8, pady=6
        )
        group_tables.columnconfigure(2, weight=1)

        buttons = ttk.Frame(content)
        buttons.pack(fill="x", pady=(0, 8))
        ttk.Button(buttons, text="Apply UDTA Changes", command=self.apply_udta_changes).pack(side="left", padx=4)
        ttk.Button(buttons, text="Restore Template UDTA", command=self.restore_template_udta).pack(side="left", padx=4)
        self.udta_status_var = tk.StringVar(value="UDTA names and layout are aligned to UNITDATA.ARR and preserved byte-for-byte.")
        ttk.Label(buttons, textvariable=self.udta_status_var, wraplength=700).pack(side="left", padx=12)

    def _build_ugrd_tab(self):
        outer = ttk.Frame(self.ugrd_tab)
        outer.pack(fill="both", expand=True, padx=12, pady=12)

        top = ttk.Frame(outer)
        top.pack(fill="x")
        self.ugrd_type_var = tk.StringVar()
        ttk.Label(top, text="Upgrade / spell:").pack(side="left")
        values = [f"0x{index:02X} — {name} [{UPGRADE_INTERNAL_NAMES[index]}]" for index, name in enumerate(UPGRADE_NAMES)]
        combo = ttk.Combobox(top, state="readonly", textvariable=self.ugrd_type_var, values=values, width=46)
        combo.pack(side="left", padx=8)
        combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_ugrd_editor())
        self.ugrd_default_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Use Blizzard default upgrade data", variable=self.ugrd_default_var).pack(side="left", padx=12)

        fields = ttk.LabelFrame(outer, text="Editable UGRD values")
        fields.pack(fill="x", pady=12)
        self.ugrd_vars: dict[str, tk.StringVar] = {}
        rows = (
            ("steps_cost", "Build / research steps cost"),
            ("gold_cost", "Gold cost"),
            ("lumber_cost", "Lumber cost"),
            ("oil_cost", "Oil cost"),
            ("button_frame", "Button image frame (gwUpgradeFrameTbl)"),
            ("technology_index", "Technology / spell index (gwUpgradeIndex)"),
            ("technology_bit", "Technology / spell bit mask (glUpgradeBit)"),
        )
        for row, (key, label) in enumerate(rows):
            self.ugrd_vars[key] = tk.StringVar()
            ttk.Label(fields, text=label + ":").grid(row=row, column=0, sticky="w", padx=10, pady=7)
            ttk.Entry(fields, textvariable=self.ugrd_vars[key], width=28).grid(row=row, column=1, sticky="ew", padx=10, pady=7)
        fields.columnconfigure(1, weight=1)

        ttk.Label(
            outer,
            text=(
                "UGRD contains the 52 records from UPGRADES.ARR. Steps cost is one byte; costs, button frame, and "
                "technology/spell index are 16-bit values; the final 32-bit value is the technology/spell bit mask. "
                "Decimal and 0x-prefixed values are accepted."
            ),
            wraplength=880,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        buttons = ttk.Frame(outer)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Apply UGRD Changes", command=self.apply_ugrd_changes).pack(side="left", padx=4)
        ttk.Button(buttons, text="Restore Template UGRD", command=self.restore_template_ugrd).pack(side="left", padx=4)
        self.ugrd_status_var = tk.StringVar(value="UGRD names and layout are aligned to UPGRADES.ARR and preserved byte-for-byte.")
        ttk.Label(buttons, textvariable=self.ugrd_status_var).pack(side="left", padx=12)

    def _build_players_tab(self):
        left = ttk.Frame(self.players_tab)
        left.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        right = ttk.LabelFrame(self.players_tab, text="Player Slot")
        right.pack(side="right", fill="y", padx=8, pady=8)

        columns = ("player", "controller", "side", "gold", "lumber", "oil", "ai")
        self.players_tree = ttk.Treeview(left, columns=columns, show="headings")
        for col, text, width in (
            ("player", "Player", 70),
            ("controller", "Controller", 190),
            ("side", "Race", 120),
            ("gold", "Gold", 100),
            ("lumber", "Lumber", 100),
            ("oil", "Oil", 100),
            ("ai", "AI", 150),
        ):
            self.players_tree.heading(col, text=text)
            self.players_tree.column(col, width=width, anchor="center")
        self.players_tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=self.players_tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.players_tree.configure(yscrollcommand=scrollbar.set)
        self.players_tree.bind("<<TreeviewSelect>>", self._player_selected)

        self.player_vars = {name: tk.StringVar() for name in ("controller", "side", "gold", "lumber", "oil", "ai")}

        controller_values = tuple(f"{value} — {name}" for value, name in sorted(CONTROLLER_NAMES.items()))
        side_values = tuple(f"{value} — {name}" for value, name in sorted(SIDE_NAMES.items()))
        ai_values = tuple(
            f"0x{value:02X} — " + ({0: "Land attack", 1: "Passive"}.get(value, f"AI profile {value:02X}"))
            for value in range(0x53)
        )

        ttk.Label(right, text="Controller:").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        ttk.Combobox(right, state="readonly", textvariable=self.player_vars["controller"], values=controller_values, width=34).grid(
            row=0, column=1, padx=8, pady=6
        )
        ttk.Label(right, text="Race / side:").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        ttk.Combobox(right, state="readonly", textvariable=self.player_vars["side"], values=side_values, width=34).grid(
            row=1, column=1, padx=8, pady=6
        )

        for row, key in enumerate(("gold", "lumber", "oil"), start=2):
            ttk.Label(right, text=key.title() + ":").grid(row=row, column=0, sticky="w", padx=8, pady=6)
            ttk.Entry(right, textvariable=self.player_vars[key], width=36).grid(row=row, column=1, padx=8, pady=6)

        ttk.Label(right, text="AI profile:").grid(row=5, column=0, sticky="w", padx=8, pady=6)
        ttk.Combobox(right, state="readonly", textvariable=self.player_vars["ai"], values=ai_values, width=34).grid(
            row=5, column=1, padx=8, pady=6
        )

        ttk.Label(
            right,
            text="Controller, race, owner, unit type, AI profile, map era, and placement material use dropdowns. Raw data remains editable where the format allows it.",
            justify="left",
            wraplength=360,
        ).grid(row=6, column=0, columnspan=2, sticky="w", padx=8, pady=12)
        ttk.Button(right, text="Apply Player", command=self.apply_player).grid(row=7, column=0, columnspan=2, sticky="ew", padx=8, pady=6)

    def _build_chunks_tab(self):
        top = ttk.Frame(self.chunks_tab)
        top.pack(fill="both", expand=True, padx=8, pady=8)
        bottom = ttk.Frame(self.chunks_tab)
        bottom.pack(fill="x", padx=8, pady=(0, 8))

        columns = ("index", "tag", "offset", "size", "sha1")
        self.chunks_tree = ttk.Treeview(top, columns=columns, show="headings", height=14)
        for col, text, width in (
            ("index", "#", 50), ("tag", "Tag", 90), ("offset", "Offset", 110),
            ("size", "Size", 100), ("sha1", "SHA-1", 340),
        ):
            self.chunks_tree.heading(col, text=text)
            self.chunks_tree.column(col, width=width, anchor="center" if col != "sha1" else "w")
        self.chunks_tree.pack(fill="x")
        self.chunks_tree.bind("<<TreeviewSelect>>", self._chunk_selected)

        self.chunk_hex = tk.Text(top, wrap="none", font=("Consolas", 10), height=26)
        self.chunk_hex.pack(fill="both", expand=True, pady=(8, 0))
        xbar = ttk.Scrollbar(top, orient="horizontal", command=self.chunk_hex.xview)
        xbar.pack(fill="x")
        self.chunk_hex.configure(xscrollcommand=xbar.set)

        for text, command in (
            ("Apply Hex", self.apply_chunk_hex),
            ("Export Chunk", self.export_chunk),
            ("Import Chunk", self.import_chunk),
            ("Move Up", lambda: self.move_chunk(-1)),
            ("Move Down", lambda: self.move_chunk(1)),
            ("Add Chunk", self.add_chunk),
            ("Delete Chunk", self.delete_chunk),
        ):
            ttk.Button(bottom, text=text, command=command).pack(side="left", padx=4)

    # ------------------------------------------------------------------
    # Validation tab
    # ------------------------------------------------------------------

    def _build_validation_tab(self):
        buttons = ttk.Frame(self.validation_tab)
        buttons.pack(fill="x", padx=8, pady=8)
        ttk.Button(buttons, text="Run Validation", command=self.run_validation).pack(side="left", padx=4)
        ttk.Button(buttons, text="Copy Report", command=self.copy_validation).pack(side="left", padx=4)
        ttk.Button(buttons, text="Export JSON…", command=self.export_analysis_json).pack(side="left", padx=4)
        ttk.Button(buttons, text="Map Audit…", command=self.map_audit_dialog).pack(side="left", padx=4)
        self.validation_summary_var = tk.StringVar()
        ttk.Label(buttons, textvariable=self.validation_summary_var).pack(side="right", padx=4)

        report = ttk.Frame(self.validation_tab)
        report.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.validation_text = tk.Text(report, wrap="word", font=("Consolas", 10), state="disabled")
        scrollbar = ttk.Scrollbar(report, orient="vertical", command=self.validation_text.yview)
        scrollbar.pack(side="right", fill="y")
        self.validation_text.pack(side="left", fill="both", expand=True)
        self.validation_text.configure(yscrollcommand=scrollbar.set)
        self.validation_text.tag_configure("error", foreground="#ffa5aa")
        self.validation_text.tag_configure("warning", foreground="#ffcf83")
        self.validation_text.tag_configure("info", foreground=UI_MUTED)

    # ------------------------------------------------------------------
    # File actions and undo
    # ------------------------------------------------------------------

    def confirm_discard(self) -> bool:
        if not self.dirty and self._metadata_form_values() == self._metadata_form_baseline:
            return True
        answer = messagebox.askyesnocancel("Unsaved changes", "Save changes before continuing?")
        if answer is None:
            return False
        if answer:
            return self.save()
        return True

    def new_map_dialog(self):
        if not self.confirm_discard():
            return

        dialog = self._create_dialog(self)
        dialog.title("New Warcraft II Map")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        width_var = tk.StringVar(value="128")
        height_var = tk.StringVar(value="128")
        era_var = tk.StringVar(value="0 — Forest")
        material_var = tk.StringVar(value=MATERIAL_LABELS["light_ground"])
        description_var = tk.StringVar(value="New PUD Studio map")

        ttk.Label(dialog, text="Width:").grid(row=0, column=0, sticky="w", padx=12, pady=8)
        ttk.Combobox(dialog, state="readonly", textvariable=width_var, values=MAP_SIZE_VALUES, width=18).grid(row=0, column=1, padx=12, pady=8)
        ttk.Label(dialog, text="Height:").grid(row=1, column=0, sticky="w", padx=12, pady=8)
        ttk.Combobox(dialog, state="readonly", textvariable=height_var, values=MAP_SIZE_VALUES, width=18).grid(row=1, column=1, padx=12, pady=8)
        ttk.Label(dialog, text="Tileset:").grid(row=2, column=0, sticky="w", padx=12, pady=8)
        ttk.Combobox(dialog, state="readonly", textvariable=era_var, values=tuple(f"{k} — {v}" for k, v in ERA_NAMES.items()), width=24).grid(row=2, column=1, padx=12, pady=8)
        ttk.Label(dialog, text="Fill material:").grid(row=3, column=0, sticky="w", padx=12, pady=8)
        ttk.Combobox(dialog, state="readonly", textvariable=material_var, values=list(MATERIAL_LABELS.values()), width=24).grid(row=3, column=1, padx=12, pady=8)
        ttk.Label(dialog, text="Description:").grid(row=4, column=0, sticky="w", padx=12, pady=8)
        ttk.Entry(dialog, textvariable=description_var, width=38).grid(row=4, column=1, padx=12, pady=8)
        ttk.Label(
            dialog,
            text=(
                f"Sizes above {CLASSIC_MAP_DIMENSION}×{CLASSIC_MAP_DIMENSION} are extended maps. "
                "PUD Studio can edit and save them; the game/runtime must also support them."
            ),
            wraplength=390,
            justify="left",
        ).grid(row=5, column=0, columnspan=2, sticky="w", padx=12, pady=(2, 8))

        def create():
            width = int(width_var.get())
            height = int(height_var.get())
            era = self._combo_int(era_var.get(), 0)
            material_key = self.material_key_by_label.get(material_var.get(), "light_ground")
            fill_tile = self._default_solid_tile(material_key, era)
            self.new_map(width, height, fill_tile, prompt=False, era=era, description=description_var.get())
            dialog.destroy()

        buttons = ttk.Frame(dialog)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e", padx=12, pady=12)
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Create", command=create).pack(side="right", padx=4)
        dialog.wait_window()

    def new_map(
        self,
        width: int,
        height: int,
        fill_tile: int,
        prompt: bool = True,
        era: int = 0,
        description: str = "New PUD Studio map",
        *,
        pristine: bool = False,
    ):
        if prompt and not self.confirm_discard():
            return
        self.pud = PUDFile.blank_from_template(self.template, width, height, fill_tile, description=description)
        self.pud.era = era
        self.pud.erax = None
        self._document = _MapDocument(clean_bytes=self.pud.to_bytes() if pristine else None)
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.dirty = not pristine
        self._invalidate_smart_cache()
        self.load_assets_for_current_map(show_errors=False)
        self.refresh_all()
        self.status_var.set(f"Created new {width}x{height} {ERA_NAMES.get(era, era)} map.")

    def open_dialog(self):
        if not self.confirm_discard():
            return
        path = filedialog.askopenfilename(title="Open PUD map", filetypes=(("Warcraft II PUD", "*.pud"), ("All files", "*.*")))
        if path:
            self.open_path(Path(path))

    def open_path(self, path: Path):
        try:
            pud = PUDFile.load(path)
            width, height = pud.dimensions
            if not all(MIN_MAP_DIMENSION <= size <= MAX_MAP_DIMENSION for size in (width, height)):
                raise PUDFormatError(f"Cannot open {width}×{height} maps. Each dimension must be {MIN_MAP_DIMENSION}–{MAX_MAP_DIMENSION}.")
            pud.require_chunk("ERA ")
            pud.require_chunk("MTXM")
        except Exception as exc:
            messagebox.showerror("Open failed", str(exc))
            return
        self.pud = pud
        self._document = _MapDocument(path, pud.to_bytes())
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.dirty = False
        self._invalidate_smart_cache()
        self.load_assets_for_current_map(show_errors=False)
        self.refresh_all()
        self.status_var.set(f"Opened {path.name}. SHA-256 {pud.sha256()[:16]}…")

    def save(self) -> bool:
        path = self._document.path
        return self._save_to_path(path) if path is not None else self.save_as()

    def save_as(self) -> bool:
        if not self.pud:
            return False
        path = filedialog.asksaveasfilename(
            title="Save PUD map",
            defaultextension=".pud",
            filetypes=(("Warcraft II PUD", "*.pud"), ("All files", "*.*")),
        )
        if not path:
            return False
        return self._save_to_path(Path(path))

    def _save_to_path(self, path: Path) -> bool:
        if not self.pud:
            return False
        try:
            candidate = self._map_with_metadata_edits()
            candidate.save(path)
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))
            return False
        clean_bytes = candidate.to_bytes()
        saved_target = os.path.realpath(path)
        # A replacement map can be saved over a file still present in history.
        for document, _ in self.undo_stack + self.redo_stack:
            if document.path is not None and os.path.realpath(document.path) == saved_target:
                document.clean_bytes = clean_bytes
        self._document.path = path
        self._document.clean_bytes = clean_bytes
        self.pud.source_path = path
        self._accept_metadata_edits(candidate)
        self.dirty = False
        self._update_title()
        self.status_var.set(f"Saved {path.name}.")
        return True

    def _choose_graphic_tiles(self, parent, initial_ids: list[int]) -> list[int] | None:
        if not self.atlas or not self.pud:
            return None
        dialog = self._create_dialog(parent)
        dialog.title("Choose Exact Game Tiles")
        dialog.transient(parent)
        dialog.grab_set()
        dialog.geometry("930x650")
        dialog.minsize(760, 520)

        selected_ids = list(dict.fromkeys(int(value) for value in initial_ids if self.atlas.can_decode(int(value))))
        selected_set = set(selected_ids)
        available_ids: list[int] = []
        result: list[int] | None = None
        preview_photo = None

        top = ttk.Frame(dialog)
        top.pack(fill="x", padx=10, pady=10)
        ttk.Label(top, text="Filter:").pack(side="left")
        category_var = tk.StringVar(value=CATEGORY_LABELS["all"])
        category_by_label = {label: key for key, label in CATEGORY_LABELS.items()}
        category_combo = ttk.Combobox(
            top, state="readonly", textvariable=category_var,
            values=list(CATEGORY_LABELS.values()), width=36,
        )
        category_combo.pack(side="left", padx=(6, 14))
        ttk.Label(top, text="Search tile ID/category:").pack(side="left")
        search_var = tk.StringVar()
        ttk.Entry(top, textvariable=search_var, width=24).pack(side="left", padx=6, fill="x", expand=True)

        body = ttk.Frame(dialog)
        body.pack(fill="both", expand=True, padx=10)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(2, weight=1)
        body.rowconfigure(1, weight=1)

        ttk.Label(body, text="Available game tiles").grid(row=0, column=0, sticky="w")
        ttk.Label(body, text="Tiles allowed for image matching").grid(row=0, column=2, sticky="w")

        available_frame = ttk.Frame(body)
        available_frame.grid(row=1, column=0, sticky="nsew", pady=5)
        available_list = tk.Listbox(available_frame, selectmode="extended", exportselection=False)
        available_scroll = ttk.Scrollbar(available_frame, orient="vertical", command=available_list.yview)
        available_list.configure(yscrollcommand=available_scroll.set)
        available_list.pack(side="left", fill="both", expand=True)
        available_scroll.pack(side="right", fill="y")

        middle = ttk.Frame(body)
        middle.grid(row=1, column=1, sticky="ns", padx=10, pady=5)

        selected_frame = ttk.Frame(body)
        selected_frame.grid(row=1, column=2, sticky="nsew", pady=5)
        selected_list = tk.Listbox(selected_frame, selectmode="extended", exportselection=False)
        selected_scroll = ttk.Scrollbar(selected_frame, orient="vertical", command=selected_list.yview)
        selected_list.configure(yscrollcommand=selected_scroll.set)
        selected_list.pack(side="left", fill="both", expand=True)
        selected_scroll.pack(side="right", fill="y")

        preview = ttk.LabelFrame(dialog, text="Highlighted tile preview")
        preview.pack(fill="x", padx=10, pady=(6, 4))
        preview_label = ttk.Label(preview, text="Select a tile to preview it")
        preview_label.pack(side="left", padx=10, pady=8)
        selected_count_var = tk.StringVar()
        ttk.Label(preview, textvariable=selected_count_var).pack(side="right", padx=10)

        def tile_text(tile_id: int) -> str:
            return f"0x{tile_id:04X}   {self.atlas.tile_category(tile_id)}"

        def refresh_selected():
            selected_list.delete(0, "end")
            for tile_id in selected_ids:
                selected_list.insert("end", tile_text(tile_id))
            selected_count_var.set(f"{len(selected_ids):,} exact tile(s) selected")

        def refresh_available(*_args):
            nonlocal available_ids
            key = category_by_label.get(category_var.get(), "all")
            candidates = self.atlas.tiles_for_category(key, used=self.pud.terrain)
            term = search_var.get().strip().casefold()
            if term:
                filtered = []
                for tile_id in candidates:
                    label = tile_text(tile_id).casefold()
                    if term in label or term.lstrip("0x") in f"{tile_id:04x}":
                        filtered.append(tile_id)
                candidates = filtered
            available_ids = candidates
            available_list.delete(0, "end")
            for tile_id in available_ids:
                prefix = "✓ " if tile_id in selected_set else "  "
                available_list.insert("end", prefix + tile_text(tile_id))

        def show_preview(listbox, ids):
            nonlocal preview_photo
            selection = listbox.curselection()
            if not selection:
                return
            index = int(selection[0])
            if not 0 <= index < len(ids):
                return
            tile_id = ids[index]
            preview_photo = ImageTk.PhotoImage(self.atlas.tile(tile_id, 96))
            preview_label.configure(image=preview_photo, text=f"0x{tile_id:04X}   {self.atlas.tile_category(tile_id)}", compound="left")

        def add_selected():
            for index in available_list.curselection():
                tile_id = available_ids[int(index)]
                if tile_id not in selected_set:
                    selected_set.add(tile_id)
                    selected_ids.append(tile_id)
            selected_ids.sort()
            refresh_selected()
            refresh_available()

        def remove_selected():
            for index in reversed(selected_list.curselection()):
                tile_id = selected_ids.pop(int(index))
                selected_set.discard(tile_id)
            refresh_selected()
            refresh_available()

        def add_all_filtered():
            for tile_id in available_ids:
                if tile_id not in selected_set:
                    selected_set.add(tile_id)
                    selected_ids.append(tile_id)
            selected_ids.sort()
            refresh_selected()
            refresh_available()

        def use_map_tiles():
            selected_ids.clear()
            selected_set.clear()
            for tile_id in sorted(set(self.pud.terrain)):
                if self.atlas.can_decode(tile_id):
                    selected_ids.append(tile_id)
                    selected_set.add(tile_id)
            refresh_selected()
            refresh_available()

        ttk.Button(middle, text="Add →", command=add_selected).pack(fill="x", pady=(70, 5))
        ttk.Button(middle, text="← Remove", command=remove_selected).pack(fill="x", pady=5)
        ttk.Button(middle, text="Add All Filtered", command=add_all_filtered).pack(fill="x", pady=(25, 5))
        ttk.Button(middle, text="Use Map Tiles", command=use_map_tiles).pack(fill="x", pady=5)
        ttk.Button(middle, text="Clear", command=lambda: (selected_ids.clear(), selected_set.clear(), refresh_selected(), refresh_available())).pack(fill="x", pady=5)

        available_list.bind("<<ListboxSelect>>", lambda _e: show_preview(available_list, available_ids))
        available_list.bind("<Double-1>", lambda _e: add_selected())
        selected_list.bind("<<ListboxSelect>>", lambda _e: show_preview(selected_list, selected_ids))
        selected_list.bind("<Double-1>", lambda _e: remove_selected())
        category_combo.bind("<<ComboboxSelected>>", refresh_available)
        search_var.trace_add("write", refresh_available)

        buttons = ttk.Frame(dialog)
        buttons.pack(fill="x", padx=10, pady=(4, 10))

        def accept():
            nonlocal result
            if not selected_ids:
                messagebox.showerror("No tiles selected", "Select at least one game tile.", parent=dialog)
                return
            result = list(selected_ids)
            dialog.destroy()

        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Use Selected Tiles", command=accept).pack(side="right", padx=4)
        refresh_selected()
        refresh_available()
        dialog.wait_window()
        try:
            parent.grab_set()
        except tk.TclError:
            pass
        return result

    def import_graphic_as_tiles(self):
        if not self.pud:
            return
        if not self.atlas and not self.load_assets_for_current_map(show_errors=True):
            return
        path = filedialog.askopenfilename(
            title="Choose a graphic to reproduce with Warcraft II tiles",
            filetypes=(
                ("Image files", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"),
                ("All files", "*.*"),
            ),
        )
        if not path:
            return
        try:
            with Image.open(path) as opened:
                source_image = opened.convert("RGBA")
        except Exception as exc:
            messagebox.showerror("Graphic open failed", str(exc))
            return

        map_w, map_h = self.pud.dimensions
        dialog = self._create_dialog(self)
        dialog.title("Import Graphic as Warcraft II Tiles")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        fit_var = tk.StringVar(value="Fit inside map")
        pool_var = tk.StringVar(value="Playable color map (recommended)")
        safety_var = tk.StringVar(value="Balanced playable")
        custom_tile_ids: list[int] = []
        custom_tile_count_var = tk.StringVar(value="No exact tile list selected")
        preserve_alpha_var = tk.BooleanVar(value=True)
        natural_var = tk.BooleanVar(value=True)
        sync_var = tk.BooleanVar(value=True)

        ttk.Label(
            dialog,
            text=f"{Path(path).name} — {source_image.width}×{source_image.height} pixels\nTarget map — {map_w}×{map_h} game tiles",
            justify="left",
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=(14, 10))

        ttk.Label(dialog, text="Fit graphic:").grid(row=1, column=0, sticky="w", padx=14, pady=7)
        ttk.Combobox(
            dialog,
            state="readonly",
            textvariable=fit_var,
            values=("Fit inside map", "Fill and crop", "Stretch to map"),
            width=34,
        ).grid(row=1, column=1, sticky="ew", padx=14, pady=7)

        ttk.Label(dialog, text="Tiles to use:").grid(row=2, column=0, sticky="w", padx=14, pady=7)
        ttk.Combobox(
            dialog,
            state="readonly",
            textvariable=pool_var,
            values=(
                "Playable color map (recommended)",
                "Buildable grass only (recommended)",
                "Walkable ground (grass + mud)",
                "Color terrain (raw picture match)",
                "Land terrain only",
                "All game tiles (best picture)",
                "Solid terrain only",
                "Custom selected tiles",
            ),
            width=34,
        ).grid(row=2, column=1, sticky="ew", padx=14, pady=7)

        custom_row = ttk.Frame(dialog)
        custom_row.grid(row=3, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 7))

        def choose_exact_tiles():
            nonlocal custom_tile_ids
            chosen = self._choose_graphic_tiles(dialog, custom_tile_ids)
            if chosen is not None:
                custom_tile_ids = chosen
                custom_tile_count_var.set(f"{len(custom_tile_ids):,} exact game tile(s) selected")
                pool_var.set("Custom selected tiles")

        ttk.Button(custom_row, text="Choose Exact Tiles…", command=choose_exact_tiles).pack(side="left")
        ttk.Label(custom_row, textvariable=custom_tile_count_var).pack(side="left", padx=10)

        gameplay_note_var = tk.StringVar(
            value="The converter learns the tileset colors, keeps dark mud transition-only at water, creates a visible light-mud coast, and repairs gameplay."
        )
        ttk.Label(
            dialog, textvariable=gameplay_note_var, wraplength=560, justify="left",
            style="Muted.TLabel",
        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=14, pady=(2, 7))

        def update_gameplay_note(*_args):
            mode = pool_var.get()
            notes = {
                "Playable color map (recommended)":
                    "Learns the current tileset colors first, maps the picture to ground/mud/forest/rock/water, removes noisy blocked specks, connects walking areas, protects existing objects, and emits a light-mud coast with dark mud used only inside transition artwork.",
                "Buildable grass only (recommended)":
                    "Only true light-ground tiles are used. This is the safest flat mosaic and every converted cell remains buildable.",
                "Walkable ground (grass + mud)":
                    "Uses grass and dark mud. Both can be walked on, but mud is not a valid building surface.",
                "Color terrain (raw picture match)":
                    "Uses color-aware terrain classes and legal transitions, but keeps the picture's water/forest/rock coverage unless the selected safety profile repairs it.",
                "Land terrain only":
                    "Direct exact-tile matching with grass, mud, forest, and rock. Forest and rock can fragment movement.",
                "All game tiles (best picture)":
                    "Legacy exact-tile matching. It can scatter transitions, coast, water, trees, rock, and other non-buildable tiles independently.",
                "Solid terrain only":
                    "Legacy exact-tile matching using solid terrain families. Gameplay types may still be mixed.",
                "Custom selected tiles":
                    "Only your exact selected tile IDs are used. Their movement and buildability depend on those tile IDs.",
            }
            gameplay_note_var.set(notes.get(mode, "Tile gameplay depends on the selected candidate pool."))

        pool_var.trace_add("write", update_gameplay_note)
        update_gameplay_note()

        guide = ttk.LabelFrame(dialog, text="Colors learned from this Warcraft II tileset")
        guide.grid(row=5, column=0, columnspan=2, sticky="ew", padx=14, pady=(2, 8))
        color_guide = GraphicTileMatcher.material_color_guide(self.atlas)
        guide_items = (
            ("light_ground", "Buildable"), ("dark_ground", "Mud"),
            ("forest", "Forest"), ("mountains", "Rock"),
            ("light_water", "Water"), ("dark_water", "Deep water"),
            ("light_coast", "Light mud coast"), ("dark_coast", "Dark transition only"),
        )
        for column, (material, label) in enumerate(guide_items):
            rgb = color_guide.get(material, (96, 96, 96))
            brightness = (rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114) // 1000
            foreground = "#111111" if brightness >= 145 else "#ffffff"
            tk.Label(
                guide,
                text=label,
                bg=f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}",
                fg=foreground,
                relief="solid",
                borderwidth=1,
                padx=7,
                pady=5,
            ).grid(row=column // 4, column=column % 4, sticky="ew", padx=2, pady=4)
            guide.columnconfigure(column % 4, weight=1)

        ttk.Label(dialog, text="Gameplay safety:").grid(row=6, column=0, sticky="w", padx=14, pady=7)
        ttk.Combobox(
            dialog,
            state="readonly",
            textvariable=safety_var,
            values=tuple(PLAYABILITY_PROFILES),
            width=34,
        ).grid(row=6, column=1, sticky="ew", padx=14, pady=7)

        ttk.Checkbutton(
            dialog,
            text="Leave fully transparent parts of the graphic unchanged",
            variable=preserve_alpha_var,
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=14, pady=4)
        ttk.Checkbutton(
            dialog,
            text="Use nearby natural variants instead of repeating one tile",
            variable=natural_var,
        ).grid(row=8, column=0, columnspan=2, sticky="w", padx=14, pady=4)
        ttk.Checkbutton(
            dialog,
            text="Rebuild SQM and REGM movement values for changed tiles",
            variable=sync_var,
        ).grid(row=9, column=0, columnspan=2, sticky="w", padx=14, pady=4)

        progress_var = tk.StringVar(value="The graphic is sampled per map cell and matched to decoded game tiles.")
        ttk.Label(dialog, textvariable=progress_var, wraplength=560, justify="left").grid(
            row=10, column=0, columnspan=2, sticky="w", padx=14, pady=(10, 8)
        )

        buttons = ttk.Frame(dialog)
        buttons.grid(row=11, column=0, columnspan=2, sticky="e", padx=14, pady=(4, 14))

        def convert():
            assert self.pud is not None and self.atlas is not None
            convert_button.configure(state="disabled")
            cancel_button.configure(state="disabled")
            self.configure(cursor="watch")
            dialog.configure(cursor="watch")
            try:
                pool_mode = pool_var.get()
                if pool_mode == "Custom selected tiles":
                    if not custom_tile_ids:
                        raise ValueError("Choose at least one exact game tile for the custom tile pool.")
                    candidates = list(custom_tile_ids)
                else:
                    candidates = GraphicTileMatcher.candidates_for_mode(self.atlas, pool_mode)
                progress_var.set(f"Analyzing {len(candidates):,} decoded game tiles…")
                dialog.update_idletasks()
                matcher = GraphicTileMatcher(self.atlas, candidates)

                def update_progress(done: int, total: int):
                    if done == 1 or done == total or done % max(1, total // 20) == 0:
                        progress_var.set(f"Drawing graphic with game tiles: row {done:,} of {total:,}")
                        dialog.update_idletasks()

                semantic_mode = pool_mode in {
                    "Playable color map (recommended)",
                    "Color terrain (raw picture match)",
                }
                protected_cells: set[tuple[int, int]] = set()
                if semantic_mode:
                    try:
                        udta = self.pud.udta
                    except Exception:
                        udta = None
                    for unit in self.pud.units:
                        try:
                            movement = udta.get("movement_type", unit.type_id) if udta is not None else 0
                        except Exception:
                            movement = 0
                        # Land units and buildings need usable ground. Ships, oil
                        # patches, and shore structures must retain their water.
                        if movement != 0:
                            continue
                        footprint_w, footprint_h = self._object_footprint(unit.type_id)
                        padding = 1 if footprint_w > 1 or footprint_h > 1 else 0
                        for py in range(unit.y - padding, unit.y + footprint_h + padding):
                            for px in range(unit.x - padding, unit.x + footprint_w + padding):
                                if 0 <= px < map_w and 0 <= py < map_h:
                                    protected_cells.add((px, py))

                result = matcher.convert(
                    source_image,
                    self.pud.dimensions,
                    self.pud.terrain,
                    fit_mode=fit_var.get(),
                    preserve_transparency=preserve_alpha_var.get(),
                    natural_variants=natural_var.get(),
                    progress=update_progress,
                    semantic_materials=semantic_mode,
                    playability_profile=safety_var.get() if semantic_mode else "Preserve picture",
                    protected_cells=protected_cells,
                )
                self.push_undo()
                terrain = list(result.terrain)
                self.pud.terrain = terrain
                changed = set(result.changed_cells)
                if sync_var.get():
                    self._sync_movement_for_cells(terrain, changed, force=True)
                self._invalidate_smart_cache()
                self.mark_dirty()
                self.layer_combo.set("Terrain")
                self.layer = "Terrain"
                self.refresh_map_render()
                self.refresh_palette()
                self.refresh_map_stats()
                self.refresh_chunks_tree()
                self.refresh_validation()
                dialog.destroy()
                metrics = dict(result.gameplay_metrics)
                if metrics:
                    buildable = metrics.get("buildable", 0)
                    walkable = metrics.get("walkable", 0)
                    water = metrics.get("water", 0)
                    blocked = metrics.get("blocked", 0)
                    shore = metrics.get("shore", 0)
                    component_count = metrics.get("walkable_components", 0)
                    largest_component = metrics.get("largest_walkable_component", 0)
                else:
                    gameplay_counts = Counter(
                        GraphicTileMatcher.gameplay_class(self.atlas, tile_id)
                        for tile_id in result.terrain
                    )
                    buildable = gameplay_counts.get("buildable", 0)
                    walkable = gameplay_counts.get("walkable", 0)
                    water = gameplay_counts.get("water", 0)
                    blocked = gameplay_counts.get("blocked", 0)
                    shore = gameplay_counts.get("shore", 0)
                    component_count = 0
                    largest_component = 0
                self.status_var.set(
                    f"Converted {Path(path).name}: {len(changed):,} changed; {buildable:,} buildable; "
                    f"{result.gameplay_repairs:,} gameplay repair(s)."
                )
                topology = ""
                if result.gameplay_metrics:
                    topology = (
                        f"Walkable regions: {component_count:,}\n"
                        f"Largest connected walkable region: {largest_component:,} cells\n"
                        f"Gameplay cells repaired: {result.gameplay_repairs:,}\n"
                        f"Safety profile: {result.safety_profile}\n\n"
                    )
                messagebox.showinfo(
                    "Graphic converted",
                    f"Changed {len(changed):,} of {map_w * map_h:,} map cells.\n"
                    f"Matched against {result.candidate_count:,} decoded Warcraft II solid tiles.\n\n"
                    f"Buildable ground: {buildable:,}\n"
                    f"Walkable mud/ground transitions: {walkable:,}\n"
                    f"Water: {water:,}\n"
                    f"Shoreline: {shore:,}\n"
                    f"Blocked forest/rock/walls: {blocked:,}\n\n"
                    f"{topology}"
                    "The color-aware modes generate legal terrain bands instead of scattering transition tiles. "
                    "Select Buildability to inspect the result; Undo lets you try another safety profile.",
                )
            except Exception as exc:
                messagebox.showerror("Graphic conversion failed", str(exc))
                convert_button.configure(state="normal")
                cancel_button.configure(state="normal")
            finally:
                self.configure(cursor="")
                try:
                    if dialog.winfo_exists():
                        dialog.configure(cursor="")
                except tk.TclError:
                    pass

        cancel_button = ttk.Button(buttons, text="Cancel", command=dialog.destroy)
        cancel_button.pack(side="right", padx=4)
        convert_button = ttk.Button(buttons, text="Draw on Map", command=convert)
        convert_button.pack(side="right", padx=4)
        dialog.wait_window()

    def generate_custom_map_dialog(self):
        if not self.pud:
            return
        dialog = self._create_dialog(self)
        dialog.title("Generate Realistic Warcraft II World")
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry("1080x880")
        dialog.minsize(820, 680)

        header = ttk.Frame(dialog, style="Panel.TFrame", padding=(16, 10))
        header.pack(fill="x")
        ttk.Label(header, text="WORLD GENERATOR", style="Header.TLabel").pack(anchor="w")
        ttk.Label(header, text="Choose a map style, set your players, then preview before changing the map.").pack(anchor="w")
        footer = ttk.Frame(dialog, style="Panel.TFrame", padding=(12, 8))
        footer.pack(side="bottom", fill="x")
        nav = ttk.Frame(dialog, padding=(12, 2))
        nav.pack(fill="x")
        shell = ttk.Frame(dialog)
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(shell, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = ttk.Frame(canvas)
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window_id, width=event.width))
        # Bind the wheel to this dialog instead of bind_all. The 0.37 dialog
        # could leave a global callback pointing at a destroyed Canvas when it
        # closed under the mouse, producing an invalid-command TclError.
        dialog.bind("<MouseWheel>", lambda event: canvas.yview_scroll((-1 if event.delta > 0 else 1) * 3, "units"))

        current_w, current_h = self.pud.dimensions
        target_var = tk.StringVar(value="Create a new generated map")
        width_var = tk.StringVar(value="128")
        height_var = tk.StringVar(value="128")
        era_var = tk.StringVar(value=self._era_combo_text(self.pud.era))
        description_var = tk.StringVar(value=self.pud.description or "Generated PUD Studio map")
        seed_var = tk.StringVar(value=str((current_w * 1000003 + current_h * 9176 + len(self.pud.units) * 31) & 0x7FFFFFFF))

        base_var = tk.StringVar(value=MATERIAL_LABELS["light_ground"])
        water_var = tk.StringVar(value="12")
        water_blob_var = tk.StringVar(value="12")
        forest_var = tk.StringVar(value="28")
        forest_blob_var = tk.StringVar(value="9")
        minimum_start_forest_var = tk.StringVar(value="32")
        starting_forest_distance_var = tk.StringVar(value="12")
        mountain_var = tk.StringVar(value="4")
        mountain_blob_var = tk.StringVar(value="7")
        dark_var = tk.StringVar(value="6")
        dark_blob_var = tk.StringVar(value="8")
        river_count_var = tk.StringVar(value="0")
        river_width_var = tk.StringVar(value="2")
        river_meander_var = tk.StringVar(value="65")
        world_realism_var = tk.StringVar(value="85")
        biome_cohesion_var = tk.StringVar(value="82")
        natural_clearings_var = tk.StringVar(value="3")
        natural_var = tk.BooleanVar(value=True)
        compact_shores_var = tk.BooleanVar(value=True)
        generation_style_var = tk.StringVar(value="Asymmetric natural")
        asymmetry_var = tk.StringVar(value="65")
        roughness_var = tk.StringVar(value="55")
        preset_var = tk.StringVar(value="Classic BNE Battlefield")
        randomizer_profile_var = tk.StringVar(value="Balanced")
        mutation_intensity_var = tk.StringVar(value="25")

        players_var = tk.StringVar(value="2")
        human_players_var = tk.StringVar(value="1")
        layout_var = tk.StringVar(value="Asymmetric random")
        margin_var = tk.StringVar(value="10")
        clear_var = tk.StringVar(value="7")
        paths_var = tk.BooleanVar(value=True)
        path_width_var = tk.StringVar(value="2")
        path_style_var = tk.StringVar(value="Winding network")
        path_loops_var = tk.StringVar(value="1")
        race_var = tk.StringVar(value="Alternating")
        starts_var = tk.BooleanVar(value=True)
        base_style_var = tk.StringVar(value="None")
        workers_var = tk.StringVar(value="0")
        combat_units_var = tk.StringVar(value="0")

        mines_player_var = tk.StringVar(value="1")
        neutral_mines_var = tk.StringVar(value="2")
        gold_mine_var = tk.StringVar(value="60000")
        mine_distance_var = tk.StringVar(value="9")
        oil_patches_var = tk.StringVar(value="0")
        oil_per_body_var = tk.StringVar(value="1")
        minimum_water_body_var = tk.StringVar(value="24")
        oil_amount_var = tk.StringVar(value="30000")
        oil_mode_var = tk.StringVar(value="Deep water preferred")
        oil_shore_distance_var = tk.StringVar(value="3")
        oil_spacing_var = tk.StringVar(value="8")
        critters_var = tk.StringVar(value="0")
        resource_variance_var = tk.StringVar(value="0")
        landmarks_var = tk.StringVar(value="0")
        ruin_clusters_var = tk.StringVar(value="0")
        starting_gold_var = tk.StringVar(value="2000")
        starting_lumber_var = tk.StringVar(value="1000")
        starting_oil_var = tk.StringVar(value="0")
        replace_units_var = tk.BooleanVar(value=True)
        fairness_var = tk.StringVar(value="Competitive")
        quality_attempts_var = tk.StringVar(value="3")
        guarantee_connectivity_var = tk.BooleanVar(value=True)
        playable_bases_var = tk.BooleanVar(value=True)

        sections = {}
        def jump_to(frame):
            content.update_idletasks()
            canvas.yview_moveto(frame.winfo_y() / max(1, content.winfo_height()))

        def section(title: str) -> ttk.LabelFrame:
            frame = ttk.LabelFrame(content, text=title)
            frame.pack(fill="x", padx=12, pady=7)
            frame.columnconfigure(1, weight=1)
            frame.columnconfigure(3, weight=1)
            sections[title] = frame
            return frame

        def entry(frame, row, column, label, variable, width=12):
            ttk.Label(frame, text=label + ":").grid(row=row, column=column, sticky="w", padx=8, pady=5)
            widget = ttk.Entry(frame, textvariable=variable, width=width)
            widget.grid(row=row, column=column + 1, sticky="ew", padx=8, pady=5)
            return widget

        preset_values = {
            "Classic BNE Battlefield": {
                "players":"8","humans":"1","style":"Balanced natural","asymmetry":"30","roughness":"55",
                "layout":"Corners / edges","path_style":"Winding network","loops":"2","fairness":"Competitive",
                "quality":"3","water":"0","forest":"43","start_forest":"80","forest_distance":"10","mountains":"4","dark":"5",
                "mines":"1","neutral_mines":"12","paths":True,"guarantee":True,"oil":"0","oil_body":"0",
                "realism":"80","cohesion":"85","clearings":"3",
            },
            "Playable Skirmish": {
                "players": "2", "humans": "1", "style": "Balanced natural", "asymmetry": "30", "roughness": "45",
                "layout": "Random balanced", "path_style": "Winding network", "loops": "1", "fairness": "Competitive",
                "quality": "3", "water": "8", "forest": "24", "start_forest": "48", "forest_distance": "12", "mountains": "3", "dark": "5",
                "mines": "1", "neutral_mines": "3", "paths": True, "guarantee": True, "oil": "0", "oil_body": "1",
                "realism": "85", "cohesion": "85", "clearings": "3",
            },
            "Asymmetric Competitive": {
                "players": "2", "humans": "1", "style": "Asymmetric natural", "asymmetry": "65", "roughness": "55",
                "layout": "Asymmetric random", "path_style": "Winding network", "loops": "1", "fairness": "Competitive",
                "quality": "8", "water": "12", "forest": "28", "start_forest": "36", "forest_distance": "12", "mountains": "6", "dark": "8",
                "mines": "1", "neutral_mines": "2", "paths": True, "guarantee": True, "oil": "0", "oil_body": "1",
            },
            "Asymmetric FFA": {
                "players": "4", "humans": "1", "style": "Asymmetric natural", "asymmetry": "78", "roughness": "68",
                "layout": "Asymmetric random", "path_style": "Winding network", "loops": "2", "fairness": "Balanced",
                "quality": "6", "water": "15", "forest": "30", "start_forest": "36", "forest_distance": "12", "mountains": "7", "dark": "8",
                "mines": "1", "neutral_mines": "4", "paths": True, "guarantee": True, "oil": "0", "oil_body": "1",
            },
            "Wild Asymmetric": {
                "players": "4", "humans": "1", "style": "Wild asymmetric", "asymmetry": "95", "roughness": "90",
                "layout": "Asymmetric random", "path_style": "Winding network", "loops": "3", "fairness": "Wild",
                "quality": "3", "water": "22", "forest": "36", "start_forest": "24", "forest_distance": "14", "mountains": "11", "dark": "10",
                "mines": "1", "neutral_mines": "6", "paths": True, "guarantee": False, "oil": "1", "oil_body": "1",
            },
            "2v2 Team Battle": {
                "players": "4", "humans": "1", "style": "Asymmetric natural", "asymmetry": "58", "roughness": "52",
                "layout": "Horizontal teams", "path_style": "Minimum network", "loops": "1", "fairness": "Competitive",
                "quality": "8", "water": "10", "forest": "26", "start_forest": "40", "forest_distance": "12", "mountains": "5", "dark": "6",
                "mines": "1", "neutral_mines": "3", "paths": True, "guarantee": True, "oil": "0", "oil_body": "1",
            },
            "Island War": {
                "players": "4", "humans": "1", "style": "Asymmetric natural", "asymmetry": "72", "roughness": "62",
                "layout": "Corners / edges", "path_style": "Winding network", "loops": "1", "fairness": "Balanced",
                "quality": "6", "water": "42", "forest": "18", "start_forest": "28", "forest_distance": "11", "mountains": "3", "dark": "4",
                "mines": "1", "neutral_mines": "3", "paths": False, "guarantee": False, "oil": "4", "oil_body": "2",
            },
            "Natural World": {
                "players": "4", "humans": "1", "style": "Asymmetric natural", "asymmetry": "72", "roughness": "64",
                "layout": "Asymmetric random", "path_style": "Winding network", "loops": "2", "fairness": "Balanced",
                "quality": "10", "water": "17", "forest": "34", "start_forest": "42", "forest_distance": "13", "mountains": "9", "dark": "12",
                "mines": "1", "neutral_mines": "4", "paths": True, "guarantee": True, "oil": "2", "oil_body": "1",
                "realism": "94", "cohesion": "90", "clearings": "4",
            },
            "Classic Land": {
                "players": "2", "humans": "1", "style": "Balanced natural", "asymmetry": "25", "roughness": "45",
                "layout": "Random balanced", "path_style": "Minimum network", "loops": "0", "fairness": "Competitive",
                "quality": "8", "water": "5", "forest": "32", "start_forest": "40", "forest_distance": "12", "mountains": "5", "dark": "5",
                "mines": "1", "neutral_mines": "2", "paths": True, "guarantee": True, "oil": "0", "oil_body": "1",
                "realism": "70", "cohesion": "76", "clearings": "2",
            },
        }

        # Extra procedural-object defaults keep old presets readable while giving
        # each preset a useful starting personality.
        preset_extras = {
            "Classic BNE Battlefield": dict(base="None",combat="0",variance="0",landmarks="0",ruins="0"),
            "Playable Skirmish": dict(base="Economy", combat="0", variance="0", landmarks="0", ruins="0"),
            "Asymmetric Competitive": dict(base="Economy", combat="0", variance="0", landmarks="1", ruins="1"),
            "Asymmetric FFA": dict(base="Hall only", combat="2", variance="12", landmarks="2", ruins="2"),
            "Wild Asymmetric": dict(base="Random", combat="3", variance="35", landmarks="5", ruins="6"),
            "2v2 Team Battle": dict(base="Skirmish", combat="3", variance="5", landmarks="1", ruins="2"),
            "Island War": dict(base="Economy", combat="1", variance="15", landmarks="3", ruins="2"),
            "Natural World": dict(base="Economy", combat="1", variance="12", landmarks="5", ruins="4"),
            "Classic Land": dict(base="Hall only", combat="0", variance="0", landmarks="1", ruins="1"),
        }

        def apply_preset():
            values = preset_values[preset_var.get()]
            players_var.set(values["players"])
            human_players_var.set(values["humans"])
            generation_style_var.set(values["style"])
            asymmetry_var.set(values["asymmetry"])
            roughness_var.set(values["roughness"])
            layout_var.set(values["layout"])
            path_style_var.set(values["path_style"])
            path_loops_var.set(values["loops"])
            fairness_var.set(values["fairness"])
            quality_attempts_var.set(values["quality"])
            water_var.set(values["water"])
            forest_var.set(values["forest"])
            minimum_start_forest_var.set(values.get("start_forest", "32"))
            starting_forest_distance_var.set(values.get("forest_distance", "12"))
            mountain_var.set(values["mountains"])
            dark_var.set(values["dark"])
            mines_player_var.set(values["mines"])
            neutral_mines_var.set(values["neutral_mines"])
            paths_var.set(values["paths"])
            guarantee_connectivity_var.set(values["guarantee"])
            oil_patches_var.set(values["oil"])
            oil_per_body_var.set(values.get("oil_body", "1"))
            oil_mode_var.set(values.get("oil_mode", "Deep water preferred"))
            oil_shore_distance_var.set(values.get("oil_depth", "3"))
            oil_spacing_var.set(values.get("oil_spacing", "8"))
            world_realism_var.set(values.get("realism", "84"))
            biome_cohesion_var.set(values.get("cohesion", "80"))
            natural_clearings_var.set(values.get("clearings", "3"))
            extras = preset_extras[preset_var.get()]
            base_style_var.set(extras["base"])
            if preset_var.get()=="Classic BNE Battlefield":
                workers_var.set("0")
                clear_var.set("7")
                path_width_var.set("3")
                margin_var.set("14")
                mine_distance_var.set("8")
                forest_blob_var.set("11")
                if target_var.get().startswith("Create"):
                    width_var.set("128")
                    height_var.set("128")
            if preset_var.get()=="Playable Skirmish":
                workers_var.set("4")
                clear_var.set("9")
                path_width_var.set("4")
                margin_var.set("12")
                water_blob_var.set("18")
            combat_units_var.set(extras["combat"])
            resource_variance_var.set(extras["variance"])
            landmarks_var.set(extras["landmarks"])
            ruin_clusters_var.set(extras["ruins"])

        def _safe_int(variable, fallback):
            try:
                return int(variable.get().strip(), 0)
            except Exception:
                return fallback

        def current_randomizer_values():
            return {
                "base": self.material_key_by_label.get(base_var.get(), "light_ground"),
                "natural": natural_var.get(), "style": generation_style_var.get(),
                "asymmetry": _safe_int(asymmetry_var, 65), "roughness": _safe_int(roughness_var, 55),
                "water": _safe_int(water_var, 12), "water_blob": _safe_int(water_blob_var, 12),
                "forest": _safe_int(forest_var, 28), "forest_blob": _safe_int(forest_blob_var, 9),
                "start_forest": _safe_int(minimum_start_forest_var, 32),
                "forest_distance": _safe_int(starting_forest_distance_var, 12),
                "mountains": _safe_int(mountain_var, 4), "mountain_blob": _safe_int(mountain_blob_var, 7),
                "dark": _safe_int(dark_var, 6), "dark_blob": _safe_int(dark_blob_var, 8),
                "river_count": _safe_int(river_count_var, 0), "river_width": _safe_int(river_width_var, 2),
                "river_meander": _safe_int(river_meander_var, 65),
                "realism": _safe_int(world_realism_var, 85), "cohesion": _safe_int(biome_cohesion_var, 82),
                "clearings": _safe_int(natural_clearings_var, 3),
                "players": _safe_int(players_var, 2), "humans": _safe_int(human_players_var, 1),
                "layout": layout_var.get(), "margin": _safe_int(margin_var, 10), "clear": _safe_int(clear_var, 7),
                "paths": paths_var.get(), "path_width": _safe_int(path_width_var, 2),
                "path_style": path_style_var.get(), "loops": _safe_int(path_loops_var, 1),
                "guarantee": guarantee_connectivity_var.get(), "fairness": fairness_var.get(),
                "quality": _safe_int(quality_attempts_var, 8), "race": race_var.get(), "starts": starts_var.get(),
                "base_style": base_style_var.get(), "workers": _safe_int(workers_var, 0),
                "combat": _safe_int(combat_units_var, 0), "mines": _safe_int(mines_player_var, 1),
                "neutral_mines": _safe_int(neutral_mines_var, 2), "gold_amount": _safe_int(gold_mine_var, 60000),
                "mine_distance": _safe_int(mine_distance_var, 9), "oil": _safe_int(oil_patches_var, 0),
                "oil_body": _safe_int(oil_per_body_var, 1),
                "minimum_water_body": _safe_int(minimum_water_body_var, 24),
                "oil_amount": _safe_int(oil_amount_var, 30000), "oil_mode": oil_mode_var.get(),
                "oil_depth": _safe_int(oil_shore_distance_var, 3), "oil_spacing": _safe_int(oil_spacing_var, 8),
                "critters": _safe_int(critters_var, 0), "variance": _safe_int(resource_variance_var, 0),
                "landmarks": _safe_int(landmarks_var, 0), "ruins": _safe_int(ruin_clusters_var, 0),
                "starting_gold": _safe_int(starting_gold_var, 2000),
                "starting_lumber": _safe_int(starting_lumber_var, 1000),
                "starting_oil": _safe_int(starting_oil_var, 0), "replace_units": replace_units_var.get(),
            }

        def apply_randomized(values, category="all"):
            if category in {"all", "terrain"}:
                base_var.set(MATERIAL_LABELS.get(values.get("base", "light_ground"), MATERIAL_LABELS["light_ground"]))
                natural_var.set(bool(values.get("natural", True)))
                generation_style_var.set(values["style"])
                asymmetry_var.set(str(values["asymmetry"]))
                roughness_var.set(str(values["roughness"]))
                water_var.set(str(values["water"]))
                water_blob_var.set(str(values["water_blob"]))
                forest_var.set(str(values["forest"]))
                forest_blob_var.set(str(values["forest_blob"]))
                minimum_start_forest_var.set(str(values["start_forest"]))
                starting_forest_distance_var.set(str(values["forest_distance"]))
                mountain_var.set(str(values["mountains"]))
                mountain_blob_var.set(str(values["mountain_blob"]))
                dark_var.set(str(values["dark"]))
                dark_blob_var.set(str(values["dark_blob"]))
                river_count_var.set(str(values["river_count"]))
                river_width_var.set(str(values["river_width"]))
                river_meander_var.set(str(values["river_meander"]))
                world_realism_var.set(str(values.get("realism", 85)))
                biome_cohesion_var.set(str(values.get("cohesion", 82)))
                natural_clearings_var.set(str(values.get("clearings", 3)))
            if category in {"all", "starts"}:
                players_var.set(str(values["players"]))
                human_players_var.set(str(min(values["humans"], values["players"])))
                layout_var.set(values["layout"])
                margin_var.set(str(values["margin"]))
                clear_var.set(str(values["clear"]))
                paths_var.set(bool(values["paths"]))
                path_width_var.set(str(values["path_width"]))
                path_style_var.set(values["path_style"])
                path_loops_var.set(str(values["loops"]))
                guarantee_connectivity_var.set(bool(values["guarantee"]))
                fairness_var.set(values["fairness"])
                quality_attempts_var.set(str(values["quality"]))
                race_var.set(values["race"])
                starts_var.set(bool(values["starts"]))
                base_style_var.set(values["base_style"])
                workers_var.set(str(values["workers"]))
                combat_units_var.set(str(values["combat"]))
            if category in {"all", "resources"}:
                mines_player_var.set(str(values["mines"]))
                neutral_mines_var.set(str(values["neutral_mines"]))
                gold_mine_var.set(str(values["gold_amount"]))
                mine_distance_var.set(str(values["mine_distance"]))
                oil_patches_var.set(str(values["oil"]))
                oil_per_body_var.set(str(values["oil_body"]))
                minimum_water_body_var.set(str(values["minimum_water_body"]))
                oil_amount_var.set(str(values["oil_amount"]))
                oil_mode_var.set(values["oil_mode"])
                oil_shore_distance_var.set(str(values["oil_depth"]))
                oil_spacing_var.set(str(values["oil_spacing"]))
                critters_var.set(str(values["critters"]))
                resource_variance_var.set(str(values["variance"]))
                landmarks_var.set(str(values["landmarks"]))
                ruin_clusters_var.set(str(values["ruins"]))
                starting_gold_var.set(str(values["starting_gold"]))
                starting_lumber_var.set(str(values["starting_lumber"]))
                starting_oil_var.set(str(values["starting_oil"]))
                replace_units_var.set(bool(values["replace_units"]))

        def randomize_controls(category="all"):
            import time
            random_seed = time.time_ns() & 0x7FFFFFFF
            current_players = _safe_int(players_var, 4)
            values = randomized_generation_values(
                random_seed,
                randomizer_profile_var.get(),
                width=_safe_int(width_var, current_w),
                height=_safe_int(height_var, current_h),
                player_count=None if category == "all" else current_players,
            )
            seed_var.set(str(random_seed))
            apply_randomized(values, category)
            progress_var.set(
                f"{values['profile']} randomization applied to {category}. Values are correlated and remain editable."
            )

        def mutate_controls(category="all"):
            import time
            mutation_seed = time.time_ns() & 0x7FFFFFFF
            intensity = max(5, min(100, _safe_int(mutation_intensity_var, 25)))
            values = mutate_generation_values(
                current_randomizer_values(), mutation_seed, randomizer_profile_var.get(),
                width=_safe_int(width_var, current_w), height=_safe_int(height_var, current_h),
                intensity=intensity, category=category,
            )
            seed_var.set(str(mutation_seed))
            apply_randomized(values, category)
            progress_var.set(
                f"Mutated {category} by {intensity}% toward the {values['profile']} profile. Existing settings were preserved where possible."
            )

        presets = section("Generator presets and smart randomizer")
        ttk.Label(presets, text="Preset:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        preset_combo = ttk.Combobox(presets, state="readonly", textvariable=preset_var, values=tuple(preset_values), width=28)
        preset_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=5)
        preset_combo.bind("<<ComboboxSelected>>", lambda _event: apply_preset())
        ttk.Button(presets, text="Apply Preset", command=apply_preset).grid(row=0, column=2, padx=8, pady=5)
        ttk.Label(presets, text="Random style:").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(
            presets, state="readonly", textvariable=randomizer_profile_var,
            values=RANDOMIZER_PROFILES, width=28,
        ).grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(presets, text="Randomize All", command=lambda: randomize_controls("all")).grid(row=1, column=2, padx=8, pady=5)
        ttk.Label(presets, text="Mutation strength %:").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(presets, state="readonly", textvariable=mutation_intensity_var, values=("10", "25", "40", "60", "80"), width=10).grid(row=2, column=1, sticky="w", padx=8, pady=5)
        ttk.Button(presets, text="Mutate Current Settings", command=lambda: mutate_controls("all")).grid(row=2, column=2, padx=8, pady=5)
        rerolls = ttk.Frame(presets)
        rerolls.grid(row=3, column=0, columnspan=4, sticky="ew", padx=6, pady=4)
        ttk.Button(rerolls, text="Reroll Terrain", command=lambda: randomize_controls("terrain")).pack(side="left", fill="x", expand=True, padx=3)
        ttk.Button(rerolls, text="Reroll Starts / Routes", command=lambda: randomize_controls("starts")).pack(side="left", fill="x", expand=True, padx=3)
        ttk.Button(rerolls, text="Reroll Resources / Scenery", command=lambda: randomize_controls("resources")).pack(side="left", fill="x", expand=True, padx=3)
        ttk.Label(
            presets,
            text="The smart randomizer chooses a map archetype first, then keeps terrain density, oil, routes, bases, and quality settings coherent. Every value remains editable.",
            wraplength=850, justify="left",
        ).grid(row=4, column=0, columnspan=4, sticky="w", padx=8, pady=4)
        mutate_rerolls = ttk.Frame(presets)
        mutate_rerolls.grid(row=5, column=0, columnspan=4, sticky="ew", padx=6, pady=4)
        ttk.Button(mutate_rerolls, text="Mutate Terrain", command=lambda: mutate_controls("terrain")).pack(side="left", fill="x", expand=True, padx=3)
        ttk.Button(mutate_rerolls, text="Mutate Starts / Routes", command=lambda: mutate_controls("starts")).pack(side="left", fill="x", expand=True, padx=3)
        ttk.Button(mutate_rerolls, text="Mutate Resources / Scenery", command=lambda: mutate_controls("resources")).pack(side="left", fill="x", expand=True, padx=3)

        target = section("Map target")
        ttk.Label(target, text="Generate into:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        target_combo = ttk.Combobox(
            target, state="readonly", textvariable=target_var,
            values=("Replace current map terrain and objects", "Create a new generated map"), width=38,
        )
        target_combo.grid(row=0, column=1, sticky="ew", padx=8, pady=5)
        entry(target, 0, 2, "Seed", seed_var)
        ttk.Button(target, text="New Seed", command=lambda: seed_var.set(str(__import__('time').time_ns() & 0x7FFFFFFF))).grid(row=0, column=4, padx=8, pady=5)
        ttk.Label(target, text="Width:").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        width_combo = ttk.Combobox(target, state="readonly", textvariable=width_var, values=MAP_SIZE_VALUES, width=12)
        width_combo.grid(row=1, column=1, sticky="w", padx=8, pady=5)
        ttk.Label(target, text="Height:").grid(row=1, column=2, sticky="w", padx=8, pady=5)
        height_combo = ttk.Combobox(target, state="readonly", textvariable=height_var, values=MAP_SIZE_VALUES, width=12)
        height_combo.grid(row=1, column=3, sticky="w", padx=8, pady=5)
        def target_changed(_event=None):
            replace_current = target_var.get().startswith("Replace")
            if replace_current:
                width_var.set(str(current_w))
                height_var.set(str(current_h))
            for widget in (width_combo, height_combo):
                widget.configure(state="disabled" if replace_current else "readonly")
        target_combo.bind("<<ComboboxSelected>>", target_changed)
        ttk.Label(target, text="Tileset:").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(target, state="readonly", textvariable=era_var, values=tuple(f"{k} — {v}" for k, v in ERA_NAMES.items()), width=24).grid(row=2, column=1, sticky="ew", padx=8, pady=5)
        ttk.Label(target, text="Description:").grid(row=2, column=2, sticky="w", padx=8, pady=5)
        ttk.Entry(target, textvariable=description_var).grid(row=2, column=3, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Label(
            target,
            text=(
                f"Extended sizes above {CLASSIC_MAP_DIMENSION}×{CLASSIC_MAP_DIMENSION} require a compatible game/runtime."
            ),
            wraplength=850,
            justify="left",
        ).grid(row=3, column=0, columnspan=5, sticky="w", padx=8, pady=4)

        terrain = section("Terrain generation")
        ttk.Label(terrain, text="Base ground:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(
            terrain, state="readonly", textvariable=base_var,
            values=(MATERIAL_LABELS["light_ground"], MATERIAL_LABELS["dark_ground"]), width=22,
        ).grid(row=0, column=1, sticky="ew", padx=8, pady=5)
        ttk.Checkbutton(terrain, text="Use natural game-tile variants", variable=natural_var).grid(row=0, column=2, columnspan=2, sticky="w", padx=8, pady=5)
        ttk.Label(terrain, text="Generation style:").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(terrain, state="readonly", textvariable=generation_style_var, values=("Balanced natural", "Asymmetric natural", "Wild asymmetric"), width=22).grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        entry(terrain, 1, 2, "Asymmetry strength %", asymmetry_var)
        entry(terrain, 2, 0, "Terrain roughness %", roughness_var)
        entry(terrain, 3, 0, "Water %", water_var)
        entry(terrain, 3, 2, "Water cluster size", water_blob_var)
        entry(terrain, 4, 0, "Forest / trees %", forest_var)
        entry(terrain, 4, 2, "Forest cluster size", forest_blob_var)
        entry(terrain, 5, 0, "Minimum chop-ready trees per player", minimum_start_forest_var)
        entry(terrain, 5, 2, "Starting forest distance", starting_forest_distance_var)
        entry(terrain, 6, 0, "Mountains %", mountain_var)
        entry(terrain, 6, 2, "Mountain cluster size", mountain_blob_var)
        entry(terrain, 7, 0, "Dark ground %", dark_var)
        entry(terrain, 7, 2, "Dark-ground cluster", dark_blob_var)
        entry(terrain, 8, 0, "World realism %", world_realism_var)
        entry(terrain, 8, 2, "Biome cohesion %", biome_cohesion_var)
        entry(terrain, 9, 0, "Natural forest clearings", natural_clearings_var)
        entry(terrain, 9, 2, "Meandering rivers", river_count_var)
        entry(terrain, 10, 0, "River width", river_width_var)
        entry(terrain, 10, 2, "River meander %", river_meander_var)
        ttk.Checkbutton(terrain, text="Compact light-mud shorelines (recommended)", variable=compact_shores_var).grid(row=12, column=0, columnspan=4, sticky="w", padx=8, pady=5)
        ttk.Label(
            terrain,
            text="World realism smooths one-tile noise, grows coherent forest/rock masses, creates organic ground skirts and forest clearings, and then rebuilds legal Warcraft II transitions. Rivers remain protected-start-aware and receive proper shoreline chains.",
            wraplength=850, justify="left",
        ).grid(row=11, column=0, columnspan=4, sticky="w", padx=8, pady=4)

        players = section("Players and starting areas")
        ttk.Label(players, text="Players:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(players, state="readonly", textvariable=players_var, values=tuple(str(i) for i in range(1, 9)), width=12).grid(row=0, column=1, sticky="w", padx=8, pady=5)
        entry(players, 0, 2, "Human-controlled players", human_players_var)
        ttk.Label(players, text="Start layout:").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(
            players, state="readonly", textvariable=layout_var,
            values=("Ring", "Corners / edges", "Horizontal teams", "Vertical teams", "Random balanced", "Asymmetric random"), width=24,
        ).grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        ttk.Label(players, text="Player races:").grid(row=1, column=2, sticky="w", padx=8, pady=5)
        ttk.Combobox(
            players, state="readonly", textvariable=race_var,
            values=("Alternating", "All Human", "All Orc", "Random"), width=20,
        ).grid(row=1, column=3, sticky="ew", padx=8, pady=5)
        entry(players, 2, 0, "Edge margin", margin_var)
        entry(players, 2, 2, "Clear radius around starts", clear_var)
        ttk.Label(players, text="Path style:").grid(row=3, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(players, state="readonly", textvariable=path_style_var, values=("Winding network", "Minimum network", "Center hub"), width=24).grid(row=3, column=1, sticky="ew", padx=8, pady=5)
        entry(players, 3, 2, "Path width", path_width_var)
        ttk.Checkbutton(players, text="Connect starts with clear paths", variable=paths_var).grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=5)
        entry(players, 4, 2, "Extra path loops", path_loops_var)
        ttk.Checkbutton(players, text="Place Start Location records", variable=starts_var).grid(row=5, column=0, columnspan=2, sticky="w", padx=8, pady=5)
        ttk.Label(players, text="Starting base package:").grid(row=5, column=2, sticky="w", padx=8, pady=5)
        ttk.Combobox(
            players, state="readonly", textvariable=base_style_var,
            values=("None", "Hall only", "Economy", "Skirmish", "Full base", "Random"), width=20,
        ).grid(row=5, column=3, sticky="ew", padx=8, pady=5)
        entry(players, 6, 0, "Workers per player", workers_var)
        entry(players, 6, 2, "Combat units per player", combat_units_var)

        resources = section("Resources and neutral objects")
        entry(resources, 0, 0, "Gold mines per player", mines_player_var)
        entry(resources, 0, 2, "Neutral gold mines", neutral_mines_var)
        entry(resources, 1, 0, "Gold in each mine", gold_mine_var)
        entry(resources, 1, 2, "Mine distance from start", mine_distance_var)
        entry(resources, 2, 0, "Global minimum oil patches", oil_patches_var)
        entry(resources, 2, 2, "Minimum oil per water body", oil_per_body_var)
        entry(resources, 3, 0, "Minimum water-body tiles", minimum_water_body_var)
        entry(resources, 3, 2, "Oil in each patch", oil_amount_var)
        ttk.Label(resources, text="Oil placement:").grid(row=4, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(
            resources, state="readonly", textvariable=oil_mode_var,
            values=("Deep water preferred", "Deep water only", "Mixed depths", "Anywhere"), width=24,
        ).grid(row=4, column=1, sticky="ew", padx=8, pady=5)
        entry(resources, 4, 2, "Minimum tiles from shore", oil_shore_distance_var)
        entry(resources, 5, 0, "Minimum oil spacing", oil_spacing_var)
        entry(resources, 5, 2, "Neutral critters", critters_var)
        entry(resources, 6, 0, "Mine/oil variance %", resource_variance_var)
        entry(resources, 6, 2, "Neutral landmarks", landmarks_var)
        entry(resources, 7, 0, "Destroyed-place clusters", ruin_clusters_var)
        ttk.Checkbutton(resources, text="Replace existing units/buildings (unchecked protects them)", variable=replace_units_var).grid(row=8, column=0, columnspan=4, sticky="w", padx=8, pady=5)
        ttk.Label(
            resources,
            text="Oil is distributed per connected water body. Deep-water modes score distance from the actual shoreline—not distance from the map edge—and spread multiple patches through the basin.",
            wraplength=850, justify="left",
        ).grid(row=9, column=0, columnspan=4, sticky="w", padx=8, pady=4)

        quality = section("Quality and playability")
        ttk.Label(quality, text="Fairness mode:").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Combobox(quality, state="readonly", textvariable=fairness_var, values=("Competitive", "Balanced", "Wild"), width=20).grid(row=0, column=1, sticky="ew", padx=8, pady=5)
        entry(quality, 0, 2, "Quality generation passes", quality_attempts_var)
        ttk.Checkbutton(quality, text="Guarantee land connectivity between player starts", variable=guarantee_connectivity_var).grid(row=1, column=0, columnspan=4, sticky="w", padx=8, pady=5)
        ttk.Checkbutton(quality,text="Playable bases: larger clearings, wide routes and contested expansions",variable=playable_bases_var).grid(row=3,column=0,columnspan=4,sticky="w",padx=8,pady=5)
        ttk.Label(quality, text="Competitive/Balanced modes repair missing player mines and select the best map from multiple deterministic passes. Wild mode permits deliberate imbalance.", wraplength=850, justify="left").grid(row=2, column=0, columnspan=4, sticky="w", padx=8, pady=5)

        starting = section("Starting player resources")
        entry(starting, 0, 0, "Starting gold", starting_gold_var)
        entry(starting, 0, 2, "Starting lumber", starting_lumber_var)
        entry(starting, 1, 0, "Starting oil", starting_oil_var)

        help_text = (
            "Trees are generated as forest terrain tiles, not fake UNIT records. Gold mines, oil patches, starting locations, "
            "optional base packages/workers/combat units, neutral landmarks/ruins, player controllers, races, and starting resources are written into the PUD. "
            "Gold mines use balanced ring slots around every start. Each player also receives a protected, chop-ready forest patch at a comparable distance without blocking the hall or mine route. "
            "Significant connected water bodies receive their own oil minimum, with optional deep-water placement and spacing. "
            "The World Realism pass removes isolated terrain noise, clusters biomes, adds organic forest/rock skirts and natural clearings, while preserving player access and legal shore/terrain transitions. "
            "Preserved existing objects reserve their footprints and required land/water. A configured Warcraft II tileset produces proper terrain variants and boundary tiles."
        )
        ttk.Label(content, text=help_text, wraplength=900, justify="left").pack(fill="x", padx=16, pady=8)

        progress_var = tk.StringVar(value="Ready to generate. The entire operation is one Undo step.")
        ttk.Label(footer, textvariable=progress_var, wraplength=900, justify="left").pack(fill="x", pady=(0, 4))
        progress_bar = ttk.Progressbar(footer, mode="determinate", maximum=1, value=0)
        progress_bar.pack(fill="x", pady=(0, 6))
        buttons = ttk.Frame(footer)
        buttons.pack(fill="x")

        for title, label in (("Generator presets and smart randomizer", "Presets"), ("Map target", "Map size"), ("Terrain generation", "Terrain"), ("Players and starting areas", "Players"), ("Resources and neutral objects", "Resources"), ("Quality and playability", "Quality"), ("Starting player resources", "Starting stock")):
            ttk.Button(nav, text=label, width=0, command=lambda frame=sections[title]: jump_to(frame)).pack(side="left", padx=2)
        # Explicit speed choices avoid making first-time users guess the pass count.
        for label, count in (("Fast", 1), ("Balanced", 3), ("Best", 8)):
            ttk.Button(buttons, text=label, width=0, command=lambda n=count: quality_attempts_var.set(str(n))).pack(side="left", padx=2)

        def report_progress(attempt, total):
            progress_bar.configure(maximum=total, value=attempt-1)
            progress_var.set(f"Generating candidate {attempt} of {total}...")
            dialog.update_idletasks()

        active_cancel = [None]
        def close_generator():
            if active_cancel[0] is not None:
                active_cancel[0].set()
                progress_var.set("Cancelling after the current generation pass...")
            else:
                dialog.destroy()

        def run_generation(generator):
            cancel = threading.Event()
            active_cancel[0] = cancel
            events = queue.Queue()
            done = tk.BooleanVar(value=False)
            outcome = {}
            disabled = []
            def descendants(parent):
                for child in parent.winfo_children():
                    yield child
                    yield from descendants(child)
            for widget in descendants(dialog):
                if widget is cancel_button or not isinstance(widget, (ttk.Button, ttk.Entry, ttk.Combobox, ttk.Checkbutton)):
                    continue
                old_state = str(widget.cget("state"))
                disabled.append((widget,old_state))
                widget.configure(state="disabled")
            cancel_button.configure(text="Stop")
            def worker():
                try:
                    def progress(attempt,total):
                        if cancel.is_set():
                            raise InterruptedError("Generation cancelled")
                        events.put(("progress",(attempt,total)))
                    result = generator.generate(progress=progress)
                    events.put(("done",None if cancel.is_set() else result))
                except InterruptedError:
                    events.put(("done",None))
                except Exception as exc:
                    events.put(("error",exc))
            def poll():
                try:
                    while True:
                        kind,payload = events.get_nowait()
                        if kind == "progress" and not cancel.is_set():
                            report_progress(*payload)
                        elif kind in ("done","error"):
                            outcome[kind] = payload
                            done.set(True)
                            return
                except queue.Empty:
                    dialog.after(50,poll)
            # Tk variables from closed dialogs must be collected on the UI
            # thread, not by Python's cyclic GC inside a long generation pass.
            import gc
            gc.collect()
            gc_was_enabled = gc.isenabled()
            gc.disable()
            thread = threading.Thread(target=worker,daemon=True)
            try:
                thread.start()
                dialog.after(50,poll)
                dialog.wait_variable(done)
                thread.join()
            finally:
                if gc_was_enabled:
                    gc.enable()
            active_cancel[0] = None
            cancel_button.configure(text="Cancel")
            for widget,old_state in disabled:
                if widget.winfo_exists():
                    widget.configure(state=old_state)
            if "error" in outcome:
                raise outcome["error"]
            return outcome.get("done")

        def confirm_preview(result, atlas, width, height):
            preview = self._create_dialog(dialog)
            preview.title("World preview - review before applying")
            preview.transient(dialog)
            preview.grab_set()
            accepted = [False]
            frame = ttk.Frame(preview, padding=14)
            frame.pack(fill="both", expand=True)
            ttk.Label(frame, text=f"{width} x {height}  |  Seed {result.seed}  |  Quality {result.quality_score:.1f}/100", style="Header.TLabel").pack(anchor="w")
            budget = max(200, min(500, preview.winfo_screenheight() - (330 if len(result.starts) > 4 else 240)))
            tile_size = max(1, min(8, budget // max(width, height)))
            if Image is not None:
                image = Image.new("RGB", (width * tile_size, height * tile_size))
                colors = {"light_water":"#347fb5", "dark_water":"#18517f", "light_coast":"#b08c46", "dark_coast":"#916b35", "light_ground":"#588c30", "dark_ground":"#386423", "forest":"#174421", "mountains":"#77716b"}
                cached_tiles = {}
                for i, tile_id in enumerate(result.terrain):
                    xy = ((i % width)*tile_size, (i // width)*tile_size)
                    if atlas:
                        if tile_id not in cached_tiles:
                            cached_tiles[tile_id] = atlas.tile(tile_id, tile_size)
                        image.paste(cached_tiles[tile_id], xy)
                    else:
                        image.paste(colors.get(result.materials[i], "#888888"), (*xy, xy[0]+tile_size, xy[1]+tile_size))
                draw = ImageDraw.Draw(image)
                for index, (x, y) in enumerate(result.starts):
                    cx, cy = x*tile_size+tile_size//2, y*tile_size+tile_size//2
                    radius = max(3, tile_size)
                    draw.ellipse((cx-radius,cy-radius,cx+radius,cy+radius), fill=PLAYER_COLORS[index], outline="white", width=1)
                    draw.text((cx+radius+1,cy-radius),str(index+1),fill="white",stroke_width=1,stroke_fill="black")
                for unit in result.units:
                    if unit.type_id in (0x5C,0x5D):
                        x,y = unit.x*tile_size,unit.y*tile_size
                        draw.rectangle((x,y,x+max(2,tile_size),y+max(2,tile_size)),fill="#ffd34e" if unit.type_id==0x5C else "#90dfff",outline="black")
                photo = ImageTk.PhotoImage(image, master=preview)
                label = ttk.Label(frame, image=photo)
                label.image = photo
                label.pack(pady=10)
            summary = f"{len(result.starts)} players  |  {result.counts.get('gold_mines',0)} gold mines  |  {result.counts.get('oil_patches',0)} oil patches  |  Land routes: {'connected' if result.counts.get('connected_starts') else 'not all connected'}"
            ttk.Label(frame, text=summary, wraplength=620).pack(anchor="w", pady=4)
            ttk.Label(frame, text="Legend: numbered circles = player starts | yellow squares = gold | blue squares = oil", wraplength=620).pack(anchor="w")
            if result.playability:
                ttk.Label(frame,text=f"Playability audit: {result.critical_issues} critical issues | {result.counts.get('reserved_expansion_pads',0)}/{result.counts.get('expansion_mines',0)} expansion clearings",style="Header.TLabel").pack(anchor="w",pady=(5,0))
                ttk.Label(frame,text=f"Legal starting hall sites: {result.counts.get('verified_starting_hall_sites',0)}/{len(result.starts)} | Regions with expansion: {result.counts.get('regional_expansion_coverage',0)}/{len(result.starts)}",wraplength=620).pack(anchor="w")
                stats=ttk.Frame(frame)
                stats.pack(fill="x",pady=5)
                for col,(label,width_) in enumerate((("Player",7),("Free sites",10),("Gold access",12),("Gold walk",10),("Trees",8),("Wood walk",10),("Exits",7),("Routes",8),("Expansions",10))):
                    ttk.Label(stats,text=label,width=width_).grid(row=0,column=col,sticky="w")
                for i,row in enumerate(result.playability,1):
                    vals=(f"P{i}",str(row.building_sites),str(row.reachable_mines),str(row.mine_walk) if row.mine_walk>=0 else "-",str(row.reachable_trees),str(row.lumber_walk) if row.lumber_walk>=0 else "-",str(row.exit_tiles),f"{row.connected_players}/{len(result.starts)}",str(row.reachable_expansions))
                    for col,value in enumerate(vals):
                        ttk.Label(stats,text=value).grid(row=i,column=col,sticky="w")
            warnings = [w for w in result.warnings if not w.startswith("Quality pass")]
            if warnings:
                ttk.Label(frame, text="Warnings: " + " | ".join(warnings), wraplength=620, justify="left").pack(anchor="w", pady=4)
            actions = ttk.Frame(frame)
            actions.pack(fill="x", pady=(8,0))
            def accept():
                accepted[0] = True
                preview.destroy()
            ttk.Button(actions, text="Apply this world", style="Accent.TButton", command=accept).pack(side="right", padx=4)
            ttk.Button(actions, text="Back to settings", command=preview.destroy).pack(side="right", padx=4)
            def reroll():
                seed_var.set(str(__import__("time").time_ns() & 0x7FFFFFFF))
                preview.destroy()
            ttk.Button(actions, text="New seed", command=reroll).pack(side="left", padx=4)
            preview.wait_window()
            if dialog.winfo_exists():
                dialog.grab_set()
            return accepted[0]

        def parse_int(variable, label, minimum=0, maximum=None):
            try:
                value = int(variable.get().strip(), 0)
            except ValueError as exc:
                raise ValueError(f"{label} must be a whole number.") from exc
            if value < minimum or (maximum is not None and value > maximum):
                upper = f" and no more than {maximum}" if maximum is not None else ""
                raise ValueError(f"{label} must be at least {minimum}{upper}.")
            return value

        def parse_percent(variable, label):
            try:
                value = float(variable.get().strip())
            except ValueError as exc:
                raise ValueError(f"{label} must be a number.") from exc
            if not 0 <= value <= 100:
                raise ValueError(f"{label} must be between 0 and 100.")
            return value

        def generate():
            generate_button.configure(state="disabled")
            try:
                width = parse_int(width_var, "Width", MIN_MAP_DIMENSION, MAX_MAP_DIMENSION)
                height = parse_int(height_var, "Height", MIN_MAP_DIMENSION, MAX_MAP_DIMENSION)
                player_count = parse_int(players_var, "Players", 1, 8)
                human_count = parse_int(human_players_var, "Human-controlled players", 0, player_count)
                seed = parse_int(seed_var, "Seed", 0)
                era = self._combo_int(era_var.get(), self.pud.era)
                base_key = self.material_key_by_label.get(base_var.get(), "light_ground")
                options = MapGenerationOptions(
                    seed=seed,
                    base_material=base_key,
                    water_percent=parse_percent(water_var, "Water percentage"),
                    water_blob_size=parse_int(water_blob_var, "Water cluster size", 1, 64),
                    forest_percent=parse_percent(forest_var, "Forest percentage"),
                    forest_blob_size=parse_int(forest_blob_var, "Forest cluster size", 1, 64),
                    minimum_forest_tiles_per_player=parse_int(
                        minimum_start_forest_var, "Minimum chop-ready trees per player", 0, 256
                    ),
                    starting_forest_distance=parse_int(
                        starting_forest_distance_var, "Starting forest distance", 5, 40
                    ),
                    mountain_percent=parse_percent(mountain_var, "Mountain percentage"),
                    mountain_blob_size=parse_int(mountain_blob_var, "Mountain cluster size", 1, 64),
                    dark_ground_percent=parse_percent(dark_var, "Dark-ground percentage"),
                    dark_ground_blob_size=parse_int(dark_blob_var, "Dark-ground cluster size", 1, 64),
                    player_count=player_count,
                    start_layout=layout_var.get(),
                    start_margin=parse_int(margin_var, "Start margin", 3, 64),
                    clear_radius=parse_int(clear_var, "Start clear radius", 2, 32),
                    connect_paths=paths_var.get(),
                    path_width=parse_int(path_width_var, "Path width", 1, 10),
                    race_mode=race_var.get(),
                    add_start_locations=starts_var.get(),
                    add_starting_halls=False,
                    starting_base_style=base_style_var.get(),
                    workers_per_player=parse_int(workers_var, "Workers per player", 0, 20),
                    starting_combat_units=parse_int(combat_units_var, "Combat units per player", 0, 20),
                    mines_per_player=parse_int(mines_player_var, "Gold mines per player", 0, 8),
                    neutral_mines=parse_int(neutral_mines_var, "Neutral gold mines", 0, 64),
                    gold_per_mine=parse_int(gold_mine_var, "Gold per mine", 0, 163837500),
                    mine_distance=parse_int(mine_distance_var, "Mine distance", 3, 40),
                    oil_patches=parse_int(oil_patches_var, "Global minimum oil patches", 0, 128),
                    oil_per_water_body=parse_int(oil_per_body_var, "Minimum oil per water body", 0, 8),
                    minimum_water_body_size=parse_int(minimum_water_body_var, "Minimum water-body tiles", 4, 4096),
                    oil_per_patch=parse_int(oil_amount_var, "Oil per patch", 0, 163837500),
                    oil_placement_mode=oil_mode_var.get(),
                    oil_min_shore_distance=parse_int(oil_shore_distance_var, "Minimum oil distance from shore", 0, 32),
                    oil_min_spacing=parse_int(oil_spacing_var, "Minimum oil spacing", 0, 64),
                    critters=parse_int(critters_var, "Critters", 0, 200),
                    resource_variance_percent=parse_int(resource_variance_var, "Mine/oil variance", 0, 100),
                    neutral_landmarks=parse_int(landmarks_var, "Neutral landmarks", 0, 64),
                    ruin_clusters=parse_int(ruin_clusters_var, "Destroyed-place clusters", 0, 64),
                    river_count=parse_int(river_count_var, "Meandering rivers", 0, 6),
                    river_width=parse_int(river_width_var, "River width", 1, 8),
                    river_meander=parse_int(river_meander_var, "River meander", 0, 100),
                    world_realism=parse_int(world_realism_var, "World realism", 0, 100),
                    biome_cohesion=parse_int(biome_cohesion_var, "Biome cohesion", 0, 100),
                    natural_clearings=parse_int(natural_clearings_var, "Natural forest clearings", 0, 24),
                    natural_tile_variants=natural_var.get(),
                    compact_shores=compact_shores_var.get(),
                    generation_style=generation_style_var.get(),
                    asymmetry_strength=parse_int(asymmetry_var, "Asymmetry strength", 0, 100),
                    terrain_roughness=parse_int(roughness_var, "Terrain roughness", 0, 100),
                    path_style=path_style_var.get(),
                    extra_path_loops=parse_int(path_loops_var, "Extra path loops", 0, 8),
                    guarantee_connected_starts=guarantee_connectivity_var.get(),
                    playable_bases=playable_bases_var.get(),
                    classic_battlefield=preset_var.get()=="Classic BNE Battlefield",
                    fairness_mode=fairness_var.get(),
                    quality_attempts=parse_int(quality_attempts_var, "Quality generation passes", 1, 12),
                )
                if options.gold_per_mine % RESOURCE_STEP or options.oil_per_patch % RESOURCE_STEP:
                    from dataclasses import replace
                    from .generator_randomize import snap_resource_amount
                    options = replace(options, gold_per_mine=snap_resource_amount(options.gold_per_mine),
                                      oil_per_patch=snap_resource_amount(options.oil_per_patch))
                    gold_mine_var.set(str(options.gold_per_mine))
                    oil_amount_var.set(str(options.oil_per_patch))

                gold_value = parse_int(starting_gold_var, "Starting gold", 0, 65535)
                lumber_value = parse_int(starting_lumber_var, "Starting lumber", 0, 65535)
                oil_value = parse_int(starting_oil_var, "Starting oil", 0, 65535)
                progress_var.set("Building terrain, shaping coherent biomes, carving natural clearings/rivers, balancing starts, and selecting the best quality pass…")
                dialog.update_idletasks()
                creating_new = target_var.get() == "Create a new generated map"
                if creating_new:
                    candidate = PUDFile.blank_from_template(
                        self.template, width, height, self._default_solid_tile(base_key, era),
                        description=description_var.get().strip() or "Generated PUD Studio map",
                    )
                    candidate.era = era
                    candidate.erax = None
                else:
                    candidate = self.pud.clone()
                    width, height = candidate.dimensions
                    candidate.description = description_var.get().strip() or candidate.description
                    candidate.era = era
                    candidate.erax = None

                try:
                    generation_atlas = self.game_asset_manager.load_tileset(era)
                except Exception:
                    generation_atlas = None

                def footprint(type_id: int) -> tuple[int, int]:
                    try:
                        return candidate.udta.get_pair("unit_size", type_id)
                    except Exception:
                        return (1, 1)

                existing_units = [] if replace_units_var.get() or creating_new else list(candidate.units)

                def movement(type_id: int) -> int:
                    try:
                        return candidate.udta.get("movement_type", type_id)
                    except Exception:
                        return 0

                generator = ProceduralMapGenerator(
                    width,
                    height,
                    options,
                    atlas=generation_atlas,
                    footprint_for=footprint,
                    existing_units=existing_units,
                    movement_for=movement,
                )
                result = run_generation(generator)
                if result is None:
                    progress_var.set("Generation cancelled. No map changes were made.")
                    return
                progress_bar.configure(value=options.quality_attempts)
                progress_var.set("Candidate ready. Review the map before applying.")
                if not confirm_preview(result, generation_atlas, width, height):
                    progress_var.set("Preview closed. No map changes were made.")
                    return
                candidate.terrain = result.terrain
                candidate.units = existing_units + list(result.units)

                # Build movement/region grids from the final emitted MTXM tiles,
                # not the pre-autotile material cells. Forest and mountain edge
                # matrices occupy the whole gameplay square even when only a
                # corner of the artwork contains trees or rock.
                sqm = []
                regm = []
                for tile_id in result.terrain:
                    sqm_value, regm_value = GameTileset.movement_values_for_tile(tile_id)
                    sqm.append(sqm_value)
                    regm.append(regm_value)
                candidate.set_grid_words("SQM ", sqm)
                candidate.set_grid_words("REGM", regm)

                owners = [3] * 16
                sides = [2] * 16
                ai = [0] * 16
                start_gold = [0] * 16
                start_lumber = [0] * 16
                start_oil = [0] * 16
                for player in range(player_count):
                    owners[player] = 5 if player < human_count else 4
                    sides[player] = result.races[player]
                    start_gold[player] = gold_value
                    start_lumber[player] = lumber_value
                    start_oil[player] = oil_value
                candidate.set_player_bytes("OWNR", owners)
                candidate.set_player_bytes("SIDE", sides)
                candidate.set_player_bytes("AIPL", ai)
                candidate.set_player_words("SGLD", start_gold)
                candidate.set_player_words("SLBR", start_lumber)
                candidate.set_player_words("SOIL", start_oil)

                self.push_undo()
                self.pud = candidate
                self.atlas = generation_atlas
                if creating_new:
                    self._document = _MapDocument()
                self._invalidate_smart_cache()
                self.mark_dirty()
                self.refresh_all()
                dialog.destroy()
                atlas_note = "real configured game tiles" if generation_atlas else "standard Warcraft II tile IDs"
                warning_text = "\n".join(f"• {item}" for item in result.warnings if not item.startswith("Quality pass"))
                selected_pass = result.selected_attempt + 1
                self.status_var.set(
                    f"Generated {width}×{height} map with seed {seed}: quality {result.quality_score:.1f}/100, "
                    f"asymmetry {result.asymmetry_percent:.1f}%, using {atlas_note}."
                )
                messagebox.showinfo(
                    "Map generated",
                    f"Generated a {width}×{height} map with seed {seed}.\n\n"
                    f"Style: {options.generation_style}\n"
                    f"Quality score: {result.quality_score:.1f}/100 (pass {selected_pass} of {options.quality_attempts})\n"
                    f"Measured asymmetry: {result.asymmetry_percent:.1f}%\n"
                    f"All starts connected: {'Yes' if result.counts.get('connected_starts') else 'No'}\n"
                    f"Players: {player_count}\n"
                    f"Gold mines: {result.counts['gold_mines']}\n"
                    f"Oil patches: {result.counts['oil_patches']}\n"
                    f"World-realism edits: {result.counts.get('realism_edits', 0)}\n"
                    f"Natural forest clearings: {result.counts.get('natural_clearings', 0)}\n"
                    f"River water tiles added: {result.counts.get('river_tiles', 0)}\n"
                    f"Deep-water oil patches: {result.counts.get('deep_water_oil_patches', 0)}\n"
                    f"Minimum actual oil distance from shore: {result.counts.get('minimum_oil_shore_distance', 0)} tiles\n"
                    f"Average oil distance from shore: {result.counts.get('average_oil_shore_distance', 0)} tiles\n"
                    f"Water bodies with oil: {result.counts.get('water_bodies_with_oil', 0)} / {result.counts.get('water_bodies', 0)}\n"
                    f"Landmarks: {result.counts.get('landmarks', 0)}\n"
                    f"Ruin pieces: {result.counts.get('ruins', 0)}\n"
                    f"Start locations: {result.counts['start_locations']}\n"
                    f"Total UNIT records added: {result.counts['units']}"
                    + (f"\n\nWarnings:\n{warning_text}" if warning_text else "")
                    + "\n\nUse Undo to restore the previous map.",
                )
            except Exception as exc:
                messagebox.showerror("Map generation failed", str(exc), parent=dialog)
                progress_var.set(f"Generation failed: {exc}")
            finally:
                if dialog.winfo_exists():
                    generate_button.configure(state="normal")

        cancel_button = ttk.Button(buttons, text="Cancel", command=close_generator)
        cancel_button.pack(side="right", padx=4)
        dialog.protocol("WM_DELETE_WINDOW", close_generator)
        generate_button = ttk.Button(buttons, text="Preview & Generate", style="Accent.TButton", command=generate)
        generate_button.pack(side="right", padx=4)
        apply_preset()
        dialog.wait_window()

    def push_undo(self):
        if not self.pud:
            return
        self.undo_stack.append((self._document, self.pud.to_bytes()))
        if len(self.undo_stack) > self.max_undo:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def undo(self):
        if not self.pud or not self.undo_stack:
            return
        self.redo_stack.append((self._document, self.pud.to_bytes()))
        self._restore_map_snapshot(self.undo_stack.pop())
        self.status_var.set("Undo")

    def redo(self):
        if not self.pud or not self.redo_stack:
            return
        self.undo_stack.append((self._document, self.pud.to_bytes()))
        self._restore_map_snapshot(self.redo_stack.pop())
        self.status_var.set("Redo")

    def _restore_map_snapshot(self, snapshot: tuple[_MapDocument, bytes]):
        previous_era = self.pud.effective_era if self.pud.get_chunk("ERA ") is not None else None
        self._document, raw = snapshot
        self.pud = PUDFile.from_bytes(raw, source_path=self._document.path)
        self.dirty = raw != self._document.clean_bytes
        self._invalidate_smart_cache()
        if self.pud.effective_era != previous_era:
            self.load_assets_for_current_map(show_errors=False)
        self.refresh_all()

    def mark_dirty(self):
        clean_bytes = self._document.clean_bytes
        self.dirty = clean_bytes is None or self.pud.to_bytes() != clean_bytes
        self._update_title()

    def _update_title(self):
        path = self._document.path
        name = path.name if path else "Untitled.pud"
        pending_metadata = self._metadata_form_values() != self._metadata_form_baseline
        marker = " *" if self.dirty or pending_metadata else ""
        self.title(f"{APP_TITLE} — {name}{marker}")

    # ------------------------------------------------------------------
    # Refresh all views
    # ------------------------------------------------------------------

    def refresh_all(self):
        if not self.pud:
            return
        self._clear_tile_locator()
        self._reset_terrain_selection()
        self._refresh_metadata_form()
        self.refresh_palette()
        self.refresh_units_tree(preserve_selection=False)
        self.refresh_map_render()
        if not self.unit_vars["type"].get():
            self.unit_vars["x"].set("0")
            self.unit_vars["y"].set("0")
            self.unit_vars["type"].set(f"0x00 — {self.unit_names.get(0, 'Footman')}")
            self.unit_vars["owner"].set(PLAYER_LABELS[0])
            self.unit_vars["data"].set("0x0000")
            self._unit_type_changed()
        self.refresh_udta_editor()
        self.refresh_ugrd_editor()
        self.refresh_players_tree()
        self.refresh_chunks_tree()
        self.refresh_validation()
        self.refresh_map_stats()
        self._refresh_object_inspector()
        self._update_title()

    def refresh_map_stats(self):
        if not self.pud:
            return
        width, height = self.pud.dimensions
        units = self.pud.units
        unique_tiles = len(set(self.pud.terrain))
        effective = self.pud.effective_era
        asset_text = self.atlas.description() if self.atlas else "not loaded"
        sqm = self.pud.grid_words("SQM ", default=1)
        total_cells = max(1, len(sqm))
        buildable_cells = sum(value == 0x0001 for value in sqm)
        water_cells = sum(value == 0x0040 for value in sqm)
        blocked_cells = sum(value in (0x0081, 0x008D) or (value & 0x0080 and value != 0x0082) for value in sqm)
        self.map_stats_var.set(
            f"Size: {width} × {height}\n"
            f"Description: {self.pud.description}\n"
            f"ERA / ERAX: {self.pud.era} / {self.pud.erax}\n"
            f"Effective tileset: {ERA_NAMES.get(effective, effective)}\n"
            f"Game graphics: {asset_text}\n"
            f"Object frames/files: {self.unit_asset_manager.file_count:,} (HD frames {self.unit_asset_manager.hd_frame_count:,})\n"
            f"Chunks: {len(self.pud.chunks)}\n"
            f"Units: {len(units)}\n"
            f"Buildable: {buildable_cells:,} ({buildable_cells * 100.0 / total_cells:.1f}%)\n"
            f"Water: {water_cells:,} ({water_cells * 100.0 / total_cells:.1f}%)\n"
            f"Blocked: {blocked_cells:,} ({blocked_cells * 100.0 / total_cells:.1f}%)\n"
            f"Unique tile IDs: {unique_tiles}\n"
            f"File bytes: {len(self.pud.to_bytes()):,}"
        )
        self._update_status_context()

    def refresh_palette(self):
        if not self.pud:
            return
        self.palette_tree.delete(*self.palette_tree.get_children())
        counts = Counter(self.pud.terrain)
        category_label = self.palette_category_var.get() if hasattr(self, "palette_category_var") else CATEGORY_LABELS["used"]
        category = self.palette_category_map.get(category_label, "used")

        if self.atlas:
            tile_ids = self.atlas.tiles_for_category(category, used=counts.keys())
        else:
            tile_ids = sorted(counts)

        for tile_id in tile_ids:
            if self.atlas:
                kind_key = self.atlas.tile_category(tile_id)
                kind = CATEGORY_LABELS.get(kind_key, kind_key)
            else:
                kind = "Map tile"
            self.palette_tree.insert(
                "",
                "end",
                iid=str(tile_id),
                values=(f"0x{tile_id:04X}", counts.get(tile_id, 0), kind),
            )

        iid = str(self.brush_tile)
        if self.palette_tree.exists(iid):
            self.palette_tree.selection_set(iid)
            self.palette_tree.see(iid)

    def _canvas_xscroll(self, first, last):
        self.map_hbar.set(first, last)
        self._schedule_viewport_refresh()

    def _canvas_yscroll(self, first, last):
        self.map_vbar.set(first, last)
        self._schedule_viewport_refresh()

    def _schedule_viewport_refresh(self, _event=None):
        if self._viewport_after_id is None:
            self._viewport_after_id = self.after_idle(self._refresh_viewport)

    def _refresh_viewport(self):
        self._viewport_after_id = None
        if self._navigation_dimensions() is None:
            return
        try:
            self._draw_viewport_image()
            self._draw_buildability_overlay()
            self._draw_terrain_paste_preview()
            self.canvas.tag_raise("tilelocator")
        except PUDFormatError as exc:
            self.status_var.set(f"Map render failed: {exc}")
        self._update_minimap_viewport()

    def _render_exact_minimap(self, include_objects: bool = True):
        """Render a minimap from the same decoded tiles and sprites as the map view."""
        if not self.pud or Image is None:
            return None
        map_w, map_h = self.pud.dimensions
        # Render above final minimap resolution so tile texture and small sprites
        # survive the final downsample. This remains modest even for 256x256 maps.
        tile_px = 8 if max(map_w, map_h) <= 128 else 4
        base = render_layer(self.pud, "Terrain", tile_px, self.atlas).convert("RGBA")
        if not include_objects:
            return base

        draw = ImageDraw.Draw(base, "RGBA") if ImageDraw is not None else None
        owner_outlines = (
            self.minimap_owner_outline_var.get()
            if hasattr(self, "minimap_owner_outline_var") else True
        )
        for unit in self.pud.units:
            fw, fh = self._object_footprint(unit.type_id)
            x0 = max(0, unit.x * tile_px)
            y0 = max(0, unit.y * tile_px)
            x1 = min(base.width, (unit.x + max(1, fw)) * tile_px)
            y1 = min(base.height, (unit.y + max(1, fh)) * tile_px)
            if x1 <= x0 or y1 <= y0:
                continue

            available_w = max(2, x1 - x0 - 1)
            available_h = max(2, y1 - y0 - 1)
            max_pixels = max(8, max(available_w, available_h))
            try:
                sprite = self.unit_asset_manager.image_for(unit.type_id, max_pixels, owner=unit.owner)
            except TypeError:  # compatibility with older/custom image providers
                sprite = self.unit_asset_manager.image_for(unit.type_id, max_pixels)
            if sprite is not None:
                shown = sprite.copy().convert("RGBA")
                shown.thumbnail((available_w, available_h), Image.Resampling.LANCZOS)
                px = max(0, min(base.width - shown.width, int((x0 + x1 - shown.width) / 2)))
                py = max(0, min(base.height - shown.height, int((y0 + y1 - shown.height) / 2)))
                # A one-pixel shadow keeps pale unit pixels visible over snow/coast.
                if shown.width > 2 and shown.height > 2:
                    shadow = Image.new("RGBA", shown.size, (0, 0, 0, 0))
                    shadow.putalpha(shown.getchannel("A").point(lambda a: min(130, a)))
                    base.alpha_composite(shadow, (min(base.width - shown.width, px + 1), min(base.height - shown.height, py + 1)))
                base.alpha_composite(shown, (px, py))
            elif draw is not None:
                color = player_color(unit.owner)
                radius = max(1, min(tile_px, max(x1 - x0, y1 - y0)) // 3)
                cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
                draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=color, outline="#101010")

            if draw is not None and owner_outlines:
                color = player_color(unit.owner)
                width = max(1, tile_px // 4)
                draw.rectangle((x0, y0, max(x0, x1 - 1), max(y0, y1 - 1)), outline=color, width=width)
            if draw is not None and unit.is_resource_node:
                cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
                r = max(1, tile_px // 3)
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline="#ffe46b", width=max(1, tile_px // 4))
        return base

    def _refresh_minimap(self):
        if not self.pud or not hasattr(self, "minimap_canvas") or Image is None:
            return
        mode = self.minimap_mode_var.get() if hasattr(self, "minimap_mode_var") else "Exact Tiles + Sprites"
        try:
            if mode == "Buildability Heat Map":
                base = render_layer(self.pud, "Buildability", 2, self.atlas).convert("RGBA")
                resample = Image.Resampling.NEAREST
            else:
                base = self._render_exact_minimap(include_objects=mode == "Exact Tiles + Sprites")
                resample = Image.Resampling.LANCZOS
        except Exception:
            return
        if base is None:
            return

        canvas_w = max(80, self.minimap_canvas.winfo_width() or 292)
        canvas_h = max(80, self.minimap_canvas.winfo_height() or 230)
        scale = min(canvas_w / max(1, base.width), canvas_h / max(1, base.height))
        shown_w = max(1, round(base.width * scale))
        shown_h = max(1, round(base.height * scale))
        shown = base.resize((shown_w, shown_h), resample)
        offset_x = (canvas_w - shown_w) // 2
        offset_y = (canvas_h - shown_h) // 2
        self.minimap_photo = ImageTk.PhotoImage(shown)
        self.minimap_canvas.delete("all")
        self.minimap_canvas.create_image(
            offset_x, offset_y, anchor="nw", image=self.minimap_photo, tags=("minimapimage",)
        )
        self._minimap_geometry = (offset_x, offset_y, shown_w, shown_h)
        self._update_minimap_viewport()

    def _update_minimap_viewport(self):
        if not self.pud or not hasattr(self, "minimap_canvas") or not self._minimap_geometry:
            return
        try:
            x_first, x_last = self.canvas.xview()
            y_first, y_last = self.canvas.yview()
        except tk.TclError:
            return
        offset_x, offset_y, shown_w, shown_h = self._minimap_geometry
        self.minimap_canvas.delete("minimapviewport")
        self.minimap_canvas.create_rectangle(
            offset_x + x_first * shown_w,
            offset_y + y_first * shown_h,
            offset_x + x_last * shown_w,
            offset_y + y_last * shown_h,
            outline="#ffffff", width=2, fill="", tags=("minimapviewport",),
        )
        self.minimap_canvas.tag_raise("minimapviewport")

    def _minimap_pan(self, event):
        if not self.pud or not self._minimap_geometry:
            return "break"
        offset_x, offset_y, shown_w, shown_h = self._minimap_geometry
        fx = max(0.0, min(1.0, (event.x - offset_x) / max(1, shown_w)))
        fy = max(0.0, min(1.0, (event.y - offset_y) / max(1, shown_h)))
        x_first, x_last = self.canvas.xview()
        y_first, y_last = self.canvas.yview()
        x_span = max(0.0, min(1.0, x_last - x_first))
        y_span = max(0.0, min(1.0, y_last - y_first))
        self.canvas.xview_moveto(max(0.0, min(1.0 - x_span, fx - x_span / 2.0)))
        self.canvas.yview_moveto(max(0.0, min(1.0 - y_span, fy - y_span / 2.0)))
        self._update_minimap_viewport()
        return "break"

    def refresh_map_render(self, view: tuple[float, float] | None = None):
        if self._render_after_id is not None:
            try:
                self.after_cancel(self._render_after_id)
            except Exception:
                pass
            self._render_after_id = None
        if not self.pud:
            return
        if view is None:
            view = self.canvas.xview()[0], self.canvas.yview()[0]
        self.layer = self.layer_combo.get() or "Terrain"
        self.grid_enabled = self.grid_var.get()
        self.units_enabled = self.units_var.get()

        dimensions = self._navigation_dimensions()
        self.canvas.delete("all")
        self._rendered_tile_bounds = None
        if dimensions is None:
            self.canvas.configure(scrollregion=(0, 0, 0, 0))
            self.minimap_canvas.delete("all")
            self._minimap_geometry = None
            self.status_context_var.set("")
            self.status_var.set("Map rendering requires valid dimensions. Run Validation for details.")
            return
        width, height = dimensions
        self.canvas.configure(scrollregion=(0, 0, width * self.tile_pixels, height * self.tile_pixels))
        self.canvas.xview_moveto(view[0])
        self.canvas.yview_moveto(view[1])
        self._draw_viewport_image()
        self.draw_grid()
        self._draw_buildability_overlay()
        self.draw_units()
        self._draw_terrain_selection()
        self._draw_terrain_paste_preview()
        self._draw_tile_locator()
        self._refresh_minimap()
        self._update_status_context()

    def _draw_viewport_image(self):
        if not self.pud:
            return
        width, height = self.pud.dimensions
        pixels = self.tile_pixels
        left = max(0, int(self.canvas.canvasx(0) // pixels))
        top = max(0, int(self.canvas.canvasy(0) // pixels))
        right = min(width, int(self.canvas.canvasx(self.canvas.winfo_width()) // pixels) + 1)
        bottom = min(height, int(self.canvas.canvasy(self.canvas.winfo_height()) // pixels) + 1)
        if left >= right or top >= bottom:
            return
        if self._rendered_tile_bounds is not None:
            old_left, old_top, old_right, old_bottom = self._rendered_tile_bounds
            if old_left <= left and old_top <= top and right <= old_right and bottom <= old_bottom:
                return

        # Keep a small tile margin so short scrolls reuse the current image.
        padx = max(1, min(12, (right - left) // 4))
        pady = max(1, min(12, (bottom - top) // 4))
        bounds = max(0, left - padx), max(0, top - pady), min(width, right + padx), min(height, bottom + pady)
        try:
            image = render_layer(self.pud, self.layer, pixels, self.atlas, tile_bounds=bounds)
            photo = ImageTk.PhotoImage(image)
        except Exception as exc:
            self.status_var.set(f"Map render failed: {exc}")
            return
        self.canvas.delete("mapimage")
        item = self.canvas.create_image(bounds[0] * pixels, bounds[1] * pixels, anchor="nw", image=photo, tags=("mapimage",))
        self.canvas.tag_lower(item)
        self.photo = photo
        self._rendered_tile_bounds = bounds

    def draw_grid(self):
        self.canvas.delete("grid")
        if not self.grid_enabled:
            return
        dimensions = self._navigation_dimensions()
        if dimensions is None:
            return
        width, height = dimensions
        color = "#ffffff" if self.tile_pixels >= 16 else "#b0b0b0"
        for x in range(width + 1):
            px = x * self.tile_pixels
            self.canvas.create_line(px, 0, px, height * self.tile_pixels, fill=color, stipple="gray50", tags=("grid",))
        for y in range(height + 1):
            py = y * self.tile_pixels
            self.canvas.create_line(0, py, width * self.tile_pixels, py, fill=color, stipple="gray50", tags=("grid",))
        self.canvas.tag_raise("grid")

    def draw_units(self):
        self.canvas.delete("units")
        self.unit_canvas_photos = []
        if not self.units_enabled or not self.pud:
            self._draw_selection_overlays()
            self._refresh_object_inspector()
            return
        for index, unit in enumerate(self.pud.units):
            footprint_w, footprint_h = self._object_footprint(unit.type_id)
            x0 = unit.x * self.tile_pixels
            y0 = unit.y * self.tile_pixels
            x1 = (unit.x + footprint_w) * self.tile_pixels
            y1 = (unit.y + footprint_h) * self.tile_pixels
            color = player_color(unit.owner)
            selected = index in self.selected_unit_indices or index == self.selected_unit_index
            self.canvas.create_rectangle(
                x0 + 1, y0 + 1, x1 - 1, y1 - 1,
                outline="#ffffff" if selected else color,
                width=3 if selected else max(1, min(3, self.tile_pixels // 8)),
                dash=() if selected else (4, 2),
                tags=("units", f"unit_{index}"),
            )

            max_pixels = max(8, min(256, max(footprint_w, footprint_h) * self.tile_pixels - 2))
            sprite = self.unit_asset_manager.image_for(unit.type_id, max_pixels, owner=unit.owner)
            if sprite is not None:
                available_w = max(1, x1 - x0 - 4)
                available_h = max(1, y1 - y0 - 4)
                shown = sprite.copy()
                if shown.width > available_w or shown.height > available_h:
                    shown.thumbnail((available_w, available_h), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(shown)
                self.unit_canvas_photos.append(photo)
                self.canvas.create_image(
                    (x0 + x1) / 2, (y0 + y1) / 2,
                    image=photo, anchor="center",
                    tags=("units", f"unit_{index}"),
                )
            else:
                marker = max(5, min(self.tile_pixels, 18))
                self.canvas.create_oval(
                    x0 + 2, y0 + 2, x0 + marker, y0 + marker,
                    fill=color, outline="#ffffff" if selected else "#000000",
                    width=2 if selected else 1,
                    tags=("units", f"unit_{index}"),
                )
                if self.tile_pixels >= 16:
                    self.canvas.create_text(
                        x0 + marker / 2, y0 + marker / 2,
                        text=f"{unit.type_id:02X}", fill="#000000",
                        font=("TkDefaultFont", max(6, int(marker / 2.5)), "bold"),
                        tags=("units", f"unit_{index}"),
                    )
            if unit.is_resource_node and self.tile_pixels >= 16:
                self.canvas.create_text(
                    (x0 + x1) / 2, y1 - 2,
                    text=f"{unit.resource_amount:,}", anchor="s",
                    fill="#ffe46b",
                    font=("TkDefaultFont", max(7, self.tile_pixels // 4), "bold"),
                    tags=("units", f"unit_{index}"),
                )
        self.canvas.tag_raise("units")
        self._draw_selection_overlays()
        self._refresh_object_inspector()

    def _update_status_context(self):
        if not self.pud:
            self.status_context_var.set("")
            return
        width, height = self.pud.dimensions
        layer = self.layer_combo.get() if hasattr(self, "layer_combo") else self.layer
        self.status_context_var.set(f"{width}×{height}  •  {self.zoom_combo.get()}  •  {layer}  •  {len(self.pud.units)} objects")

    @staticmethod
    def _sqm_class(value: int) -> tuple[str, str]:
        value = int(value) & 0xFFFF
        if value == 0x0001:
            return "Buildable + walkable", "#35d06f"
        if value == 0x0040:
            return "Water", "#4b8dff"
        if value == 0x0082:
            return "Shore / transition", "#4cc7d8"
        if value in (0x0081, 0x008D):
            return "Blocked", "#ef5b5b"
        if value & 0x0080:
            return "Restricted / blocked", "#ef9a51"
        return f"SQM 0x{value:04X}", "#b9c2cc"

    def _overlay_toggle_changed(self):
        self._draw_buildability_overlay()
        self._draw_selection_overlays()
        if not self.brush_preview_enabled_var.get():
            self._clear_brush_preview()

    def _draw_buildability_overlay(self):
        if not hasattr(self, "canvas"):
            return
        self.canvas.delete("buildabilityoverlay")
        if not self.pud or not self.buildability_overlay_var.get():
            return
        width, height = self.pud.dimensions
        sqm = self.pud.grid_words("SQM ", default=1)
        try:
            left = max(0, int(self.canvas.canvasx(0) // self.tile_pixels) - 1)
            top = max(0, int(self.canvas.canvasy(0) // self.tile_pixels) - 1)
            right = min(width - 1, int(self.canvas.canvasx(max(1, self.canvas.winfo_width())) // self.tile_pixels) + 1)
            bottom = min(height - 1, int(self.canvas.canvasy(max(1, self.canvas.winfo_height())) // self.tile_pixels) + 1)
        except Exception:
            left, top, right, bottom = 0, 0, width - 1, height - 1
        for y in range(top, bottom + 1):
            row = y * width
            for x in range(left, right + 1):
                _label, color = self._sqm_class(sqm[row + x])
                self.canvas.create_rectangle(
                    x * self.tile_pixels, y * self.tile_pixels,
                    (x + 1) * self.tile_pixels, (y + 1) * self.tile_pixels,
                    fill=color, outline="", stipple="gray50", tags=("buildabilityoverlay",),
                )
        if self.canvas.find_withtag("mapimage"):
            self.canvas.tag_raise("buildabilityoverlay", "mapimage")
        if self.canvas.find_withtag("grid"):
            self.canvas.tag_raise("grid")
        if self.canvas.find_withtag("units"):
            self.canvas.tag_raise("units")
        if self.canvas.find_withtag("selectionfx"):
            self.canvas.tag_raise("selectionfx")

    def _draw_range_circle(self, cx: float, cy: float, radius_tiles: int, color: str, dash, label: str, primary: bool):
        if radius_tiles <= 0:
            return
        radius = radius_tiles * self.tile_pixels
        self.canvas.create_oval(
            cx - radius, cy - radius, cx + radius, cy + radius,
            outline=color, width=2, dash=dash, tags=("selectionfx",),
        )
        if primary and self.tile_pixels >= 8:
            self.canvas.create_text(
                cx + radius + 4, cy, text=f"{label} {radius_tiles}", anchor="w",
                fill=color, font=("TkDefaultFont", 8, "bold"), tags=("selectionfx",),
            )

    def _draw_selection_overlays(self):
        if not hasattr(self, "canvas"):
            return
        self.canvas.delete("selectionfx")
        if not self.pud or not self.selected_unit_indices:
            return
        try:
            udta = self.pud.udta
        except Exception:
            return
        for index in sorted(self.selected_unit_indices):
            if not 0 <= index < len(self.pud.units):
                continue
            unit = self.pud.units[index]
            fw, fh = self._object_footprint(unit.type_id)
            cx = (unit.x + fw / 2.0) * self.tile_pixels
            cy = (unit.y + fh / 2.0) * self.tile_pixels
            primary = index == self.selected_unit_index
            try:
                flags = udta.get("flags", unit.type_id)
                attack = udta.get("attack_range", unit.type_id) if flags & (1 << 19) else 0
                sight = udta.get("sight_range", unit.type_id)
                human_ai = udta.get("player_ai_range", unit.type_id)
                computer_ai = udta.get("computer_ai_range", unit.type_id)
            except Exception:
                continue
            if self.sight_range_var.get():
                self._draw_range_circle(cx, cy, sight, "#62d5ff", (7, 4), "Sight", primary)
            if self.attack_range_var.get():
                self._draw_range_circle(cx, cy, attack, "#ff6464", (), "Attack", primary)
            if self.ai_range_var.get():
                self._draw_range_circle(cx, cy, human_ai, "#d98cff", (3, 3), "Human AI", primary)
                if computer_ai != human_ai:
                    self._draw_range_circle(cx, cy, computer_ai, "#ffb35e", (2, 5), "Computer AI", primary)
        self.canvas.tag_raise("selectionfx")

    def _clear_brush_preview(self):
        if hasattr(self, "canvas"):
            self.canvas.delete("brushpreview")

    def _draw_terrain_brush_preview(self, x: int, y: int):
        self._clear_brush_preview()
        if not self.pud or self.edit_mode_var.get() != "Terrain" or not self.brush_preview_enabled_var.get():
            return
        if self.tool_var.get() not in {"Brush", "Rectangle", "Fill"}:
            return
        radius = max(0, (self._brush_size() - 1) // 2)
        material = self._selected_material() if self.placement_mode_var.get() != "Raw Tile" else "raw"
        color = {
            "light_ground": "#54e47b", "dark_ground": "#c49a4b", "forest": "#42c967",
            "mountains": "#d7c7ad", "light_water": "#57a3ff", "dark_water": "#3472dd",
            "human_wall": "#d8d8d8", "orc_wall": "#d88a5f", "raw": "#f4e45e",
        }.get(material, "#f4e45e")
        width, height = self.pud.dimensions
        left, right = max(0, x - radius), min(width - 1, x + radius)
        top, bottom = max(0, y - radius), min(height - 1, y + radius)
        self.canvas.create_rectangle(
            left * self.tile_pixels, top * self.tile_pixels,
            (right + 1) * self.tile_pixels, (bottom + 1) * self.tile_pixels,
            outline=color, width=2, dash=(5, 2), tags=("brushpreview",),
        )
        if self.tile_pixels >= 16 and self.tool_var.get() == "Brush":
            for yy in range(top, bottom + 1):
                for xx in range(left, right + 1):
                    self.canvas.create_rectangle(
                        xx * self.tile_pixels + 1, yy * self.tile_pixels + 1,
                        (xx + 1) * self.tile_pixels - 1, (yy + 1) * self.tile_pixels - 1,
                        outline=color, width=1, tags=("brushpreview",),
                    )
        self.canvas.tag_raise("brushpreview")

    def _schedule_map_render(self, delay: int | None = None):
        # Painting used to perform a complete terrain + object + minimap render
        # on every OS mouse-motion event. Coalescing those events keeps the UI
        # responsive while preserving a final exact render at mouse-up.
        delay = self._paint_render_delay_ms if delay is None else max(1, int(delay))
        if self._render_after_id is not None:
            try:
                self.after_cancel(self._render_after_id)
            except Exception:
                pass
        self._render_after_id = self.after(delay, self._run_scheduled_render)

    def _run_scheduled_render(self):
        self._render_after_id = None
        self.refresh_map_render()

    def _flush_scheduled_render(self):
        pending = self._render_after_id is not None
        if self._render_after_id is not None:
            try:
                self.after_cancel(self._render_after_id)
            except Exception:
                pass
            self._render_after_id = None
        if pending:
            self.refresh_map_render()

    def _tile_at_canvas(self, canvas_x: int, canvas_y: int, *, clamp: bool = False) -> tuple[int, int] | None:
        dimensions = self._navigation_dimensions()
        if dimensions is None:
            return None
        x = int(self.canvas.canvasx(canvas_x) // self.tile_pixels)
        y = int(self.canvas.canvasy(canvas_y) // self.tile_pixels)
        width, height = dimensions
        if clamp:
            return max(0, min(x, width - 1)), max(0, min(y, height - 1))
        if 0 <= x < width and 0 <= y < height:
            return x, y
        return None

    def _tile_from_event(self, event) -> tuple[int, int] | None:
        return self._tile_at_canvas(event.x, event.y)

    def _set_edit_mode(self, mode: str):
        if not hasattr(self, "edit_mode_var"):
            return "break"
        self.edit_mode_var.set("Objects" if mode == "Objects" else "Terrain")
        self._edit_mode_changed()
        return "break"

    def _edit_mode_changed(self):
        """Apply the explicit terrain/object editing lock to tools and gestures."""
        previous_tool = self.tool
        mode = self.edit_mode_var.get() if hasattr(self, "edit_mode_var") else "Terrain"
        allowed = TERRAIN_TOOLS if mode == "Terrain" else OBJECT_TOOLS
        current = self.tool_var.get() if hasattr(self, "tool_var") else "Brush"
        if current not in allowed:
            current = "Brush" if mode == "Terrain" else "Select / Drag Objects"
            self.tool_var.set(current)
        self.tool = current

        if mode == "Objects" and hasattr(self, "units_var"):
            if not self.units_var.get():
                self.units_var.set(True)
            self.units_enabled = True
            if hasattr(self, "canvas"):
                self.draw_units()

        if hasattr(self, "left_mode_notebook"):
            desired_tab = 0 if mode == "Terrain" else 1
            try:
                if self.left_mode_notebook.index(self.left_mode_notebook.select()) != desired_tab:
                    self.left_mode_notebook.select(desired_tab)
            except tk.TclError:
                pass

        for name, button in getattr(self, "tool_buttons", {}).items():
            if name in allowed:
                button.state(["!disabled"])
            else:
                button.state(["disabled"])

        if hasattr(self, "canvas"):
            self.canvas.delete("placementpreview")
            self.canvas.delete("objectdragpreview")
            self.canvas.delete("objectmarquee")
            self.canvas.configure(cursor="crosshair" if mode == "Terrain" else "arrow")
        self.rectangle_start = None
        self._finish_brush_stroke()
        if getattr(self, "rectangle_preview", None):
            self.canvas.delete(self.rectangle_preview)
            self.rectangle_preview = None
        if hasattr(self, "status_var"):
            self.status_var.set(
                f"{mode} editing mode active — {current}."
                + (" Empty-map drags create a selection box; terrain is locked." if mode == "Objects" else "")
            )
        self._terrain_select_start = None
        self._terrain_paste_pointer = None
        self._sync_terrain_region_buttons()
        self._draw_terrain_selection()
        self._draw_terrain_paste_preview()
        if previous_tool == "Paste Region" and current != "Paste Region":
            self.canvas_hud_var.set("Hover the map for live terrain/gameplay details")
        if current == "Select Region":
            self.status_var.set("Drag on the map to select a terrain region.")

    def _sync_terrain_region_buttons(self):
        can_copy = self.tool_var.get() == "Select Region" and self.terrain_selection is not None
        self.copy_region_button.state(["!disabled" if can_copy else "disabled"])
        self.paste_region_button.state(["!disabled" if self.terrain_clipboard is not None else "disabled"])

    def _reset_terrain_selection(self):
        self.terrain_selection = None
        self._terrain_select_start = None
        self._terrain_paste_pointer = None
        if self.tool_var.get() == "Paste Region":
            self.tool_var.set("Select Region")
            self._tool_changed()
        self._sync_terrain_region_buttons()

    def _update_terrain_selection(self, tile: tuple[int, int]):
        x, y = self._terrain_select_start
        left, right = sorted((x, tile[0]))
        top, bottom = sorted((y, tile[1]))
        self.terrain_selection = left, top, right + 1, bottom + 1
        self._draw_terrain_selection()
        self.status_var.set(f"Selected {right - left + 1}×{bottom - top + 1} tiles. Copy with Ctrl+C.")

    def _draw_terrain_selection(self):
        self.canvas.delete("terrainselection")
        if self.tool_var.get() != "Select Region" or self.terrain_selection is None:
            return
        coordinates = (edge * self.tile_pixels for edge in self.terrain_selection)
        self.canvas.create_rectangle(
            *coordinates, outline="#67bdff", width=2, dash=(5, 3), tags=("terrainselection",),
        )

    def copy_terrain_region(self):
        if not self.pud or self.terrain_selection is None:
            self.status_var.set("Select a terrain region before copying.")
            return
        try:
            region = TerrainRegion.copy_from(self.pud, self.terrain_selection)
        except ValueError as exc:
            self.status_var.set(f"Cannot copy region. {exc}")
            return
        self.terrain_clipboard = region
        self._sync_terrain_region_buttons()
        self.canvas.focus_set()
        self.status_var.set(f"Copied {region.width}×{region.height} terrain tiles. Use Paste or Ctrl+V to place them.")

    def start_terrain_paste(self):
        region = self.terrain_clipboard
        if not region or not self.pud:
            self.status_var.set("Copy a terrain region before pasting.")
            return
        issue = region.paste_issue(self.pud, 0, 0)
        if issue:
            self.status_var.set(f"Cannot paste region. {issue}")
            return
        self.tool_var.set("Paste Region")
        self._tool_changed()
        self.canvas.focus_set()
        self._terrain_paste_pointer = (
            self.canvas.winfo_pointerx() - self.canvas.winfo_rootx(),
            self.canvas.winfo_pointery() - self.canvas.winfo_rooty(),
        )
        self._draw_terrain_paste_preview()
        self.status_var.set(f"Click to paste {region.width}×{region.height} tiles. Press Esc to finish.")

    def _draw_terrain_paste_preview(self, *, show_status: bool = False):
        self.canvas.delete("terrainpastepreview")
        region = self.terrain_clipboard
        if self.tool_var.get() != "Paste Region" or not region or not self.pud:
            return
        tile = None
        if self._terrain_paste_pointer is not None:
            px, py = self._terrain_paste_pointer
            if 0 <= px < self.canvas.winfo_width() and 0 <= py < self.canvas.winfo_height():
                tile = self._tile_at_canvas(px, py)
        if tile is None:
            self.canvas_hud_var.set(f"Paste {region.width}×{region.height} tiles. Point at the map to preview.")
            return
        x, y = tile
        issue = region.paste_issue(self.pud, x, y)
        coordinates = (edge * self.tile_pixels for edge in (x, y, x + region.width, y + region.height))
        self.canvas.create_rectangle(
            *coordinates, outline="#ff858a" if issue else "#87e2ad", width=2,
            dash=(5, 3), tags=("terrainpastepreview",),
        )
        self.canvas_hud_var.set(f"Paste {region.width}×{region.height} tiles at ({x}, {y}). Esc to finish.")
        if show_status:
            self.status_var.set(issue or "Click to paste the terrain region.")

    def _paste_terrain_region(self, x: int, y: int):
        if not self.terrain_clipboard or not self.pud:
            return
        try:
            updates = self.terrain_clipboard.paste_updates(self.pud, x, y)
        except ValueError as exc:
            self.status_var.set(f"Cannot paste region. {exc}")
            return
        if not updates:
            self.status_var.set("This location already matches the copied region.")
            return
        self.push_undo()
        for tag, data in updates.items():
            self.pud.set_chunk(tag, data)
        self._invalidate_smart_cache()
        self.mark_dirty()
        self.refresh_palette()
        self.refresh_map_render()
        self.refresh_map_stats()
        self.refresh_chunks_tree()
        self.refresh_validation()
        self.status_var.set(f"Pasted terrain at ({x}, {y}). Click another tile to repeat or press Esc to finish.")

    def _cancel_terrain_region(self, _event=None):
        if self.notebook.select() != str(self.map_tab):
            return
        tool = self.tool_var.get()
        if tool == "Paste Region":
            self.tool_var.set("Select Region")
            self._tool_changed()
            return "break"
        if tool == "Select Region":
            self._reset_terrain_selection()
            self._draw_terrain_selection()
            self.status_var.set("Drag on the map to select a terrain region.")
            return "break"

    def _enter_object_edit_mode(self):
        """Explicitly switch to object editing and clear terrain-paint state."""
        self.edit_mode_var.set("Objects")
        self.tool_var.set("Select / Drag Objects")
        self._edit_mode_changed()

    def _capture_object_grid_state(self):
        if not self.pud:
            self._object_grid_snapshot = None
            return
        self._object_grid_snapshot = {}
        for tag in ("MTXM", "SQM ", "REGM", "OILM"):
            chunk = self.pud.get_chunk(tag)
            self._object_grid_snapshot[tag] = bytes(chunk.data) if chunk is not None else None
        self._object_gesture_undo_depth = len(self.undo_stack)
        self._object_gesture_dirty = self.dirty

    def _restore_object_grid_state(self) -> bool:
        """Restore map grids if another binding accidentally touched them.

        Object selection, moving, copying, pasting, and deleting are forbidden
        from changing terrain or pathing. This is a final hard guard in addition
        to routing the mouse exclusively through the object handlers.
        """
        if not self.pud or self._object_grid_snapshot is None:
            return False
        changed = False
        for tag, original in self._object_grid_snapshot.items():
            current_chunk = self.pud.get_chunk(tag)
            current = bytes(current_chunk.data) if current_chunk is not None else None
            if current == original:
                continue
            changed = True
            if original is None:
                for index in reversed(self.pud.chunk_indices(tag)):
                    self.pud.remove_chunk_at(index)
            else:
                self.pud.set_chunk(tag, original)
        if changed:
            del self.undo_stack[self._object_gesture_undo_depth:]
            self.dirty = self._object_gesture_dirty
            self._invalidate_smart_cache()
            self.refresh_palette()
            self.refresh_map_render()
        return changed

    def _canvas_left_down(self, event):
        if self._canvas_panning:
            return "break"
        self._finish_brush_stroke()
        tile = self._tile_from_event(event)
        if not tile or not self.pud:
            return "break"

        mode = self.edit_mode_var.get()
        tool = self.tool_var.get()

        if mode == "Terrain":
            if tool not in TERRAIN_TOOLS:
                tool = "Brush"
                self.tool_var.set(tool)
                self._tool_changed()
            self.rectangle_start = tile if tool == "Rectangle" else None
            if tool == "Brush":
                self.push_undo()
                self._brush_stroke_map = self.pud
                self._extend_brush_stroke(event)
            elif tool == "Fill":
                self.push_undo()
                self._apply_fill(*tile)
                self.mark_dirty()
                self.refresh_palette()
                self.refresh_map_render()
            elif tool == "Picker":
                self._pick_tile(*tile)
            elif tool == "Rectangle":
                self._show_rectangle_preview(tile, tile)
            elif tool == "Select Region":
                self.canvas.focus_set()
                self._terrain_select_start = tile
                self._update_terrain_selection(tile)
            elif tool == "Paste Region":
                self.canvas.focus_set()
                self._terrain_paste_pointer = event.x, event.y
                self._draw_terrain_paste_preview()
                self._paste_terrain_region(*tile)
            return "break"

        # Object mode is a hard lock: no terrain tool is dispatched even when
        # the initial click lands on empty ground before the pointer reaches an
        # object. Empty-ground drags become marquee selections.
        if tool not in OBJECT_TOOLS:
            tool = "Select / Drag Objects"
            self.tool_var.set(tool)
            self._tool_changed()
        self.rectangle_start = None

        if tool == "Place Object":
            self._place_object_at(*tile)
            return "break"
        if tool == "Delete Object":
            hit = self._unit_at_tile(*tile)
            if hit is not None:
                self._select_unit_index(hit)
                self.delete_unit()
            return "break"

        self._capture_object_grid_state()
        hit = self._unit_at_tile(*tile)
        self.canvas.delete("objectdragpreview")
        self.canvas.delete("objectmarquee")
        self._object_drag_candidates = {}
        self._object_drag_issue = None
        if hit is not None:
            if hit not in self.selected_unit_indices:
                self._select_unit_index(hit)
            self.moving_unit_index = hit
            self._object_drag_start_tile = tile
            self._object_drag_origins = {
                index: (self.pud.units[index].x, self.pud.units[index].y)
                for index in sorted(self.selected_unit_indices)
                if 0 <= index < len(self.pud.units)
            }
            self.status_var.set(
                f"Dragging {len(self._object_drag_origins)} selected object(s). Release to place; terrain is locked."
            )
        else:
            self.moving_unit_index = None
            self._object_drag_start_tile = None
            self._object_drag_origins = {}
            self._object_marquee_start = tile
            self.status_var.set("Object mode: drag a box around units/buildings. Terrain is locked.")
        return "break"

    def _canvas_left_drag(self, event):
        mode = self.edit_mode_var.get()
        tool = self.tool_var.get()
        if mode == "Terrain" and tool == "Brush":
            self._extend_brush_stroke(event)
            return "break"
        if mode == "Terrain" and tool == "Select Region":
            tile = self._tile_at_canvas(event.x, event.y, clamp=True)
            if tile is not None and self._terrain_select_start is not None:
                self._update_terrain_selection(tile)
            return "break"

        tile = self._tile_from_event(event)
        if not tile or not self.pud:
            return "break"

        if mode == "Terrain":
            if tool == "Rectangle" and self.rectangle_start:
                self._show_rectangle_preview(self.rectangle_start, tile)
            return "break"

        if tool != "Select / Drag Objects":
            return "break"
        if self.moving_unit_index is not None and self._object_drag_start_tile and self._object_drag_origins:
            dx = tile[0] - self._object_drag_start_tile[0]
            dy = tile[1] - self._object_drag_start_tile[1]
            self._object_drag_candidates = {}
            for index, (origin_x, origin_y) in self._object_drag_origins.items():
                original = self.pud.units[index]
                self._object_drag_candidates[index] = UnitRecord(
                    origin_x + dx, origin_y + dy, original.type_id, original.owner, original.data
                )
            self._object_drag_issue = self._group_placement_issue(self._object_drag_candidates)
            self._draw_object_drag_preview(self._object_drag_candidates, self._object_drag_issue)
        elif self._object_marquee_start is not None:
            x1, y1 = self._object_marquee_start
            x2, y2 = tile
            self.canvas.delete("objectmarquee")
            self.canvas.create_rectangle(
                min(x1, x2) * self.tile_pixels, min(y1, y2) * self.tile_pixels,
                (max(x1, x2) + 1) * self.tile_pixels, (max(y1, y2) + 1) * self.tile_pixels,
                outline="#63b8ff", width=2, dash=(5, 3), fill="", tags=("objectmarquee",),
            )
        return "break"

    def _canvas_left_up(self, event):
        mode = self.edit_mode_var.get()
        tool = self.tool_var.get()
        if mode == "Terrain" and tool == "Select Region":
            tile = self._tile_at_canvas(event.x, event.y, clamp=True)
            if tile is not None and self._terrain_select_start is not None:
                self._update_terrain_selection(tile)
            self._terrain_select_start = None
            self._sync_terrain_region_buttons()
            return "break"

        tile = self._tile_from_event(event)

        if mode == "Objects":
            restored_grid = self._restore_object_grid_state()
            if self.pud and tool == "Select / Drag Objects":
                if self.moving_unit_index is not None and self._object_drag_candidates:
                    if self._object_drag_issue:
                        self.status_var.set(self._object_drag_issue)
                    else:
                        self._commit_group_move(self._object_drag_candidates)
                elif self._object_marquee_start is not None and tile is not None:
                    x1, y1 = self._object_marquee_start
                    x2, y2 = tile
                    left, right = sorted((x1, x2))
                    top, bottom = sorted((y1, y2))
                    selected = []
                    selection_rect = (left, top, right - left + 1, bottom - top + 1)
                    for index, unit in enumerate(self.pud.units):
                        fw, fh = self._object_footprint(unit.type_id)
                        if self._rectangles_overlap(selection_rect, (unit.x, unit.y, fw, fh)):
                            selected.append(index)
                    self._select_unit_indices(selected)
                    self.status_var.set(f"Selected {len(selected)} object(s) with the drag box. Terrain remained locked.")
            self.canvas.delete("objectdragpreview")
            self.canvas.delete("objectmarquee")
            self.moving_unit_index = None
            self._object_drag_start_tile = None
            self._object_drag_origins = {}
            self._object_drag_candidates = {}
            self._object_drag_issue = None
            self._object_marquee_start = None
            self._object_grid_snapshot = None
            self.rectangle_start = None
            if restored_grid:
                self.status_var.set("Object edit completed; an attempted terrain/pathing change was blocked and restored.")
            return "break"

        if mode == "Terrain" and tool == "Brush":
            self._extend_brush_stroke(event)
            self._finish_brush_stroke()

        if tool == "Rectangle" and self.rectangle_start and tile and self.pud:
            self.push_undo()
            x1, y1 = self.rectangle_start
            x2, y2 = tile
            self._apply_rectangle(x1, y1, x2, y2)
            self.mark_dirty()
            self.refresh_palette()
            self.refresh_map_render()

        self.rectangle_start = None
        if self.rectangle_preview:
            self.canvas.delete(self.rectangle_preview)
            self.rectangle_preview = None
        return "break"

    def _canvas_right_click(self, event):
        if self.edit_mode_var.get() == "Terrain" and self.tool_var.get() in {"Select Region", "Paste Region"}:
            return self._cancel_terrain_region()
        tile = self._tile_from_event(event)
        if not tile:
            return "break"
        self.last_cursor_tile = tile
        if self.edit_mode_var.get() == "Objects":
            hit = self._unit_at_tile(*tile)
            if hit is None and self.tool_var.get() == "Place Object":
                self._set_object_tool("Select / Drag Objects")
                self.status_var.set("Placement finished. Select / Move is active.")
                return "break"
            if hit is not None:
                self._select_unit_index(hit)
            try:
                self.object_context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.object_context_menu.grab_release()
            return "break"
        self._pick_tile(*tile)
        return "break"

    def _canvas_motion(self, event):
        if self.tool_var.get() == "Paste Region":
            self._terrain_paste_pointer = event.x, event.y
            self._draw_terrain_paste_preview(show_status=True)
            return
        tile = self._tile_from_event(event)
        if not tile or not self.pud:
            return
        x, y = tile
        index = y * self.pud.dimensions[0] + x
        value = self.pud.terrain[index]
        hit = self._unit_at_tile(x, y)
        object_text = ""
        if hit is not None:
            unit = self.pud.units[hit]
            object_text = f"  object {self.unit_names.get(unit.type_id, f'type 0x{unit.type_id:02X}')} #{hit}"
        gameplay_text = ""
        if self.atlas is not None:
            try:
                gameplay = GraphicTileMatcher.gameplay_class(self.atlas, value)
                corners = self.atlas.tile_corner_materials(value)
                material_text = "/".join(dict.fromkeys(corners))
                gameplay_text = f"  {gameplay} ({material_text})"
            except Exception:
                gameplay_text = ""
        sqm_value = self.pud.grid_words("SQM ", default=1)[index]
        sqm_label, _sqm_color = self._sqm_class(sqm_value)
        object_hud = ""
        if hit is not None:
            unit = self.pud.units[hit]
            try:
                udta = self.pud.udta
                flags = udta.get("flags", unit.type_id)
                attack = udta.get("attack_range", unit.type_id) if flags & (1 << 19) else 0
                sight = udta.get("sight_range", unit.type_id)
                object_hud = f"\n{self.unit_names.get(unit.type_id, f'Type 0x{unit.type_id:02X}')} • P{unit.owner + 1} • Sight {sight} • Attack {attack}"
            except Exception:
                object_hud = f"\n{self.unit_names.get(unit.type_id, f'Type 0x{unit.type_id:02X}')} • P{unit.owner + 1}"
        self.canvas_hud_var.set(
            f"Tile {x}, {y}  •  MTXM 0x{value:04X}  •  {sqm_label}{object_hud}"
        )
        self.status_var.set(
            f"Tile ({x},{y})  terrain 0x{value:04X}{gameplay_text}{object_text}  "
            f"mode {self.edit_mode_var.get()}  tool {self.tool_var.get()}"
        )
        self.last_cursor_tile = (x, y)
        self._draw_terrain_brush_preview(x, y)
        self.canvas.delete("placementpreview")
        tool = self.tool_var.get()
        preview_unit = None
        ignore_index = None
        if tool == "Place Object":
            type_id = self._combo_int(self.unit_vars["type"].get(), None)
            owner = self._combo_int(self.unit_vars["owner"].get(), 0)
            if type_id is not None:
                preview_unit = UnitRecord(x, y, type_id, owner or 0, 0)
        if preview_unit is not None:
            footprint_w, footprint_h = self._object_footprint(preview_unit.type_id)
            issue = self._placement_issue(preview_unit, ignore_index=ignore_index)
            self.canvas.create_rectangle(
                x * self.tile_pixels, y * self.tile_pixels,
                (x + footprint_w) * self.tile_pixels, (y + footprint_h) * self.tile_pixels,
                outline="#ff4040" if issue else "#50ff70", width=3,
                tags=("placementpreview",),
            )
            self.canvas.tag_raise("placementpreview")
            if issue:
                self.status_var.set(issue)

    def _canvas_leave(self, _event):
        self._clear_brush_preview()
        self._terrain_paste_pointer = None
        self._draw_terrain_paste_preview()

    def _canvas_pan_start(self, event):
        if event.state & 0x0100:  # Button 1 is already editing the map.
            return "break"
        self.canvas.scan_mark(event.x, event.y)
        self.canvas.configure(cursor="fleur")
        self._canvas_panning = True
        self._canvas_leave(event)
        self.canvas.delete("placementpreview")
        return "break"

    def _canvas_pan_drag(self, event):
        if self._canvas_panning:
            self.canvas.scan_dragto(event.x, event.y, gain=1)
        return "break"

    def _canvas_pan_end(self, event):
        if self._canvas_panning:
            self._canvas_pan_drag(event)
            self._canvas_panning = False
            self.canvas.configure(cursor="crosshair" if self.edit_mode_var.get() == "Terrain" else "arrow")
            self._canvas_motion(event)
        return "break"

    def _canvas_mousewheel(self, event, direction=None):
        if self._canvas_panning or event.state & 0x0100:
            return "break"
        if direction is None:
            if not event.delta:
                return "break"
            direction = -1 if event.delta > 0 else 1
        # Ctrl+wheel is editor zoom; Shift+wheel pans horizontally. Plain wheel
        # remains vertical navigation, matching normal desktop map editors.
        if event.state & 0x0004:
            levels = ZOOM_TILE_PIXELS if direction < 0 else reversed(ZOOM_TILE_PIXELS)
            for pixels in levels:
                if (pixels - self.tile_pixels) * direction < 0:
                    self._set_zoom(pixels, anchor=(event.x, event.y))
                    self._canvas_motion(event)
                    break
            return "break"
        if event.state & 0x0001:
            self.canvas.xview_scroll(direction * 3, "units")
        else:
            self.canvas.yview_scroll(direction * 3, "units")
        self._draw_terrain_paste_preview(show_status=True)
        return "break"

    def _extend_brush_stroke(self, event):
        if self.pud is None or self.pud is not self._brush_stroke_map:
            return

        canvas = self.canvas
        tile_pixels = self.tile_pixels
        width, height = self.pud.dimensions
        canvas_width, canvas_height = canvas.winfo_width(), canvas.winfo_height()
        target_x = int(canvas.canvasx(event.x) // tile_pixels)
        target_y = int(canvas.canvasy(event.y) // tile_pixels)
        target = (target_x, target_y)
        target_in_view = (
            0 <= event.x < canvas_width and 0 <= event.y < canvas_height
            and 0 <= target_x < width and 0 <= target_y < height
        )
        start = self._brush_stroke_tile
        self._brush_stroke_tile = target if target_in_view else None
        if start == target:
            return

        left = max(0, int(canvas.canvasx(0) // tile_pixels))
        top = max(0, int(canvas.canvasy(0) // tile_pixels))
        right = min(width, int(canvas.canvasx(canvas_width - 1) // tile_pixels) + 1)
        bottom = min(height, int(canvas.canvasy(canvas_height - 1) // tile_pixels) + 1)
        if start is not None and left <= start[0] < right and top <= start[1] < bottom:
            centers = line_cells(start, target)
            next(centers)  # The previous mouse event already painted this center.
        elif target_in_view:
            centers = iter((target,))
        else:
            return

        radius = max(0, (self._brush_size() - 1) // 2)
        cells = set()
        for x, y in centers:
            if not (left <= x < right and top <= y < bottom):
                break
            cells.update(
                (xx, yy)
                for yy in range(max(0, y - radius), min(height, y + radius + 1))
                for xx in range(max(0, x - radius), min(width, x + radius + 1))
            )
        if not cells:
            return

        self._apply_cells(list(cells))
        self.mark_dirty()
        self._draw_buildability_overlay()
        self._schedule_map_render()

    def _finish_brush_stroke(self):
        if self._brush_stroke_map is not None and self._brush_stroke_map is self.pud:
            self._flush_scheduled_render()
        self._brush_stroke_map = None
        self._brush_stroke_tile = None

    def _pick_tile(self, x: int, y: int):
        if not self.pud:
            return
        width, _ = self.pud.dimensions
        self.brush_tile = self.pud.terrain[y * width + x]
        self.brush_var.set(f"0x{self.brush_tile:04X}")
        self.placement_mode_var.set("Raw Tile")

        if self.atlas:
            corners = self.atlas.tile_corner_materials(self.brush_tile)
            material = self.atlas.dominant_material(corners)
            label = MATERIAL_LABELS.get(material)
            if label:
                self.material_var.set(label)

        self._update_tile_preview(self.brush_tile)
        iid = str(self.brush_tile)
        if self.palette_tree.exists(iid):
            self.palette_tree.selection_set(iid)
            self.palette_tree.see(iid)

    def _flood_fill(self, start_x: int, start_y: int, replacement: int):
        if not self.pud:
            return
        width, height = self.pud.dimensions
        terrain = self.pud.terrain
        target = terrain[start_y * width + start_x]
        if target == replacement:
            return
        queue = deque([(start_x, start_y)])
        while queue:
            x, y = queue.popleft()
            index = y * width + x
            if terrain[index] != target:
                continue
            terrain[index] = replacement
            if x > 0:
                queue.append((x - 1, y))
            if x + 1 < width:
                queue.append((x + 1, y))
            if y > 0:
                queue.append((x, y - 1))
            if y + 1 < height:
                queue.append((x, y + 1))
        self.pud.terrain = terrain

    def _fill_rectangle(self, x1: int, y1: int, x2: int, y2: int, tile_id: int):
        if not self.pud:
            return
        width, _ = self.pud.dimensions
        terrain = self.pud.terrain
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        for y in range(top, bottom + 1):
            for x in range(left, right + 1):
                terrain[y * width + x] = tile_id
        self.pud.terrain = terrain

    def _show_rectangle_preview(self, start, end):
        if self.rectangle_preview:
            self.canvas.delete(self.rectangle_preview)
        x1, y1 = start
        x2, y2 = end
        left, right = sorted((x1, x2))
        top, bottom = sorted((y1, y2))
        self.rectangle_preview = self.canvas.create_rectangle(
            left * self.tile_pixels,
            top * self.tile_pixels,
            (right + 1) * self.tile_pixels,
            (bottom + 1) * self.tile_pixels,
            outline="#ffff00",
            width=2,
        )

    def _palette_selected(self, _event=None):
        selection = self.palette_tree.selection()
        if not selection:
            return
        self.brush_tile = int(selection[0])
        self.brush_var.set(f"0x{self.brush_tile:04X}")
        if self.atlas:
            corners = self.atlas.tile_corner_materials(self.brush_tile)
            material = self.atlas.dominant_material(corners)
            if material in MATERIAL_LABELS:
                self.material_var.set(MATERIAL_LABELS[material])
        self._update_tile_preview(self.brush_tile)

    def _update_tile_preview(self, tile_id: int):
        if self.atlas:
            image = self.atlas.tile(tile_id, 96)
            self.tile_preview_photo = ImageTk.PhotoImage(image)
            self.tile_preview_label.configure(image=self.tile_preview_photo, text="")
        else:
            self.tile_preview_label.configure(text=f"0x{tile_id:04X}", image="")

    def set_brush_from_entry(self):
        try:
            self.brush_tile = int(self.brush_var.get(), 0) & 0xFFFF
        except ValueError:
            messagebox.showerror("Invalid tile", "Enter a valid decimal or 0x-prefixed tile ID.")
            return
        self.brush_var.set(f"0x{self.brush_tile:04X}")
        self._update_tile_preview(self.brush_tile)

    def _tool_changed(self):
        desired_mode = "Terrain" if self.tool_var.get() in TERRAIN_TOOLS else "Objects"
        if hasattr(self, "edit_mode_var") and self.edit_mode_var.get() != desired_mode:
            self.edit_mode_var.set(desired_mode)
        self._edit_mode_changed()

    def _layer_changed(self, _event=None):
        self.refresh_map_render()

    def _zoom_changed(self, _event=None):
        pixels = round(float(self.zoom_combo.get().rstrip("%")) / 3.125)
        self._set_zoom(pixels, anchor=(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2))

    def _set_zoom(self, pixels: int, *, anchor: tuple[int, int] | None = None):
        dimensions = self._navigation_dimensions()
        if dimensions is None:
            self.zoom_combo.set(f"{self.tile_pixels * 3.125:g}%")
            return
        if pixels == self.tile_pixels and anchor is not None:
            return
        view = (0.0, 0.0)
        if anchor is not None:
            x, y = anchor
            width, height = dimensions
            tx = self.canvas.canvasx(x) / self.tile_pixels
            ty = self.canvas.canvasy(y) / self.tile_pixels
            inset = int(self.canvas.cget("highlightthickness")) + int(self.canvas.cget("borderwidth"))
            if not 0 <= tx < width:
                tx = width / 2
            if not 0 <= ty < height:
                ty = height / 2
            view = (
                (tx * pixels - (x - inset)) / (width * pixels),
                (ty * pixels - (y - inset)) / (height * pixels),
            )
        self.tile_pixels = pixels
        self.zoom_combo.set(f"{pixels * 3.125:g}%")
        self.refresh_map_render(view=view)

    def _fit_map(self):
        dimensions = self._navigation_dimensions()
        if dimensions is None:
            return
        width, height = dimensions
        inset = int(self.canvas.cget("highlightthickness")) + int(self.canvas.cget("borderwidth"))
        pixels = min(
            ZOOM_TILE_PIXELS[-1],
            (self.canvas.winfo_width() - 2 * inset) // width,
            (self.canvas.winfo_height() - 2 * inset) // height,
        )
        self._set_zoom(max(1, pixels))

    def _navigation_dimensions(self) -> tuple[int, int] | None:
        if not self.pud:
            return None
        try:
            width, height = self.pud.dimensions
        except PUDFormatError:
            return None
        if not all(MIN_MAP_DIMENSION <= size <= MAX_MAP_DIMENSION for size in (width, height)):
            return None
        return width, height

    def go_to_tile_dialog(self, _event=None):
        dimensions = self._navigation_dimensions()
        if dimensions is None:
            self.status_var.set("Go to Tile requires valid map dimensions.")
            return "break"
        width, height = dimensions

        dialog = self._create_dialog(self)
        dialog.title("Go to Tile")
        dialog.transient(self)
        dialog.resizable(False, False)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=f"Tile coordinates start at 0. X 0–{width - 1}, Y 0–{height - 1}.").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8),
        )
        entries = []
        for row, label in enumerate(("X", "Y"), start=1):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
            entry = ttk.Entry(frame, width=12)
            entry.grid(row=row, column=1, sticky="w", pady=3)
            entries.append(entry)
        x_entry, y_entry = entries

        error_var = tk.StringVar(master=dialog)
        ttk.Label(frame, textvariable=error_var, foreground="#ffa5aa").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(4, 8),
        )

        def go(_event=None):
            coordinates = []
            for label, entry, limit in (("X", x_entry, width), ("Y", y_entry, height)):
                try:
                    value = int(entry.get())
                except ValueError:
                    value = -1
                if not 0 <= value < limit:
                    error_var.set(f"Enter a whole number for {label} from 0 to {limit - 1}.")
                    entry.focus_set()
                    entry.selection_range(0, "end")
                    return "break"
                coordinates.append(value)
            if self._navigate_to_tile(*coordinates):
                dialog.destroy()
                self.canvas.focus_set()
            else:
                error_var.set("This tile is unavailable in the current map.")
            return "break"

        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(buttons, text="Go", command=go, style="Accent.TButton").pack(side="right")
        dialog.bind("<Return>", go)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        x_entry.focus_set()
        dialog.wait_window()
        return "break"

    def _navigate_to_tile(self, x: int, y: int, *, show_locator: bool = True) -> bool:
        dimensions = self._navigation_dimensions()
        if dimensions is None:
            return False
        width, height = dimensions
        if not (0 <= x < width and 0 <= y < height):
            return False

        if self.notebook.select() != str(self.map_tab):
            self.notebook.select(self.map_tab)
            self.canvas.update_idletasks()
        pixels = self.tile_pixels
        inset = int(self.canvas.cget("highlightthickness")) + int(self.canvas.cget("borderwidth"))
        view_w = self.canvas.winfo_width() - 2 * inset
        view_h = self.canvas.winfo_height() - 2 * inset
        self.canvas.xview_moveto(((x + 0.5) * pixels - view_w / 2) / (width * pixels))
        self.canvas.yview_moveto(((y + 0.5) * pixels - view_h / 2) / (height * pixels))
        self.canvas.focus_set()
        self._clear_tile_locator()
        if show_locator:
            self._located_tile = (x, y)
            self._draw_tile_locator()
            self._tile_locator_after_id = self.after(5000, self._clear_tile_locator)
        self.status_var.set(f"Located tile ({x}, {y}).")
        return True

    def _draw_tile_locator(self):
        self.canvas.delete("tilelocator")
        if self._located_tile is None:
            return
        x, y = self._located_tile
        pixels = self.tile_pixels
        cx, cy = (x + 0.5) * pixels, (y + 0.5) * pixels
        radius = max(5, pixels / 2 + 1)
        bounds = cx - radius, cy - radius, cx + radius, cy + radius
        self.canvas.create_rectangle(*bounds, outline="#101419", width=4, tags=("tilelocator",))
        self.canvas.create_rectangle(*bounds, outline="#ffdc76", width=2, tags=("tilelocator",))

    def _clear_tile_locator(self):
        if self._tile_locator_after_id is not None:
            self.after_cancel(self._tile_locator_after_id)
            self._tile_locator_after_id = None
        self._located_tile = None
        self.canvas.delete("tilelocator")

    def _toggle_grid(self):
        self.grid_enabled = self.grid_var.get()
        self.draw_grid()
        self.draw_units()

    def _toggle_units(self):
        self.units_enabled = self.units_var.get()
        self.draw_units()

    def _metadata_form_values(self) -> tuple[str, str, str]:
        return self.desc_var.get(), self.era_var.get(), self.erax_var.get()

    def _refresh_metadata_form(self, *, discard_draft: bool = False):
        self._metadata_form_document.metadata_draft = tuple(
            current if not discard_draft and current != baseline else None
            for current, baseline in zip(self._metadata_form_values(), self._metadata_form_baseline)
        )
        self._metadata_form_document = self._document
        era = "" if self.pud.get_chunk("ERA ") is None else self._era_combo_text(self.pud.era)
        erax = "None" if self.pud.erax is None else self._era_combo_text(self.pud.erax)
        self._metadata_form_baseline = (self.pud.description, era, erax)
        for variable, baseline, draft in zip(
            (self.desc_var, self.era_var, self.erax_var), self._metadata_form_baseline, self._document.metadata_draft,
        ):
            variable.set(baseline if draft is None else draft)

    def _map_with_metadata_edits(self) -> PUDFile:
        values = self._metadata_form_values()
        if values == self._metadata_form_baseline:
            return self.pud

        description, era_text, erax_text = values
        old_desc, old_era_text, old_erax_text = self._metadata_form_baseline
        candidate = self.pud.clone()
        # An unchanged field can contain raw chunk data the form cannot represent.
        if description != old_desc and description != candidate.description:
            candidate.description = description
        if era_text != old_era_text:
            era = self._combo_int(era_text)
            if era not in ERA_NAMES:
                raise ValueError("Choose a valid ERA.")
            if candidate.get_chunk("ERA ") is None or era != candidate.era:
                candidate.era = era
        if erax_text != old_erax_text:
            erax = self._combo_int(erax_text)
            if erax_text.strip() not in ("", "None") and erax not in ERA_NAMES:
                raise ValueError("Choose a valid ERAX override.")
            if erax != candidate.erax:
                candidate.erax = erax
        # Effective ERA includes the optional ERAX override. Translate only
        # variants missing in the destination, preserving all gameplay grids.
        if candidate.effective_era != self.pud.effective_era and self.game_asset_manager.root:
            from .map_tools import remap_terrain_for_era
            try:
                destination = self.game_asset_manager.load_tileset(candidate.effective_era)
                converted = remap_terrain_for_era(candidate.terrain, destination)
            except Exception as exc:
                raise ValueError(f"Cannot switch tileset safely: {exc}") from exc
            if list(candidate.terrain) != converted:
                candidate.terrain = converted
        return candidate

    def _accept_metadata_edits(self, candidate: PUDFile):
        if candidate is self.pud:
            return
        if candidate.to_bytes() == self.pud.to_bytes():
            self._refresh_metadata_form(discard_draft=True)
            return
        old_effective = self.pud.effective_era if self.pud.get_chunk("ERA ") is not None else None
        self.push_undo()
        self.pud = candidate
        self._refresh_metadata_form(discard_draft=True)
        self._invalidate_smart_cache()
        self.mark_dirty()
        if self.pud.get_chunk("ERA ") is not None and self.pud.effective_era != old_effective:
            self.load_assets_for_current_map(show_errors=False)
        self.refresh_chunks_tree()
        self.refresh_map_stats()
        self.refresh_palette()
        self.refresh_map_render()

    def apply_metadata(self):
        if not self.pud:
            return
        try:
            candidate = self._map_with_metadata_edits()
        except ValueError as exc:
            messagebox.showerror("Invalid metadata", str(exc))
            return
        self._accept_metadata_edits(candidate)
        self.status_var.set("Metadata applied.")

    def _filter_units_list(self):
        previous_selection = self.selected_unit_indices.copy()
        self.refresh_units_tree(preserve_selection=True)
        if self.selected_unit_indices != previous_selection:
            self.draw_units()

    def _jump_to_clicked_unit(self, event):
        row = self.units_tree.identify_row(event.y)
        if row:
            self.focus_map_object(int(row))
            return "break"

    def _clear_units_filters(self):
        self.units_owner_filter_var.set("Any owner")
        if self.units_search_var.get():
            self.units_search_var.set("")  # Its trace refreshes both filters.
        else:
            self._filter_units_list()

    def refresh_units_tree(self, *, preserve_selection: bool = True):
        query = self.units_search_var.get().strip().casefold()
        owner = self._combo_int(self.units_owner_filter_var.get())
        type_id = int(query) if len(query) <= 3 and query.isdecimal() else self._combo_int(query)
        units = self.pud.units if self.pud else []
        self.units_tree.delete(*self.units_tree.get_children())
        visible = set()
        for index, unit in enumerate(units):
            name = self.unit_names.get(unit.type_id, "Unknown")
            if owner is not None and unit.owner != owner:
                continue
            if query and query not in name.casefold() and type_id != unit.type_id:
                continue
            data_text = f"{unit.resource_amount:,}" if unit.is_resource_node else f"0x{unit.data:04X}"
            self.units_tree.insert(
                "", "end", iid=str(index),
                values=(index, unit.x, unit.y, f"0x{unit.type_id:02X}", name, unit.owner, data_text),
            )
            visible.add(index)
        self.units_match_count_var.set(f"{len(visible):,} of {len(units):,} objects")
        previous_primary = self.selected_unit_index
        self.selected_unit_indices.intersection_update(visible if preserve_selection else ())
        if previous_primary not in self.selected_unit_indices:
            self.selected_unit_index = min(self.selected_unit_indices, default=None)
        self._sync_units_tree_selection()
        if self.selected_unit_index is not None and self.selected_unit_index != previous_primary:
            self._load_unit_fields(units[self.selected_unit_index])

    def _sync_units_tree_selection(self, *, see_primary: bool = False):
        selection = tuple(str(index) for index in sorted(self.selected_unit_indices))
        if selection != self.units_tree.selection():
            self.units_tree.selection_set(selection)
        primary = str(self.selected_unit_index) if self.selected_unit_index is not None else ""
        self.units_tree.focus(primary)
        if primary and see_primary:
            self.units_tree.see(primary)

    def _unit_selected(self, event=None):
        indices = {int(iid) for iid in self.units_tree.selection()}
        # Tk queues selection events during rebuilds. Ignore echoes of our own sync.
        if event is not None and indices == self.selected_unit_indices:
            return
        units = self.pud.units if self.pud else []
        indices = {index for index in indices if 0 <= index < len(units)}
        if not indices:
            self.selected_unit_indices.clear()
            self.selected_unit_index = None
            self.draw_units()
            return
        focus = self.units_tree.focus()
        index = int(focus) if focus and focus.isdigit() and int(focus) in indices else min(indices)
        self.selected_unit_indices = indices
        self.selected_unit_index = index
        self._enter_object_edit_mode()
        self._load_unit_fields(units[index])
        self.draw_units()

    def _load_unit_fields(self, unit: UnitRecord):
        self._unit_data_is_resource = unit.is_resource_node
        self.unit_vars["x"].set(str(unit.x))
        self.unit_vars["y"].set(str(unit.y))
        self.unit_vars["type"].set(f"0x{unit.type_id:02X} — {self.unit_names.get(unit.type_id, 'Unknown / reserved')}")
        self.unit_vars["owner"].set(PLAYER_LABELS[unit.owner] if 0 <= unit.owner < len(PLAYER_LABELS) else f"{unit.owner} — Player {unit.owner + 1}")
        if hasattr(self, "object_owner_var"):
            self.object_owner_var.set(self.unit_vars["owner"].get())
        self.unit_vars["data"].set(str(unit.resource_amount) if unit.is_resource_node else f"0x{unit.data:04X}")
        self.unit_data_label.configure(text="Resource amount:" if unit.is_resource_node else "UNIT options / data:")
        self.unit_name_var.set(self.unit_names.get(unit.type_id, "Unknown unit type"))
        self._refresh_unit_preview(unit.type_id)

    def _unit_from_fields(self) -> UnitRecord | None:
        try:
            x = int(self.unit_vars["x"].get(), 0)
            y = int(self.unit_vars["y"].get(), 0)
            type_id = self._combo_int(self.unit_vars["type"].get(), None)
            owner = self._combo_int(self.unit_vars["owner"].get(), None)
            entered_data = int(self.unit_vars["data"].get().replace(",", ""), 0)
        except ValueError:
            messagebox.showerror("Invalid unit", "Coordinates and UNIT data/resource amount must be integers.")
            return None
        if type_id is None or owner is None:
            messagebox.showerror("Invalid unit", "Choose a unit type and owner.")
            return None
        if not self.pud:
            return None
        width, height = self.pud.dimensions
        if not (0 <= x < width and 0 <= y < height):
            messagebox.showerror("Invalid unit", f"Coordinates must be inside {width}x{height}.")
            return None
        if not (0 <= type_id <= 255 and 0 <= owner <= 15):
            messagebox.showerror("Invalid unit", "Type must be 0-255 and owner 0-15.")
            return None
        if type_id in (0x56, 0x57, 0x5C, 0x5D):
            if entered_data < 0 or entered_data % RESOURCE_STEP:
                messagebox.showerror("Invalid resource amount", f"Gold/oil must be a multiple of {RESOURCE_STEP:,}.")
                return None
            data = entered_data // RESOURCE_STEP
        else:
            data = entered_data
        if not 0 <= data <= 0xFFFF:
            messagebox.showerror("Invalid UNIT data", f"Encoded UNIT data must be 0-65535 (resource maximum {0xFFFF * RESOURCE_STEP:,}).")
            return None
        return UnitRecord(x, y, type_id, owner, data)

    def add_unit(self):
        unit = self._unit_from_fields()
        if not unit or not self.pud:
            return
        issue = self._placement_issue(unit)
        if issue:
            messagebox.showerror("Cannot place object", issue)
            return
        self.push_undo()
        units = self.pud.units
        units.append(unit)
        self.pud.units = units
        self.mark_dirty()
        self.refresh_units_tree()
        self.refresh_map_render()
        self.refresh_chunks_tree()
        self.refresh_map_stats()

    def update_unit(self):
        selection = self.units_tree.selection()
        if not selection or not self.pud:
            return
        unit = self._unit_from_fields()
        if not unit:
            return
        index = self.selected_unit_index
        if index is None or str(index) not in selection:
            return
        units = self.pud.units
        if index >= len(units):
            return
        issue = self._placement_issue(unit, ignore_index=index)
        if issue:
            messagebox.showerror("Cannot place object", issue)
            return
        self.push_undo()
        units[index] = unit
        self.pud.units = units
        self.mark_dirty()
        self.refresh_units_tree(preserve_selection=False)
        if self.units_tree.exists(str(index)):
            self._select_unit_index(index)
        self.refresh_map_render()
        self.refresh_chunks_tree()

    def _selected_object_indices(self) -> list[int]:
        if not self.pud:
            return []
        selection = {int(value) for value in self.units_tree.selection() if str(value).isdigit()}
        selection |= set(self.selected_unit_indices)
        unit_count = len(self.pud.units)
        return sorted(index for index in selection if 0 <= index < unit_count and self.units_tree.exists(str(index)))

    def copy_selected_objects(self):
        if not self.pud:
            return
        indices = self._selected_object_indices()
        if not indices:
            self.status_var.set("Select one or more units/buildings to copy.")
            return
        units = self.pud.units
        origin_x = min(units[index].x for index in indices)
        origin_y = min(units[index].y for index in indices)
        self.object_clipboard_origin = (origin_x, origin_y)
        self.object_clipboard = [
            UnitRecord(
                units[index].x - origin_x,
                units[index].y - origin_y,
                units[index].type_id,
                units[index].owner,
                units[index].data,
            )
            for index in indices
        ]
        self._enter_object_edit_mode()
        self.status_var.set(f"Copied {len(indices)} object(s). Terrain and pathing were not touched.")

    def _paste_candidates_at(self, target: tuple[int, int]) -> dict[int, UnitRecord]:
        if not self.pud:
            return {}
        first_index = len(self.pud.units)
        return {
            first_index + offset: UnitRecord(
                target[0] + record.x,
                target[1] + record.y,
                record.type_id,
                record.owner,
                record.data,
            )
            for offset, record in enumerate(self.object_clipboard)
        }

    def _find_open_paste_target(self, preferred: tuple[int, int]) -> tuple[tuple[int, int], dict[int, UnitRecord]] | None:
        offsets = [(0, 0)]
        for radius in range(1, 17):
            for dx in range(-radius, radius + 1):
                offsets.append((dx, -radius))
                offsets.append((dx, radius))
            for dy in range(-radius + 1, radius):
                offsets.append((-radius, dy))
                offsets.append((radius, dy))
        seen = set()
        for dx, dy in offsets:
            target = (preferred[0] + dx, preferred[1] + dy)
            if target in seen:
                continue
            seen.add(target)
            candidates = self._paste_candidates_at(target)
            if candidates and self._group_placement_issue(candidates) is None:
                return target, candidates
        return None

    def paste_objects(self, target: tuple[int, int] | None = None):
        if not self.pud:
            return
        if not self.object_clipboard:
            self.status_var.set("The object clipboard is empty. Copy units/buildings first.")
            return
        self._enter_object_edit_mode()
        preferred = target or self.last_cursor_tile or (
            self.object_clipboard_origin[0] + 2,
            self.object_clipboard_origin[1] + 2,
        )
        found = self._find_open_paste_target(preferred)
        if found is None:
            self.status_var.set("No legal nearby location was found for the copied objects.")
            return
        actual_target, candidates = found
        self.push_undo()
        units = self.pud.units
        new_indices = []
        for index in sorted(candidates):
            units.append(candidates[index])
            new_indices.append(len(units) - 1)
        self.pud.units = units
        self.mark_dirty()
        self.refresh_units_tree()
        self._select_unit_indices(new_indices, primary=new_indices[0])
        self.refresh_chunks_tree()
        self.draw_units()
        self.object_clipboard_origin = actual_target
        self.status_var.set(
            f"Pasted {len(new_indices)} object(s) at ({actual_target[0]}, {actual_target[1]}) without changing terrain."
        )

    def duplicate_selected_objects(self):
        if not self.pud:
            return
        indices = self._selected_object_indices()
        if not indices:
            self.status_var.set("Select one or more units/buildings to duplicate.")
            return
        self.copy_selected_objects()
        preferred = (self.object_clipboard_origin[0] + 2, self.object_clipboard_origin[1] + 2)
        self.paste_objects(preferred)

    def _object_shortcut_allowed(self) -> bool:
        if not hasattr(self, "edit_mode_var") or self.edit_mode_var.get() != "Objects":
            return False
        widget = self.focus_get()
        if widget is None:
            return True
        if widget.winfo_class() in TEXT_INPUT_CLASSES:
            return False
        return widget in {self.canvas, self.units_tree} or self.tool_var.get() in OBJECT_TOOLS

    def _terrain_shortcut_allowed(self) -> bool:
        if self.edit_mode_var.get() != "Terrain" or self.notebook.select() != str(self.map_tab):
            return False
        widget = self.focus_get()
        return widget is None or (widget.winfo_toplevel() == self and widget.winfo_class() not in TEXT_INPUT_CLASSES)

    def _shortcut_copy(self, _event=None):
        if self._object_shortcut_allowed():
            self.copy_selected_objects()
            return "break"
        if self.tool_var.get() == "Select Region" and self._terrain_shortcut_allowed():
            self.copy_terrain_region()
            return "break"

    def _shortcut_paste(self, _event=None):
        if self._object_shortcut_allowed():
            self.paste_objects()
            return "break"
        if self._terrain_shortcut_allowed():
            self.start_terrain_paste()
            return "break"

    def _shortcut_duplicate_objects(self, _event=None):
        if not self._object_shortcut_allowed():
            return None
        self.duplicate_selected_objects()
        return "break"

    def _shortcut_delete_objects(self, _event=None):
        if not self._object_shortcut_allowed():
            return None
        self.delete_unit()
        return "break"

    def delete_unit(self):
        selection = self._selected_object_indices()
        if not selection:
            return
        units = self.pud.units
        self.push_undo()
        for index in sorted(selection, reverse=True):
            units.pop(index)
        self.pud.units = units
        self.selected_unit_index = None
        self.selected_unit_indices.clear()
        self.mark_dirty()
        self.refresh_units_tree()
        self.refresh_map_render()
        self.refresh_chunks_tree()

    def jump_to_selected_unit(self):
        selection = self.units_tree.selection()
        if selection:
            primary = self.units_tree.focus()
            self.focus_map_object(int(primary if primary in selection else selection[0]), preserve_selection=True)

    def focus_map_object(self, index: int, *, preserve_selection: bool = False) -> bool:
        """Find a UNIT record, with Object List as the fallback for off-map anchors."""
        if not self.pud:
            return False
        units = self.pud.units
        if not 0 <= index < len(units):
            return False
        unit = units[index]
        located = self._navigate_to_tile(unit.x, unit.y, show_locator=False)
        if not located:
            self.notebook.select(self.units_tab)
            self.units_tree.focus_set()
        self._select_unit_index(index, additive=located and preserve_selection)
        if located:
            self.status_var.set(f"Selected object #{index} at ({unit.x}, {unit.y}).")
        else:
            self.status_var.set(f"Selected object #{index} at ({unit.x}, {unit.y}) in Object List. Its tile is unavailable.")
        return located

    def use_cursor_for_unit(self):
        tile = getattr(self, "last_cursor_tile", None)
        if not tile:
            messagebox.showinfo("Map cursor", "Move the mouse over the map first.")
            return
        self.unit_vars["x"].set(str(tile[0]))
        self.unit_vars["y"].set(str(tile[1]))

    # ------------------------------------------------------------------
    # UDTA and object-placement helpers
    # ------------------------------------------------------------------

    def refresh_udta_editor(self):
        if not self.pud or not hasattr(self, "udta_type_var"):
            return
        type_id = self._combo_int(self.udta_type_var.get(), None)
        if type_id is None or not 0 <= type_id < UDTAData.UNIT_COUNT:
            type_id = 0
            self.udta_type_var.set(
                f"0x00 — {self.unit_names.get(0, 'Footman')} [{UNITDATA_INTERNAL_NAMES[0]}]"
            )
        try:
            udta = self.pud.udta
        except Exception as exc:
            self.udta_status_var.set(f"UDTA unavailable: {exc}")
            return
        self.udta_default_var.set(udta.use_default)
        cost_fields = {"stone_cost", "lumber_cost", "oil_cost"}
        scalar_fields = (
            "build_group", "unmask_range", "hit_points", "magic_points", "steps_cost",
            "stone_cost", "lumber_cost", "oil_cost", "matrix_range", "computer_ai_range",
            "player_ai_range", "armor", "multi_select", "kill_priority", "strength", "pierce",
            "has_attack_upgrade", "has_armor_upgrade", "score", "bullet", "decay",
            "repair_priority", "right_click_action", "allowed_targets",
        )
        for key in scalar_fields:
            if key == "right_click_action" and type_id >= UDTAData.RIGHT_CLICK_COUNT:
                self.udta_vars[key].set("N/A")
                continue
            value = udta.get(key, type_id)
            if key in cost_fields:
                value *= 10
            if key == "bullet":
                self.udta_vars[key].set(choice_text(value, PROJECTILE_NAMES))
            elif key == "right_click_action":
                self.udta_vars[key].set(choice_text(value, RIGHT_CLICK_ACTIONS))
            else:
                self.udta_vars[key].set(str(value))
        for key in ("matrix_size", "selection_size"):
            x, y = udta.get_pair(key, type_id)
            self.udta_vars[key + "_x"].set(str(x))
            self.udta_vars[key + "_y"].set(str(y))
        unit_class = udta.get("unit_class", type_id)
        self.udta_vars["unit_class"].set(
            {0: "0 — Land", 1: "1 — Air", 2: "2 — Naval"}.get(unit_class, f"{unit_class} — Custom")
        )
        for bit, var in self.udta_flag_vars.items():
            var.set(udta.flag_enabled(type_id, bit))
        self.refresh_udta_group_editor()
        mode = "Blizzard defaults enabled" if udta.use_default else "Custom UDTA enabled"
        self.udta_status_var.set(
            f"{mode}; editing 0x{type_id:02X} {UNITDATA_INTERNAL_NAMES[type_id]}. "
            "Field names follow UNITDATA.ARR."
        )

    def refresh_udta_group_editor(self):
        if not self.pud or not hasattr(self, "udta_group_index_var"):
            return
        try:
            index = int(self.udta_group_index_var.get(), 0)
        except ValueError:
            index = 0
            self.udta_group_index_var.set("0")
        index = max(0, min(UDTAData.GROUP_COUNT - 1, index))
        try:
            udta = self.pud.udta
            for key, variable in self.udta_group_vars.items():
                value = udta.get(key, index)
                variable.set(f"0x{value:04X}" if value >= 10 else str(value))
        except Exception as exc:
            self.udta_status_var.set(f"UDTA group tables unavailable: {exc}")

    def apply_udta_changes(self):
        if not self.pud:
            return
        type_id = self._combo_int(self.udta_type_var.get(), None)
        if type_id is None or not 0 <= type_id < UDTAData.UNIT_COUNT:
            messagebox.showerror("Invalid UDTA type", "Choose a unit/building type from 0x00 through 0x6D.")
            return
        try:
            udta = self.pud.udta
            parsed: dict[str, int] = {}
            scalar_fields = (
                "build_group", "unmask_range", "hit_points", "magic_points", "steps_cost",
                "stone_cost", "lumber_cost", "oil_cost", "matrix_range", "computer_ai_range",
                "player_ai_range", "armor", "multi_select", "kill_priority", "strength", "pierce",
                "has_attack_upgrade", "has_armor_upgrade", "score", "bullet", "decay",
                "repair_priority", "right_click_action", "allowed_targets",
            )
            for key in scalar_fields:
                if key == "right_click_action" and type_id >= UDTAData.RIGHT_CLICK_COUNT:
                    continue
                if key in {"bullet", "right_click_action"}:
                    value = self._combo_int(self.udta_vars[key].get(), None)
                    if value is None:
                        raise ValueError(f"Choose or enter a valid {key.replace('_', ' ')} value.")
                else:
                    value = int(self.udta_vars[key].get(), 0)
                if key in {"stone_cost", "lumber_cost", "oil_cost"}:
                    if value % 10:
                        raise ValueError(f"{key.replace('_', ' ').title()} must be a multiple of 10.")
                    value //= 10
                parsed[key] = value
            pairs = {}
            for key in ("matrix_size", "selection_size"):
                pairs[key] = (
                    int(self.udta_vars[key + "_x"].get(), 0),
                    int(self.udta_vars[key + "_y"].get(), 0),
                )
            unit_class = self._combo_int(self.udta_vars["unit_class"].get(), None)
            if unit_class is None:
                raise ValueError("Choose a movement class.")

            self.push_undo()
            udta.use_default = self.udta_default_var.get()
            for key, value in parsed.items():
                udta.set(key, type_id, value)
            for key, (x, y) in pairs.items():
                udta.set_pair(key, type_id, x, y)
            udta.set("unit_class", type_id, unit_class)
            for bit, var in self.udta_flag_vars.items():
                udta.set_flag(type_id, bit, var.get())
            self.pud.udta = udta
        except (ValueError, IndexError, KeyError) as exc:
            messagebox.showerror("Invalid UDTA value", str(exc))
            return
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.refresh_validation()
        self.draw_units()
        self._refresh_minimap()
        self.udta_status_var.set(
            f"Applied UNITDATA.ARR-aligned data for 0x{type_id:02X} {UNITDATA_INTERNAL_NAMES[type_id]}."
        )

    def apply_udta_group_changes(self):
        if not self.pud:
            return
        try:
            index = int(self.udta_group_index_var.get(), 0)
            if not 0 <= index < UDTAData.GROUP_COUNT:
                raise ValueError(f"Group index must be 0-{UDTAData.GROUP_COUNT - 1}.")
            values = {key: int(variable.get(), 0) for key, variable in self.udta_group_vars.items()}
            udta = self.pud.udta
            self.push_undo()
            udta.use_default = self.udta_default_var.get()
            for key, value in values.items():
                udta.set(key, index, value)
            self.pud.udta = udta
        except (ValueError, IndexError, KeyError) as exc:
            messagebox.showerror("Invalid UDTA group value", str(exc))
            return
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.refresh_validation()
        self.udta_status_var.set(f"Applied graphics group-file table entry {index}.")

    def restore_template_udta(self):
        if not self.pud:
            return
        if not messagebox.askyesno("Restore UDTA", "Replace the full UDTA chunk with the clean template values?"):
            return
        self.push_undo()
        self.pud.set_chunk("UDTA", bytes(self.template.require_chunk("UDTA").data))
        self.mark_dirty()
        self.refresh_udta_editor()
        self.refresh_chunks_tree()
        self.draw_units()
        self._refresh_minimap()

    def refresh_ugrd_editor(self):
        if not self.pud or not hasattr(self, "ugrd_type_var"):
            return
        upgrade_type = self._combo_int(self.ugrd_type_var.get(), None)
        if upgrade_type is None:
            upgrade_type = 0
            self.ugrd_type_var.set(
                f"0x00 — {UPGRADE_NAMES[0]} [{UPGRADE_INTERNAL_NAMES[0]}]"
            )
        try:
            ugrd = self.pud.ugrd
        except Exception as exc:
            self.ugrd_status_var.set(f"UGRD unavailable: {exc}")
            return
        self.ugrd_default_var.set(ugrd.use_default)
        for key in ("steps_cost", "gold_cost", "lumber_cost", "oil_cost", "button_frame", "technology_index"):
            self.ugrd_vars[key].set(str(ugrd.get(key, upgrade_type)))
        self.ugrd_vars["technology_bit"].set(f"0x{ugrd.get('technology_bit', upgrade_type):08X}")
        mode = "Blizzard defaults enabled" if ugrd.use_default else "Custom UGRD enabled"
        self.ugrd_status_var.set(
            f"{mode}; editing 0x{upgrade_type:02X} {UPGRADE_INTERNAL_NAMES[upgrade_type]}. "
            "Field names follow UPGRADES.ARR."
        )

    def apply_ugrd_changes(self):
        if not self.pud:
            return
        upgrade_type = self._combo_int(self.ugrd_type_var.get(), None)
        if upgrade_type is None or not 0 <= upgrade_type < UGRDData.UPGRADE_COUNT:
            messagebox.showerror("Invalid UGRD type", "Choose an upgrade from 0x00 through 0x33.")
            return
        try:
            values = {
                key: int(self.ugrd_vars[key].get(), 0)
                for key in (
                    "steps_cost", "gold_cost", "lumber_cost", "oil_cost",
                    "button_frame", "technology_index", "technology_bit",
                )
            }
            ugrd = self.pud.ugrd
            self.push_undo()
            ugrd.use_default = self.ugrd_default_var.get()
            for key, value in values.items():
                ugrd.set(key, upgrade_type, value)
            self.pud.ugrd = ugrd
        except (ValueError, IndexError, KeyError) as exc:
            messagebox.showerror("Invalid UGRD value", str(exc))
            return
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.refresh_validation()
        self.ugrd_status_var.set(
            f"Applied UPGRADES.ARR-aligned data for 0x{upgrade_type:02X} {UPGRADE_INTERNAL_NAMES[upgrade_type]}."
        )

    def restore_template_ugrd(self):
        if not self.pud:
            return
        if not messagebox.askyesno("Restore UGRD", "Replace the full UGRD chunk with the clean template values?"):
            return
        self.push_undo()
        self.pud.set_chunk("UGRD", bytes(self.template.require_chunk("UGRD").data))
        self.mark_dirty()
        self.refresh_ugrd_editor()
        self.refresh_chunks_tree()
        self.refresh_validation()

    def _object_footprint(self, type_id: int) -> tuple[int, int]:
        if not self.pud or not 0 <= type_id < UDTAData.UNIT_COUNT:
            return (1, 1)
        try:
            width, height = self.pud.udta.get_pair("unit_size", type_id)
            return max(1, width), max(1, height)
        except Exception:
            return (1, 1)

    def _unit_at_tile(self, x: int, y: int) -> int | None:
        if not self.pud:
            return None
        units = self.pud.units
        for index in range(len(units) - 1, -1, -1):
            unit = units[index]
            width, height = self._object_footprint(unit.type_id)
            if unit.x <= x < unit.x + width and unit.y <= y < unit.y + height:
                return index
        return None

    _rectangles_overlap = staticmethod(rectangles_overlap)

    def _editor_placement_checker(self) -> PlacementChecker:
        return PlacementChecker(
            self.pud, self.unit_names,
            check_overlap=self.prevent_overlap_var.get(), check_terrain=self.check_terrain_var.get(),
        )

    def _placement_issue(self, unit: UnitRecord, ignore_index: int | None = None, ignore_indices: set[int] | None = None) -> str | None:
        if not self.pud:
            return "No map is open."
        issue = self._editor_placement_checker().issue_for(unit, ignore_index, ignore_indices)
        return issue.message if issue else None

    def _select_unit_indices(self, indices, primary: int | None = None):
        if not self.pud:
            return
        unit_count = len(self.pud.units)
        valid = sorted({int(index) for index in indices if 0 <= int(index) < unit_count})
        if any(not self.units_tree.exists(str(index)) for index in valid):
            self._clear_units_filters()
        self.selected_unit_indices = set(valid)
        self.selected_unit_index = primary if primary in self.selected_unit_indices else (valid[0] if valid else None)
        self._sync_units_tree_selection(see_primary=True)
        if self.selected_unit_index is not None:
            self._unit_selected()
        else:
            self.draw_units()

    def _select_unit_index(self, index: int, additive: bool = False):
        if not self.pud or not 0 <= index < len(self.pud.units):
            return
        indices = set(self.selected_unit_indices) if additive else set()
        indices.add(index)
        self._select_unit_indices(indices, primary=index)

    def _group_placement_issue(self, candidates: dict[int, UnitRecord]) -> str | None:
        if not self.pud or not candidates:
            return None
        checker = self._editor_placement_checker()
        ignored = set(candidates)
        for unit in candidates.values():
            issue = checker.issue_for(unit, ignore_indices=ignored)
            if issue:
                return issue.message
        items = list(candidates.items())
        for position, (index, unit) in enumerate(items):
            fw, fh = checker.footprint(unit.type_id)
            rect = (unit.x, unit.y, fw, fh)
            for other_index, other in items[position + 1:]:
                issue = hall_mine_clearance_issue(unit.type_id, unit.x, unit.y, other.type_id, other.x, other.y)
                if issue:
                    return issue
                ow, oh = checker.footprint(other.type_id)
                if self._rectangles_overlap(rect, (other.x, other.y, ow, oh)):
                    return f"Selected objects #{index} and #{other_index} would overlap."
        return None

    def _draw_object_drag_preview(self, candidates: dict[int, UnitRecord], issue: str | None):
        self.canvas.delete("objectdragpreview")
        outline = "#ff4040" if issue else "#50ff70"
        for unit in candidates.values():
            fw, fh = self._object_footprint(unit.type_id)
            self.canvas.create_rectangle(
                unit.x * self.tile_pixels, unit.y * self.tile_pixels,
                (unit.x + fw) * self.tile_pixels, (unit.y + fh) * self.tile_pixels,
                outline=outline, width=3, dash=(6, 3), tags=("objectdragpreview",),
            )
        self.canvas.tag_raise("objectdragpreview")
        if issue:
            self.status_var.set(issue)
        else:
            self.status_var.set(f"Release to move {len(candidates)} object(s). Terrain remains unchanged.")

    def _commit_group_move(self, candidates: dict[int, UnitRecord]):
        if not self.pud or not candidates:
            return
        issue = self._group_placement_issue(candidates)
        if issue:
            self.status_var.set(issue)
            return
        units = self.pud.units
        if all(units[index] == moved for index, moved in candidates.items()):
            return
        self.push_undo()
        for index, moved in candidates.items():
            units[index] = moved
        self.pud.units = units
        selected = sorted(candidates)
        primary = self.selected_unit_index if self.selected_unit_index in candidates else selected[0]
        self.mark_dirty()
        self.refresh_units_tree()
        self._select_unit_indices(selected, primary=primary)
        self.refresh_chunks_tree()
        self.draw_units()
        self.status_var.set(f"Moved {len(candidates)} object(s) by drag-and-drop without changing terrain.")

    def _place_object_at(self, x: int, y: int):
        self.unit_vars["x"].set(str(x))
        self.unit_vars["y"].set(str(y))
        unit = self._unit_from_fields()
        if not unit or not self.pud:
            return
        issue = self._placement_issue(unit)
        if issue:
            self.status_var.set(f"Cannot place here: {issue}")
            return
        self.push_undo()
        units = self.pud.units
        units.append(unit)
        self.pud.units = units
        self.mark_dirty()
        self.refresh_units_tree()
        self.refresh_map_render()
        self.refresh_chunks_tree()
        self.refresh_map_stats()
        name = self.unit_names.get(unit.type_id, f"type 0x{unit.type_id:02X}")
        self.status_var.set(f"Placed {name} for Player {unit.owner + 1} at ({unit.x}, {unit.y}). Right-click to stop placing.")

    def _move_selected_object_to(self, x: int, y: int):
        if not self.pud or self.selected_unit_index is None:
            self.status_var.set("Select an object first, then click its new top-left tile.")
            return
        units = self.pud.units
        if not 0 <= self.selected_unit_index < len(units):
            return
        old = units[self.selected_unit_index]
        moved = UnitRecord(x, y, old.type_id, old.owner, old.data)
        issue = self._placement_issue(moved, ignore_index=self.selected_unit_index)
        if issue:
            self.status_var.set(issue)
            return
        self.push_undo()
        units[self.selected_unit_index] = moved
        self.pud.units = units
        self.mark_dirty()
        self.refresh_units_tree()
        self._select_unit_index(self.selected_unit_index)
        self.refresh_chunks_tree()
        self.draw_units()
        self.status_var.set(f"Moved object to ({x}, {y}).")

    # ------------------------------------------------------------------
    # Player actions
    # ------------------------------------------------------------------

    def refresh_players_tree(self):
        self.players_tree.delete(*self.players_tree.get_children())
        if not self.pud:
            return
        owners = self.pud.player_bytes("OWNR")
        sides = self.pud.player_bytes("SIDE")
        gold = self.pud.player_words("SGLD")
        lumber = self.pud.player_words("SLBR")
        oil = self.pud.player_words("SOIL")
        ai = self.pud.player_bytes("AIPL")
        for player in range(16):
            controller = f"{owners[player]} — {CONTROLLER_NAMES.get(owners[player], 'Unknown')}"
            side = f"{sides[player]} — {SIDE_NAMES.get(sides[player], 'Unknown')}"
            self.players_tree.insert("", "end", iid=str(player), values=(player, controller, side, gold[player], lumber[player], oil[player], ai[player]))

    def _player_selected(self, _event=None):
        selection = self.players_tree.selection()
        if not selection or not self.pud:
            return
        player = int(selection[0])
        controller = self.pud.player_bytes("OWNR")[player]
        side = self.pud.player_bytes("SIDE")[player]
        ai = self.pud.player_bytes("AIPL")[player]
        self.player_vars["controller"].set(f"{controller} — {CONTROLLER_NAMES.get(controller, 'Unknown')}")
        self.player_vars["side"].set(f"{side} — {SIDE_NAMES.get(side, 'Unknown')}")
        self.player_vars["gold"].set(str(self.pud.player_words("SGLD")[player]))
        self.player_vars["lumber"].set(str(self.pud.player_words("SLBR")[player]))
        self.player_vars["oil"].set(str(self.pud.player_words("SOIL")[player]))
        self.player_vars["ai"].set(
            f"0x{ai:02X} — " + ({0: "Land attack", 1: "Passive"}.get(ai, f"AI profile {ai:02X}"))
        )

    def apply_player(self):
        selection = self.players_tree.selection()
        if not selection or not self.pud:
            return
        player = int(selection[0])
        controller = self._combo_int(self.player_vars["controller"].get(), None)
        side = self._combo_int(self.player_vars["side"].get(), None)
        ai = self._combo_int(self.player_vars["ai"].get(), None)
        try:
            gold = int(self.player_vars["gold"].get(), 0)
            lumber = int(self.player_vars["lumber"].get(), 0)
            oil = int(self.player_vars["oil"].get(), 0)
        except ValueError:
            messagebox.showerror("Invalid player", "Resources must be integers.")
            return
        if controller is None or side is None or ai is None:
            messagebox.showerror("Invalid player", "Choose controller, race, and AI profile.")
            return
        if not (0 <= controller <= 255 and 0 <= side <= 255 and 0 <= ai <= 255):
            messagebox.showerror("Invalid player", "Controller, side, and AI must fit in one byte.")
            return
        if any(not 0 <= value <= 0xFFFF for value in (gold, lumber, oil)):
            messagebox.showerror("Invalid player", "Resources must be 0-65535.")
            return
        self.push_undo()
        for tag, value in (("OWNR", controller), ("SIDE", side), ("AIPL", ai)):
            array = self.pud.player_bytes(tag)
            array[player] = value
            self.pud.set_player_bytes(tag, array)
        for tag, value in (("SGLD", gold), ("SLBR", lumber), ("SOIL", oil)):
            array = self.pud.player_words(tag)
            array[player] = value
            self.pud.set_player_words(tag, array)
        self.mark_dirty()
        self.refresh_players_tree()
        self.players_tree.selection_set(str(player))
        self.refresh_chunks_tree()
        self.refresh_validation()

    def refresh_chunks_tree(self):
        self.chunks_tree.delete(*self.chunks_tree.get_children())
        if not self.pud:
            return
        for row in self.pud.chunk_table():
            self.chunks_tree.insert(
                "", "end", iid=str(row["index"]),
                values=(row["index"], row["tag"], f"0x{row['offset']:08X}", row["size"], row["sha1"]),
            )

    def _chunk_selected(self, _event=None):
        selection = self.chunks_tree.selection()
        if not selection or not self.pud:
            return
        index = int(selection[0])
        if index >= len(self.pud.chunks):
            return
        raw = bytes(self.pud.chunks[index].data)
        lines = []
        for offset in range(0, len(raw), 16):
            block = raw[offset:offset + 16]
            hex_part = " ".join(f"{b:02X}" for b in block)
            ascii_part = "".join(chr(b) if 32 <= b <= 126 else "." for b in block)
            lines.append(f"{offset:08X}  {hex_part:<47}  {ascii_part}")
        self.chunk_hex.delete("1.0", "end")
        self.chunk_hex.insert("1.0", "\n".join(lines))

    def selected_chunk_index(self) -> int | None:
        selection = self.chunks_tree.selection()
        return int(selection[0]) if selection else None

    def apply_chunk_hex(self):
        index = self.selected_chunk_index()
        if index is None or not self.pud:
            return
        text = self.chunk_hex.get("1.0", "end")
        # Accept both formatted dump and raw hex.
        hex_tokens = []
        for line in text.splitlines():
            match = re.match(r"^[0-9A-Fa-f]{8}\s+(.*?)\s{2,}.*$", line)
            candidate = match.group(1) if match else line
            hex_tokens.extend(re.findall(r"\b[0-9A-Fa-f]{2}\b", candidate))
        try:
            raw = bytes(int(token, 16) for token in hex_tokens)
        except ValueError:
            messagebox.showerror("Invalid hex", "Could not parse the hex editor.")
            return
        self.push_undo()
        self.pud.chunks[index].data = bytearray(raw)
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.chunks_tree.selection_set(str(index))
        self._chunk_selected()
        self.refresh_all_dependent_views()

    def export_chunk(self):
        index = self.selected_chunk_index()
        if index is None or not self.pud:
            return
        chunk = self.pud.chunks[index]
        path = filedialog.asksaveasfilename(initialfile=f"{chunk.tag.strip() or 'chunk'}.bin", defaultextension=".bin")
        if path:
            Path(path).write_bytes(bytes(chunk.data))

    def import_chunk(self):
        index = self.selected_chunk_index()
        if index is None or not self.pud:
            return
        path = filedialog.askopenfilename(filetypes=(("Binary", "*.bin"), ("All files", "*.*")))
        if not path:
            return
        self.push_undo()
        self.pud.chunks[index].data = bytearray(Path(path).read_bytes())
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.chunks_tree.selection_set(str(index))
        self._chunk_selected()
        self.refresh_all_dependent_views()

    def move_chunk(self, delta: int):
        index = self.selected_chunk_index()
        if index is None or not self.pud:
            return
        self.push_undo()
        new_index = self.pud.move_chunk(index, delta)
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.chunks_tree.selection_set(str(new_index))
        self._chunk_selected()

    def add_chunk(self):
        if not self.pud:
            return
        tag = self._prompt_string("Add chunk", "Four-character chunk tag:")
        if tag is None:
            return
        tag = tag[:4].ljust(4)
        if len(tag.encode("ascii", "ignore")) != 4:
            messagebox.showerror("Invalid tag", "Use exactly four ASCII characters.")
            return
        hex_text = self._prompt_string("Add chunk", "Initial data as hex (optional):", initialvalue="")
        if hex_text is None:
            return
        try:
            raw = bytes.fromhex(hex_text)
        except ValueError:
            messagebox.showerror("Invalid hex", "Initial data is not valid hex.")
            return
        self.push_undo()
        self.pud.set_chunk(tag, raw, occurrence=9999)
        self.mark_dirty()
        self.refresh_chunks_tree()

    def delete_chunk(self):
        index = self.selected_chunk_index()
        if index is None or not self.pud:
            return
        chunk = self.pud.chunks[index]
        if not messagebox.askyesno("Delete chunk", f"Delete {chunk.tag} ({len(chunk.data)} bytes)?"):
            return
        self.push_undo()
        self.pud.remove_chunk_at(index)
        self.mark_dirty()
        self.refresh_chunks_tree()
        self.refresh_all_dependent_views()

    def refresh_all_dependent_views(self):
        try:
            self.refresh_validation()
            self._clear_tile_locator()
            self._reset_terrain_selection()
            self._refresh_metadata_form()
            self.refresh_units_tree(preserve_selection=False)
            self.refresh_map_render()
            self.refresh_palette()
            self.refresh_object_palette()
            self.refresh_udta_editor()
            self.refresh_ugrd_editor()
            self.refresh_players_tree()
            self.refresh_map_stats()
        except Exception as exc:
            self.status_var.set(f"Chunk edit applied, but dependent view refresh failed: {exc}")

    # ------------------------------------------------------------------
    # Validation and analysis
    # ------------------------------------------------------------------

    def run_validation(self, _event=None):
        if not self.pud:
            return
        self.refresh_validation()
        self.notebook.select(self.advanced_tab)
        self.advanced_notebook.select(self.validation_tab)
        self.validation_text.yview_moveto(0)
        self.status_var.set(f"Validation complete. {self.validation_summary_var.get()}.")

    def refresh_validation(self):
        if not self.pud:
            return
        try:
            summary = self.pud.analysis_summary(self.unit_names)
        except PUDFormatError:
            # Raw chunk edits can make the metadata unreadable while the validator
            # can still identify the missing or malformed chunks.
            issues = self.pud.validate()
            details = ["Map metadata is unavailable."]
            chunks = self.pud.chunk_table()
            unit_counts = {}
        else:
            issues = [ValidationIssue(**issue) for issue in summary["validation"]]
            width, height = summary["dimensions"]
            details = [
                f"SHA-256: {summary['sha256']}",
                f"Description: {summary['description']}",
                f"Dimensions: {width}x{height}",
                f"ERA / ERAX: {summary['era']} / {summary['erax']}",
                f"Chunks: {summary['chunk_count']}",
                f"Units: {summary['unit_count']}",
                f"Unique tile IDs: {summary['unique_tile_ids']}",
            ]
            chunks = summary["chunks"]
            unit_counts = summary["unit_counts"]

        messages = {"error": [], "warning": [], "info": []}
        for issue in issues:
            messages[issue.severity].append(f"{issue}\n")
        errors, warnings = len(messages["error"]), len(messages["warning"])
        error_label = "error" if errors == 1 else "errors"
        warning_label = "warning" if warnings == 1 else "warnings"
        self.validation_summary_var.set(f"{errors} {error_label}, {warnings} {warning_label}")

        lines = ["", *details, "", "Chunk order:"]
        for row in chunks:
            lines.append(f"  {row['index']:02d}  {row['tag']!r}  offset 0x{row['offset']:08X}  size {row['size']}")
        lines.extend(("", "Unit counts:"))
        for name, count in unit_counts.items():
            lines.append(f"  {count:4d}  {name}")

        report = self.validation_text
        report.configure(state="normal")
        report.delete("1.0", "end")
        report.insert("end", f"PUD Studio structural report\n{self.validation_summary_var.get()}\n\nValidation:\n")
        for severity, section in messages.items():
            report.insert("end", "".join(section), (severity,))
        report.insert("end", "\n".join(lines))
        report.configure(state="disabled")

    def copy_validation(self):
        text = self.validation_text.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(text)

    def export_analysis_json(self):
        if not self.pud:
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=(("JSON", "*.json"),))
        if not path:
            return
        try:
            summary = self.pud.analysis_summary(self.unit_names)
            Path(path).write_text(json.dumps(summary, indent=2), encoding="utf-8")
        except (PUDFormatError, OSError) as exc:
            messagebox.showerror("Export failed", str(exc), parent=self)

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    def load_reference_bmp(self):
        messagebox.showinfo(
            "Removed in Beta 0.3",
            "PUD Studio no longer uses rendered-map BMPs as a tile source. Configure the Warcraft II game folder instead.",
        )

    def build_atlas_from_bmp(self):
        messagebox.showinfo(
            "Removed in Beta 0.3",
            "Terrain is decoded only from Warcraft II Remastered HD PNG/JSON atlases. CV4/VX4 files are lookup tables only; failed HD validation is reported instead of using classic graphics.",
        )

    def _can_export_map_image(self):
        if not self.pud:
            return False
        if not self.atlas:
            messagebox.showerror(
                "Game tiles not loaded",
                "Configure the Warcraft II Remastered x86 folder before exporting terrain. PUD Studio requires verified Remastered HD PNG/JSON terrain art.",
            )
            return False
        return True

    def _set_export_overlays(self, enabled):
        for var in (self.export_outlines_var,self.export_resources_var,self.export_starts_var):
            var.set(enabled)

    def _render_full_map_image(self):
        """Shared full-resolution renderer for PNG files and clipboard."""
        image = render_layer(self.pud, "Terrain", 32, self.atlas).convert("RGBA")
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        for unit in self.pud.units:
            if unit.type_id in (0x5E,0x5F) and not self.export_starts_var.get():
                continue
            footprint_w, footprint_h = self._object_footprint(unit.type_id)
            x0, y0 = unit.x * 32, unit.y * 32
            x1, y1 = (unit.x + footprint_w) * 32, (unit.y + footprint_h) * 32
            sprite = self.unit_asset_manager.image_for(unit.type_id, max(32, max(footprint_w, footprint_h) * 32 - 4), owner=unit.owner)
            if sprite is not None:
                shown = sprite.copy()
                shown.thumbnail((max(1, x1 - x0 - 4), max(1, y1 - y0 - 4)), Image.Resampling.LANCZOS)
                px = int((x0 + x1 - shown.width) / 2)
                py = int((y0 + y1 - shown.height) / 2)
                image.alpha_composite(shown, (px, py))
            else:
                color = player_color(unit.owner)
                draw.ellipse((x0 + 4, y0 + 4, x0 + 24, y0 + 24), fill=color, outline="black")
            if self.export_outlines_var.get():
                draw.rectangle((x0 + 1, y0 + 1, x1 - 1, y1 - 1), outline=player_color(unit.owner), width=2)
            if unit.is_resource_node and self.export_resources_var.get():
                draw.text((x0 + 4, y1 - 14), f"{unit.resource_amount:,}", fill="#ffe46b", stroke_width=2, stroke_fill="#000000")
        return image.convert("RGB")

    def export_map_png(self):
        if not self._can_export_map_image():
            return
        path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=(("PNG", "*.png"),))
        if not path:
            return
        try:
            self._render_full_map_image().save(path)
            self.status_var.set(f"Exported {Path(path).name} with terrain and available real object images.")
        except Exception as exc:
            messagebox.showerror("Export failed", str(exc))

    def export_map_png_to_clipboard(self):
        if not self._can_export_map_image():
            return
        try:
            self.status_var.set("Rendering full map for clipboard...")
            self.update_idletasks()
            image = self._render_full_map_image()
            formats = copy_image(image, self.winfo_id())
            self.status_var.set(f"Copied full map ({image.width} x {image.height}) to clipboard [{', '.join(formats)}]. Paste with Ctrl+V.")
        except Exception as exc:
            self.status_var.set("Map clipboard export failed.")
            messagebox.showerror("Clipboard export failed", str(exc))

    def roundtrip_test(self):
        if not self.pud:
            return
        original = self.pud.to_bytes()
        reparsed = PUDFile.from_bytes(original).to_bytes()
        if original == reparsed:
            messagebox.showinfo("Round-trip test", f"PASS\n{len(original):,} bytes preserved exactly.\nSHA-256 {self.pud.sha256()}")
        else:
            messagebox.showerror("Round-trip test", "FAIL: reserialization changed the bytes.")

    def repair_smart_terrain(self):
        """Rebuild every terrain transition from the current decoded tile corners."""
        if not self.pud:
            return
        if not self.atlas:
            messagebox.showerror(
                "Game tiles not loaded",
                "Configure the Warcraft II game folder before repairing terrain edges.",
            )
            return
        lattice = self._build_corner_lattice()
        if not lattice:
            return
        before = len(invalid_lattice_tiles(lattice))
        self.push_undo()
        changed_nodes = repair_water_ground_bands(lattice)
        changed_nodes |= legalize_lattice(lattice, passes=12)
        after = len(invalid_lattice_tiles(lattice))

        width, height = self.pud.dimensions
        terrain = self.pud.terrain
        changed_cells: set[tuple[int, int]] = set()
        for y in range(height):
            for x in range(width):
                corners = (
                    lattice[y][x], lattice[y][x + 1],
                    lattice[y + 1][x], lattice[y + 1][x + 1],
                )
                tile_id = self.atlas.choose_tile_for_corners(
                    corners, x, y, self.random_variants_var.get()
                )
                index = y * width + x
                if terrain[index] != tile_id:
                    terrain[index] = tile_id
                    changed_cells.add((x, y))
        self.pud.terrain = terrain
        self._sync_movement_for_cells(terrain, changed_cells, force=True)
        self._smart_corner_cache = [row[:] for row in lattice]
        self._smart_corner_cache_key = (id(self.pud), width, height)
        self.mark_dirty()
        self.refresh_map_render()
        self.refresh_map_stats()
        self.refresh_validation()
        self.status_var.set(
            f"Repaired {len(changed_cells):,} terrain cells; invalid transition blocks {before} → {after}."
        )
        messagebox.showinfo(
            "Terrain repair complete",
            f"Rebuilt {len(changed_cells):,} terrain cells.\n"
            f"Invalid transition blocks before: {before}\n"
            f"Invalid transition blocks after: {after}\n\n"
            "The shoreline repair now follows the actual coast contour instead of a rectangular half-water halo.",
        )

    def replace_terrain_material_dialog(self):
        if not self.pud:
            return
        if not self.atlas:
            messagebox.showerror(
                "Game tiles not loaded",
                "Configure the Warcraft II game folder before replacing terrain materials.",
            )
            return
        dialog = self._create_dialog(self)
        dialog.title("Replace Terrain Material")
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry("660x360")
        dialog.minsize(600, 320)

        source_var = tk.StringVar(value=MATERIAL_LABELS["dark_ground"])
        target_var = tk.StringVar(value=MATERIAL_LABELS["light_ground"])
        natural_var = tk.BooleanVar(value=self.random_variants_var.get())
        status_var = tk.StringVar(value="Choose one material family to replace across the entire map.")
        labels = tuple(MATERIAL_LABELS.values())

        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="Source material:").grid(row=0, column=0, sticky="w", padx=6, pady=8)
        ttk.Combobox(frame, state="readonly", textvariable=source_var, values=labels, width=34).grid(
            row=0, column=1, sticky="ew", padx=6, pady=8
        )
        ttk.Label(frame, text="Replacement material:").grid(row=1, column=0, sticky="w", padx=6, pady=8)
        ttk.Combobox(frame, state="readonly", textvariable=target_var, values=labels, width=34).grid(
            row=1, column=1, sticky="ew", padx=6, pady=8
        )
        ttk.Checkbutton(frame, text="Use natural tile variants", variable=natural_var).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=6, pady=8
        )
        ttk.Label(
            frame,
            text="PUD Studio replaces the material on the corner lattice, legalizes unsupported combinations, rebuilds complete shorelines, and synchronizes SQM/REGM. This is one Undo step.",
            wraplength=600, justify="left",
        ).grid(row=3, column=0, columnspan=2, sticky="w", padx=6, pady=8)
        ttk.Label(frame, textvariable=status_var, wraplength=600, justify="left").grid(
            row=4, column=0, columnspan=2, sticky="w", padx=6, pady=8
        )

        def apply_replace():
            source = self.material_key_by_label.get(source_var.get())
            target = self.material_key_by_label.get(target_var.get())
            if not source or not target:
                messagebox.showerror("Invalid material", "Choose valid source and replacement materials.", parent=dialog)
                return
            if source == target:
                messagebox.showinfo("Nothing to replace", "Source and replacement are the same.", parent=dialog)
                return
            lattice = self._build_corner_lattice()
            if not lattice:
                return
            changed_nodes = 0
            for row in lattice:
                for index, value in enumerate(row):
                    if value == source:
                        row[index] = target
                        changed_nodes += 1
            if not changed_nodes:
                status_var.set("No matching terrain material was found.")
                return
            if not messagebox.askyesno(
                "Replace terrain material",
                f"Replace {changed_nodes:,} lattice nodes of {source_var.get()} with {target_var.get()}?",
                parent=dialog,
            ):
                return
            self.push_undo()
            repair_water_ground_bands(lattice)
            legalize_lattice(lattice, passes=12)
            repair_water_ground_bands(lattice)
            width, height = self.pud.dimensions
            terrain = list(self.pud.terrain)
            changed_cells: set[tuple[int, int]] = set()
            for y in range(height):
                for x in range(width):
                    corners = (
                        lattice[y][x], lattice[y][x + 1],
                        lattice[y + 1][x], lattice[y + 1][x + 1],
                    )
                    tile_id = self.atlas.choose_tile_for_corners(corners, x, y, natural_var.get())
                    idx = y * width + x
                    if terrain[idx] != tile_id:
                        terrain[idx] = tile_id
                        changed_cells.add((x, y))
            self.pud.terrain = terrain
            self._sync_movement_for_cells(terrain, changed_cells, force=True)
            self._smart_corner_cache = [row[:] for row in lattice]
            self._smart_corner_cache_key = (id(self.pud), width, height)
            self.mark_dirty()
            self.refresh_map_render()
            self.refresh_palette()
            self.refresh_map_stats()
            self.refresh_validation()
            status_var.set(f"Replaced {changed_nodes:,} lattice nodes and rebuilt {len(changed_cells):,} map cells.")
            self.status_var.set(status_var.get())

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, columnspan=2, sticky="e", padx=6, pady=12)
        ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Replace and Repair", command=apply_replace).pack(side="right", padx=4)

    def _terrain_from_materials(self, materials: list[str], width: int, height: int) -> list[int]:
        """Build legal tile IDs from a center-cell material map."""
        if len(materials) != width * height:
            raise ValueError("Material grid dimensions do not match.")
        if not self.atlas:
            return [self._default_solid_tile(material, self.pud.effective_era if self.pud else 0) for material in materials]
        lattice = lattice_from_material_grid(materials, width, height)
        repair_water_ground_bands(lattice)
        legalize_lattice(lattice, passes=12)
        randomize = self.random_variants_var.get() if hasattr(self, "random_variants_var") else True
        terrain: list[int] = []
        for y in range(height):
            for x in range(width):
                corners = (
                    lattice[y][x], lattice[y][x + 1],
                    lattice[y + 1][x], lattice[y + 1][x + 1],
                )
                terrain.append(self.atlas.choose_tile_for_corners(corners, x, y, randomize))
        return terrain

    def resize_map_dialog(self):
        if not self.pud:
            return
        old_w, old_h = self.pud.dimensions
        dialog = self._create_dialog(self)
        dialog.title("Resize / Crop / Pad Map")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        width_var = tk.StringVar(value=str(old_w))
        height_var = tk.StringVar(value=str(old_h))
        anchor_var = tk.StringVar(value="Center")
        material_var = tk.StringVar(value=MATERIAL_LABELS["light_ground"])
        outside_var = tk.StringVar(value="Drop objects outside new bounds")
        repair_var = tk.BooleanVar(value=True)

        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=f"Current size: {old_w} × {old_h}", font=("TkDefaultFont", 10, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(frame, text="New width:").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Combobox(frame, textvariable=width_var, values=MAP_SIZE_VALUES, width=16).grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="New height:").grid(row=2, column=0, sticky="w", pady=6)
        ttk.Combobox(frame, textvariable=height_var, values=MAP_SIZE_VALUES, width=16).grid(row=2, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Anchor old map at:").grid(row=3, column=0, sticky="w", pady=6)
        ttk.Combobox(
            frame, state="readonly", textvariable=anchor_var,
            values=("Top Left", "Top", "Top Right", "Left", "Center", "Right", "Bottom Left", "Bottom", "Bottom Right"),
            width=24,
        ).grid(row=3, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Padding material:").grid(row=4, column=0, sticky="w", pady=6)
        ttk.Combobox(frame, state="readonly", textvariable=material_var, values=tuple(MATERIAL_LABELS.values()), width=28).grid(row=4, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Objects after crop:").grid(row=5, column=0, sticky="w", pady=6)
        ttk.Combobox(
            frame, state="readonly", textvariable=outside_var,
            values=("Drop objects outside new bounds", "Clamp objects into new bounds"), width=34,
        ).grid(row=5, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Checkbutton(frame, text="Rebuild legal transitions along resized edges", variable=repair_var).grid(row=6, column=0, columnspan=2, sticky="w", pady=8)
        ttk.Label(
            frame,
            text="Cropping and padding transform MTXM, SQM, REGM, OILM, and UNIT coordinates together. The whole operation is one Undo step.",
            wraplength=520, justify="left",
        ).grid(row=7, column=0, columnspan=2, sticky="w", pady=(4, 12))

        def apply_resize():
            try:
                new_w = int(width_var.get(), 0)
                new_h = int(height_var.get(), 0)
            except ValueError:
                messagebox.showerror("Invalid size", "Width and height must be whole numbers.", parent=dialog)
                return
            if not (
                MIN_MAP_DIMENSION <= new_w <= MAX_MAP_DIMENSION
                and MIN_MAP_DIMENSION <= new_h <= MAX_MAP_DIMENSION
            ):
                messagebox.showerror(
                    "Invalid size",
                    f"Width and height must be from {MIN_MAP_DIMENSION} to {MAX_MAP_DIMENSION}.",
                    parent=dialog,
                )
                return
            if new_w == old_w and new_h == old_h:
                messagebox.showinfo("No change", "The new dimensions match the current map.", parent=dialog)
                return

            fill_material = self.material_key_by_label.get(material_var.get(), "light_ground")
            fill_tile = self._default_solid_tile(fill_material, self.pud.effective_era)
            sqm_fill, regm_fill = GameTileset.movement_values_for_tile(fill_tile)

            terrain, dx, dy = resize_grid_anchored(self.pud.terrain, old_w, old_h, new_w, new_h, fill=fill_tile, anchor=anchor_var.get())
            sqm, _, _ = resize_grid_anchored(self.pud.grid_words("SQM ", default=1), old_w, old_h, new_w, new_h, fill=sqm_fill, anchor=anchor_var.get())
            regm, _, _ = resize_grid_anchored(self.pud.grid_words("REGM", default=0x4000), old_w, old_h, new_w, new_h, fill=regm_fill, anchor=anchor_var.get())
            oilm, _, _ = resize_grid_anchored(self.pud.grid_bytes("OILM", default=0), old_w, old_h, new_w, new_h, fill=0, anchor=anchor_var.get())
            object_mode = "Clamp" if outside_var.get().startswith("Clamp") else "Drop"
            units, dropped, clamped = resize_units_anchored(
                self.pud.units, dx, dy, new_w, new_h, self._object_footprint, outside=object_mode,
            )

            self.push_undo()
            self.pud.set_chunk("DIM ", struct.pack("<HH", new_w, new_h))
            self.pud.terrain = terrain
            self.pud.set_grid_words("SQM ", sqm)
            self.pud.set_grid_words("REGM", regm)
            self.pud.set_grid_bytes("OILM", oilm)
            self.pud.units = units
            if repair_var.get() and self.atlas:
                materials = material_grid(terrain, self.atlas)
                rebuilt = self._terrain_from_materials(materials, new_w, new_h)
                self.pud.terrain = rebuilt
                self._sync_movement_for_cells(rebuilt, {(x, y) for y in range(new_h) for x in range(new_w)}, force=True)
            self.selected_unit_indices.clear()
            self.selected_unit_index = None
            self._invalidate_smart_cache()
            self.mark_dirty()
            self.refresh_all()
            message = f"Resized map {old_w}×{old_h} → {new_w}×{new_h}; shifted objects by ({dx}, {dy})."
            if dropped:
                message += f" Dropped {dropped} out-of-bounds object(s)."
            if clamped:
                message += f" Clamped {clamped} object(s)."
            self.status_var.set(message)
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Resize Map", command=apply_resize).pack(side="right", padx=4)
        dialog.wait_window()

    def repair_dark_grass_buildability(self):
        """Repair Beta 0.22 dark-grass cells that were written as walk-only."""
        if not self.pud:
            return
        terrain = self.pud.terrain
        sqm = self.pud.grid_words("SQM ", default=1)
        dark_cells = sum(
            1 for tile_id in terrain
            if 0x60 <= (int(tile_id) & 0xFFFF) <= 0x6F or ((int(tile_id) & 0xFFFF) >> 8) == 0x06
        )
        sqm, changed = repair_dark_grass_sqm(terrain, sqm)
        if not changed:
            messagebox.showinfo(
                "Dark grass buildability",
                f"No repairs were needed.\n\nDark-grass cells checked: {dark_cells:,}",
            )
            return
        self.push_undo()
        self.pud.set_grid_words("SQM ", sqm)
        self.mark_dirty()
        if self.layer_combo.get() in {"SQM Pathing", "Buildability"}:
            self.refresh_map_render()
        self.refresh_validation()
        messagebox.showinfo(
            "Dark grass repaired",
            f"Made {changed:,} dark-grass cells buildable.\n\n"
            f"Dark-grass cells checked: {dark_cells:,}\n"
            "REGM region values were preserved.",
        )

    def scale_map_dialog(self):
        """Choose a PUD file and enlarge/shrink it without inventing terrain."""
        source_path = filedialog.askopenfilename(
            title="Choose the PUD map to scale",
            filetypes=(("Warcraft II PUD", "*.pud"), ("All files", "*.*")),
            parent=self,
        )
        if not source_path:
            return
        try:
            source_pud = PUDFile.load(Path(source_path))
        except Exception as exc:
            messagebox.showerror("Open map failed", str(exc), parent=self)
            return

        old_w, old_h = source_pud.dimensions
        dialog = self._create_dialog(self)
        dialog.title("Scale Selected Map")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        width_var = tk.StringVar(value="256" if old_w < 256 else str(old_w))
        height_var = tk.StringVar(value="256" if old_h < 256 else str(old_h))
        objects_var = tk.BooleanVar(value=True)
        mode_var = tk.StringVar(value="geometry")

        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(
            frame,
            text=f"Source: {Path(source_path).name}",
            font=("TkDefaultFont", 10, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 3))
        ttk.Label(
            frame,
            text=f"Source size: {old_w} × {old_h}  |  Tileset: {ERA_NAMES.get(source_pud.effective_era, source_pud.effective_era)}",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(frame, text="Target width:").grid(row=2, column=0, sticky="w", pady=6)
        ttk.Combobox(frame, textvariable=width_var, values=MAP_SIZE_VALUES, width=16).grid(row=2, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Target height:").grid(row=3, column=0, sticky="w", pady=6)
        ttk.Combobox(frame, textvariable=height_var, values=MAP_SIZE_VALUES, width=16).grid(row=3, column=1, sticky="ew", padx=(12, 0), pady=6)
        mode_box = ttk.LabelFrame(frame, text="Scaling method", padding=8)
        mode_box.grid(row=4, column=0, columnspan=2, sticky="ew", pady=6)
        ttk.Radiobutton(
            mode_box,
            text="Scale map geometry — grow interiors and keep shore/tree/mud/wall edges one tile wide",
            variable=mode_var,
            value="geometry",
        ).pack(anchor="w")
        ttk.Radiobutton(
            mode_box,
            text="Exact raw tile blocks — repeat every original tile (old Beta 0.26 behavior)",
            variable=mode_var,
            value="exact",
        ).pack(anchor="w", pady=(4, 0))
        ttk.Checkbutton(
            frame,
            text="Scale unit, building, mine, and start coordinates proportionally",
            variable=objects_var,
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Label(
            frame,
            text=(
                "Geometry scaling preserves the original map layout without decorating it or inventing lakes. "
                "Solid areas become larger, while completed shorelines, forest edges, mud/grass edges, and Human/Orc "
                "walls remain one tile wide and are fitted to the larger geometry. Exact raw blocks are available only "
                "when duplicated edge artwork is intentionally wanted."
            ),
            wraplength=620,
            justify="left",
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(5, 12))

        def apply_scale():
            try:
                new_w = int(width_var.get(), 0)
                new_h = int(height_var.get(), 0)
            except ValueError:
                messagebox.showerror("Invalid size", "Width and height must be whole numbers.", parent=dialog)
                return
            if not (MIN_MAP_DIMENSION <= new_w <= MAX_MAP_DIMENSION and MIN_MAP_DIMENSION <= new_h <= MAX_MAP_DIMENSION):
                messagebox.showerror(
                    "Invalid size",
                    f"Width and height must be from {MIN_MAP_DIMENSION} to {MAX_MAP_DIMENSION}.",
                    parent=dialog,
                )
                return
            if new_w == old_w and new_h == old_h:
                messagebox.showinfo("No change", "The target dimensions match the selected source map.", parent=dialog)
                return

            result = source_pud.clone()
            result.source_path = None

            result.set_chunk("DIM ", struct.pack("<HH", new_w, new_h))
            source_sqm = source_pud.grid_words("SQM ", default=1)
            source_regm = source_pud.grid_words("REGM", default=0x4000)
            scaled_sqm = scale_grid_nearest(source_sqm, old_w, old_h, new_w, new_h)
            scaled_regm = scale_grid_nearest(source_regm, old_w, old_h, new_w, new_h)

            if mode_var.get() == "geometry":
                try:
                    source_atlas = self.game_asset_manager.load_tileset(source_pud.effective_era)
                except Exception as exc:
                    messagebox.showerror(
                        "Game assets required",
                        "Geometry scaling needs the matching Warcraft II tileset files. "
                        f"Configure the game folder and retry.\n\n{exc}",
                        parent=dialog,
                    )
                    return
                terrain, source_indices = scale_terrain_geometry(
                    source_pud.terrain, old_w, old_h, new_w, new_h, source_atlas,
                )
                raw_scaled_terrain = scale_grid_nearest(source_pud.terrain, old_w, old_h, new_w, new_h)
                # Preserve custom gameplay flags in unchanged interiors. Only
                # cells whose edge/wall tile was fitted get flags derived from
                # the final MTXM tile.
                for index, tile_id in enumerate(terrain):
                    if int(tile_id) != int(raw_scaled_terrain[index]):
                        sqm_value, regm_value = source_atlas.movement_values_for_tile(int(tile_id))
                        scaled_sqm[index] = sqm_value
                        scaled_regm[index] = regm_value
                result.terrain = terrain
                scale_label = "geometry-scaled"
            else:
                result.terrain = scale_grid_nearest(source_pud.terrain, old_w, old_h, new_w, new_h)
                scale_label = "exact-tile scaled"

            result.set_grid_words("SQM ", scaled_sqm)
            result.set_grid_words("REGM", scaled_regm)
            result.set_grid_bytes(
                "OILM",
                scale_grid_nearest(source_pud.grid_bytes("OILM", default=0), old_w, old_h, new_w, new_h),
            )

            if objects_var.get():
                units, clamped = scale_units_proportional(
                    source_pud.units, old_w, old_h, new_w, new_h, self._object_footprint,
                )
            else:
                units = list(source_pud.units)
                clamped = 0
            result.units = units

            self.push_undo()
            self.pud = result
            self._document = _MapDocument()
            self.selected_unit_indices.clear()
            self.selected_unit_index = None
            self._invalidate_smart_cache()
            self.load_assets_for_current_map(show_errors=False)
            self.mark_dirty()
            self.refresh_all()
            message = (
                f"{scale_label.capitalize()} {Path(source_path).name}: {old_w}×{old_h} → {new_w}×{new_h}. "
                "No decoration or new terrain materials were added."
            )
            if clamped:
                message += f" Clamped {clamped} object(s) only because their footprints crossed the new map bounds."
            self.status_var.set(message)
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Scale Map", command=apply_scale).pack(side="right", padx=4)
        dialog.wait_window()

    def decorate_terrain_dialog(self):
        """Randomize or unify safe solid terrain variants without touching edges."""
        if not self.pud:
            return
        if not self.atlas:
            messagebox.showerror(
                "Game assets required",
                "Configure the Warcraft II game folder before decorating terrain.",
                parent=self,
            )
            return

        available = []
        for material in DECORATABLE_MATERIALS:
            variants = [tile for tile in self.atlas.solid_variants(material) if self.atlas.can_decode(tile)]
            if len(variants) > 1:
                available.append((material, variants))
        if not available:
            messagebox.showinfo("No decoration variants", "This tileset has no alternate solid terrain variants.", parent=self)
            return

        dialog = self._create_dialog(self)
        dialog.title("Decorate Solid Terrain")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        label_to_material = {MATERIAL_LABELS.get(material, material): material for material, _ in available}
        material_to_variants = {material: variants for material, variants in available}
        material_var = tk.StringVar(value=next(iter(label_to_material)))
        mode_var = tk.StringVar(value="Random variants")
        density_var = tk.StringVar(value="35")
        seed_var = tk.StringVar(value="0")
        variant_var = tk.StringVar()

        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="Terrain family:").grid(row=0, column=0, sticky="w", pady=6)
        material_combo = ttk.Combobox(
            frame, state="readonly", textvariable=material_var,
            values=tuple(label_to_material), width=30,
        )
        material_combo.grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Decoration mode:").grid(row=1, column=0, sticky="w", pady=6)
        mode_combo = ttk.Combobox(
            frame, state="readonly", textvariable=mode_var,
            values=("Random variants", "Same variant everywhere"), width=30,
        )
        mode_combo.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Random density (%):").grid(row=2, column=0, sticky="w", pady=6)
        density_entry = ttk.Entry(frame, textvariable=density_var, width=14)
        density_entry.grid(row=2, column=1, sticky="w", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Random seed:").grid(row=3, column=0, sticky="w", pady=6)
        seed_entry = ttk.Entry(frame, textvariable=seed_var, width=14)
        seed_entry.grid(row=3, column=1, sticky="w", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Uniform variant:").grid(row=4, column=0, sticky="w", pady=6)
        variant_combo = ttk.Combobox(frame, state="readonly", textvariable=variant_var, width=30)
        variant_combo.grid(row=4, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(
            frame,
            text=(
                "Only solid interior tiles are changed. Water/shore transitions, grass boundaries, "
                "tree edges, rock edges, and wall boundaries remain untouched. Random mode can scatter "
                "alternate flowers, rocks, grass, tree, mountain, or wall interior artwork."
            ),
            wraplength=570,
            justify="left",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 12))

        def refresh_variants(*_args):
            material = label_to_material[material_var.get()]
            values = tuple(f"0x{tile:04X}" for tile in material_to_variants[material])
            variant_combo.configure(values=values)
            if variant_var.get() not in values:
                variant_var.set(values[0])
            random_mode = mode_var.get().startswith("Random")
            density_entry.configure(state="normal" if random_mode else "disabled")
            seed_entry.configure(state="normal" if random_mode else "disabled")
            variant_combo.configure(state="disabled" if random_mode else "readonly")

        material_combo.bind("<<ComboboxSelected>>", refresh_variants)
        mode_combo.bind("<<ComboboxSelected>>", refresh_variants)
        refresh_variants()

        def apply_decoration():
            material = label_to_material[material_var.get()]
            random_mode = mode_var.get().startswith("Random")
            try:
                density = float(density_var.get()) if random_mode else 100.0
                seed = int(seed_var.get(), 0) if random_mode else 0
                uniform_tile = int(variant_var.get(), 0)
            except ValueError:
                messagebox.showerror("Invalid decoration settings", "Density, seed, and tile variant must be valid numbers.", parent=dialog)
                return
            if not 0 <= density <= 100:
                messagebox.showerror("Invalid density", "Random density must be between 0 and 100.", parent=dialog)
                return
            try:
                terrain, changed = decorate_solid_terrain(
                    self.pud.terrain, self.atlas, material,
                    mode="random" if random_mode else "uniform",
                    density=density,
                    seed=seed,
                    uniform_tile=uniform_tile,
                )
            except Exception as exc:
                messagebox.showerror("Decoration failed", str(exc), parent=dialog)
                return
            if not changed:
                messagebox.showinfo("No tiles changed", "No matching solid tiles needed decoration.", parent=dialog)
                return
            self.push_undo()
            self.pud.terrain = terrain
            self._invalidate_smart_cache()
            self.mark_dirty()
            self.refresh_map_render()
            self.refresh_validation()
            self.status_var.set(
                f"Decorated {changed:,} {MATERIAL_LABELS.get(material, material)} solid tile(s); transitions preserved."
            )
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Decorate Terrain", command=apply_decoration).pack(side="right", padx=4)
        dialog.wait_window()

    def combine_four_maps_dialog(self):
        """Combine four equally-sized PUDs into the currently open map's tileset."""
        if not self.pud:
            return
        target_era = self.pud.effective_era
        target_name = ERA_NAMES.get(target_era, target_era)
        dialog = self._create_dialog(self)
        dialog.title("Combine Four Maps (2×2)")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        variables = {
            "Top Left": tk.StringVar(value=""),
            "Top Right": tk.StringVar(),
            "Bottom Left": tk.StringVar(),
            "Bottom Right": tk.StringVar(),
        }
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(
            frame,
            text="Combine four same-sized maps into one 2×2 map",
            font=("TkDefaultFont", 10, "bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 3))
        ttk.Label(
            frame,
            text=f"Output tileset: {target_name} (the currently open editor map)",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        def browse(label: str):
            path = filedialog.askopenfilename(
                title=f"Select {label} PUD",
                filetypes=(("Warcraft II PUD", "*.pud"), ("All files", "*.*")),
                parent=dialog,
            )
            if path:
                variables[label].set(path)

        for row, label in enumerate(variables, start=2):
            row_label = "Top Left (blank = current map)" if label == "Top Left" else label
            ttk.Label(frame, text=f"{row_label}:").grid(row=row, column=0, sticky="w", pady=5)
            ttk.Entry(frame, textvariable=variables[label], width=54).grid(row=row, column=1, sticky="ew", padx=(10, 6), pady=5)
            ttk.Button(frame, text="Browse…", command=lambda name=label: browse(name)).grid(row=row, column=2, pady=5)

        ttk.Label(
            frame,
            text=(
                "Only the dimensions must match. Source tileset/era differences are ignored: all four quadrants are interpreted "
                f"with the current {target_name} tileset. Four 128×128 maps create one 256×256 map. "
                "MTXM, SQM, REGM, OILM, and UNIT records are combined; player settings and advanced chunks come from the currently open map."
            ),
            wraplength=680,
            justify="left",
        ).grid(row=6, column=0, columnspan=3, sticky="w", pady=(8, 12))

        def load_quadrant(label: str) -> PUDFile:
            value = variables[label].get().strip()
            if label == "Top Left" and not value:
                return self.pud.clone()
            if not value:
                raise ValueError(f"Choose a map for {label}.")
            return PUDFile.load(Path(value))

        def apply_combine():
            try:
                maps = {label: load_quadrant(label) for label in variables}
                dims = {pud.dimensions for pud in maps.values()}
                if len(dims) != 1:
                    detail = ", ".join(f"{label}={pud.dimensions[0]}×{pud.dimensions[1]}" for label, pud in maps.items())
                    raise ValueError(f"All four maps must have the same dimensions.\n\n{detail}")
                source_w, source_h = next(iter(dims))
                new_w, new_h = source_w * 2, source_h * 2
                if new_w > MAX_MAP_DIMENSION or new_h > MAX_MAP_DIMENSION:
                    raise ValueError(
                        f"The combined map would be {new_w}×{new_h}. Maximum supported size is "
                        f"{MAX_MAP_DIMENSION}×{MAX_MAP_DIMENSION}."
                    )

                tl, tr = maps["Top Left"], maps["Top Right"]
                bl, br = maps["Bottom Left"], maps["Bottom Right"]
                # The open editor document is the output template and therefore owns
                # ERA/ERAX, players, descriptions, UDTA/UGRD, and all advanced chunks.
                result = self.pud.clone()
                result.source_path = None
                result.set_chunk("DIM ", struct.pack("<HH", new_w, new_h))
                result.terrain = combine_grids_2x2(tl.terrain, tr.terrain, bl.terrain, br.terrain, source_w, source_h)
                combined_sqm = combine_grids_2x2(
                    tl.grid_words("SQM ", default=1), tr.grid_words("SQM ", default=1),
                    bl.grid_words("SQM ", default=1), br.grid_words("SQM ", default=1), source_w, source_h,
                )
                combined_sqm, dark_fixed = repair_dark_grass_sqm(result.terrain, combined_sqm)
                result.set_grid_words("SQM ", combined_sqm)
                result.set_grid_words("REGM", combine_grids_2x2(
                    tl.grid_words("REGM", default=0x4000), tr.grid_words("REGM", default=0x4000),
                    bl.grid_words("REGM", default=0x4000), br.grid_words("REGM", default=0x4000), source_w, source_h,
                ))
                result.set_grid_bytes("OILM", combine_grids_2x2(
                    tl.grid_bytes("OILM", default=0), tr.grid_bytes("OILM", default=0),
                    bl.grid_bytes("OILM", default=0), br.grid_bytes("OILM", default=0), source_w, source_h,
                ))
                result.units = combine_units_2x2(
                    tl.units, tr.units, bl.units, br.units, source_w, source_h,
                )
                if len(result.units) > 1600:
                    excess = len(result.units) - 1600
                    keep = messagebox.askyesno(
                        "Too many objects",
                        f"The combined map contains {len(result.units):,} UNIT records, but Warcraft II supports about 1,600 active objects.\n\n"
                        f"Drop the final {excess:,} records and continue?",
                        parent=dialog,
                    )
                    if not keep:
                        return
                    result.units = result.units[:1600]
                source_names = [Path(variables[label].get()).stem if variables[label].get().strip() else "Current map" for label in variables]
                result.description = ("2x2: " + " + ".join(source_names))[:31]
            except Exception as exc:
                messagebox.showerror("Combine maps failed", str(exc), parent=dialog)
                return

            self.push_undo()
            self.pud = result
            self._document = _MapDocument()
            self.selected_unit_indices.clear()
            self.selected_unit_index = None
            self._invalidate_smart_cache()
            self.load_assets_for_current_map(show_errors=False)
            self.mark_dirty()
            self.refresh_all()
            source_eras = sorted({pud.effective_era for pud in maps.values()})
            era_note = ", ".join(str(ERA_NAMES.get(era, era)) for era in source_eras)
            message = f"Combined four {source_w}×{source_h} maps into {new_w}×{new_h} using {target_name}."
            if len(source_eras) > 1 or source_eras[0] != target_era:
                message += f" Ignored source tilesets: {era_note}."
            if dark_fixed:
                message += f" Repaired {dark_fixed} dark-grass buildability cell(s)."
            self.status_var.set(message)
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=3, sticky="e", pady=(6, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text=f"Combine as {target_name}", command=apply_combine).pack(side="right", padx=4)
        dialog.wait_window()

    def transform_map_dialog(self):
        if not self.pud:
            return
        dialog = self._create_dialog(self)
        dialog.title("Rotate / Flip Entire Map")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)
        operation_var = tk.StringVar(value="Flip Horizontal")
        rebuild_var = tk.BooleanVar(value=True)
        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Transform:").grid(row=0, column=0, sticky="w", pady=8)
        ttk.Combobox(
            frame, state="readonly", textvariable=operation_var,
            values=("Rotate 90° Clockwise", "Rotate 90° Counter-Clockwise", "Rotate 180°", "Flip Horizontal", "Flip Vertical"),
            width=34,
        ).grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=8)
        ttk.Checkbutton(frame, text="Rebuild transition orientation from decoded game tiles", variable=rebuild_var).grid(row=1, column=0, columnspan=2, sticky="w", pady=8)
        ttk.Label(
            frame,
            text="Terrain, pathing grids, oil mask, start locations, resources, units, and buildings are transformed together. Buildings keep their normal sprite orientation.",
            wraplength=540, justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 14))

        def apply_transform():
            operation = operation_var.get()
            old_w, old_h = self.pud.dimensions
            old_terrain = self.pud.terrain
            old_materials = material_grid(old_terrain, self.atlas)
            terrain, new_w, new_h = transform_grid(old_terrain, old_w, old_h, operation)
            sqm, _, _ = transform_grid(self.pud.grid_words("SQM ", default=1), old_w, old_h, operation)
            regm, _, _ = transform_grid(self.pud.grid_words("REGM", default=0x4000), old_w, old_h, operation)
            oilm, _, _ = transform_grid(self.pud.grid_bytes("OILM", default=0), old_w, old_h, operation)
            units, _, _ = transform_units(self.pud.units, old_w, old_h, operation, self._object_footprint)
            if rebuild_var.get() and self.atlas:
                transformed_materials, _, _ = transform_grid(old_materials, old_w, old_h, operation)
                terrain = self._terrain_from_materials(transformed_materials, new_w, new_h)

            self.push_undo()
            self.pud.set_chunk("DIM ", struct.pack("<HH", new_w, new_h))
            self.pud.terrain = terrain
            self.pud.set_grid_words("SQM ", sqm)
            self.pud.set_grid_words("REGM", regm)
            self.pud.set_grid_bytes("OILM", oilm)
            self.pud.units = units
            if rebuild_var.get() and self.atlas:
                self._sync_movement_for_cells(terrain, {(x, y) for y in range(new_h) for x in range(new_w)}, force=True)
            self.selected_unit_indices.clear()
            self.selected_unit_index = None
            self._invalidate_smart_cache()
            self.mark_dirty()
            self.refresh_all()
            self.status_var.set(f"Applied {operation} to the entire map; new size {new_w}×{new_h}.")
            dialog.destroy()

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="e")
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right", padx=4)
        ttk.Button(buttons, text="Transform Map", command=apply_transform).pack(side="right", padx=4)
        dialog.wait_window()

    def auto_repair_objects_dialog(self):
        if not self.pud:
            return
        dialog = self._create_dialog(self)
        dialog.title("Auto-Repair Object Placement")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)
        scope_var = tk.StringVar(value="All objects")
        radius_var = tk.StringVar(value="24")
        delete_var = tk.BooleanVar(value=False)
        overlap_var = tk.BooleanVar(value=True)
        terrain_var = tk.BooleanVar(value=True)
        status_var = tk.StringVar(value="Scan to preview placement problems.")
        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text="Scope:").grid(row=0, column=0, sticky="w", pady=6)
        ttk.Combobox(frame, state="readonly", textvariable=scope_var, values=("All objects", "Current selection"), width=24).grid(row=0, column=1, sticky="ew", padx=(12, 0), pady=6)
        ttk.Label(frame, text="Maximum search radius:").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(frame, textvariable=radius_var, width=12).grid(row=1, column=1, sticky="w", padx=(12, 0), pady=6)
        ttk.Checkbutton(frame, text="Repair footprint overlaps", variable=overlap_var).grid(row=2, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Checkbutton(frame, text="Repair land / water placement", variable=terrain_var).grid(row=3, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Checkbutton(frame, text="Delete objects that cannot be repaired", variable=delete_var).grid(row=4, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Label(
            frame,
            text="Invalid objects are moved to the nearest legal tile in deterministic expanding rings. The whole repair is one Undo step.",
            wraplength=520, justify="left",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 10))
        ttk.Label(frame, textvariable=status_var, wraplength=520, justify="left").grid(row=6, column=0, columnspan=2, sticky="w", pady=8)

        def indices(unit_count):
            if scope_var.get() == "Current selection":
                return sorted(index for index in self.selected_unit_indices if 0 <= index < unit_count)
            return range(unit_count)

        def repair_checker(units):
            return PlacementChecker(
                self.pud, self.unit_names, units=units,
                check_overlap=overlap_var.get(), check_terrain=terrain_var.get(),
            )

        def scan():
            units = self.pud.units
            problems = repair_checker(units).findings(indices(len(units)))
            status_var.set(f"Found {len(problems):,} object(s) with placement problems in the selected scope.")
            return problems

        def repair():
            try:
                radius = int(radius_var.get(), 0)
            except ValueError:
                messagebox.showerror("Invalid radius", "Search radius must be a whole number.", parent=dialog)
                return
            if not 1 <= radius <= 256:
                messagebox.showerror("Invalid radius", "Search radius must be from 1 to 256.", parent=dialog)
                return
            working = self.pud.units
            original_count = len(working)
            checker = repair_checker(working)
            if checker.dimensions is None:
                status_var.set("Placement repair requires supported map dimensions.")
                return
            moved = 0
            unresolved: set[int] = set()
            for index in indices(original_count):
                unit = working[index]
                if checker.issue_for(unit, ignore_index=index) is None:
                    continue
                candidate = nearest_legal_position(
                    unit, lambda value: checker.issue_for(value, ignore_index=index), radius=radius,
                )
                if candidate is None:
                    unresolved.add(index)
                    continue
                working[index] = candidate
                moved += 1
            if not moved and not unresolved:
                status_var.set("No matching object placement problems were found.")
                return
            deleted = len(unresolved) if delete_var.get() else 0
            if moved or deleted:
                if deleted:
                    working = [unit for index, unit in enumerate(working) if index not in unresolved]
                unit_data = self.pud.require_chunk("UNIT").data
                trailing = bytes(unit_data[original_count * UnitRecord.STRUCT.size:])
                self.push_undo()
                self.pud.set_chunk("UNIT", b"".join(unit.to_bytes() for unit in working) + trailing)
                self.selected_unit_indices.clear()
                self.selected_unit_index = None
                self.mark_dirty()
                self.refresh_units_tree()
                self.refresh_map_render()
                self.refresh_map_stats()
                self.refresh_validation()
            remaining = len(unresolved) - deleted
            message = f"Moved {moved:,} object(s) to legal tiles; deleted {deleted:,}; unresolved {remaining:,}."
            status_var.set(message)
            self.status_var.set(message)

        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(buttons, text="Scan", command=scan).pack(side="left", padx=4)
        ttk.Button(buttons, text="Repair", command=repair).pack(side="left", padx=4)
        ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="right", padx=4)
        scan()
        dialog.wait_window()

    def bulk_object_tools_dialog(self):
        if not self.pud:
            return
        dialog = self._create_dialog(self)
        dialog.title("Bulk Object Tools")
        dialog.transient(self)
        dialog.geometry("900x820")
        dialog.minsize(780, 680)

        owner_var = tk.StringVar(value="Any owner")
        type_var = tk.StringVar(value="Any type")
        scope_var = tk.StringVar(value="All objects")
        resources_only_var = tk.BooleanVar(value=False)
        new_owner_var = tk.StringVar(value="0")
        amount_var = tk.StringVar(value="60000")
        minimum_var = tk.StringVar(value="25000")
        maximum_var = tk.StringVar(value="100000")
        seed_var = tk.StringVar(value=str(__import__('time').time_ns() & 0x7FFFFFFF))
        replacement_type_var = tk.StringVar(value="0x00 — " + self.unit_names.get(0, "Unknown / reserved"))
        arrange_var = tk.StringVar(value="Align Top")
        grid_columns_var = tk.StringVar(value="4")
        spacing_var = tk.StringVar(value="1")
        status_var = tk.StringVar(value="Set filters, then select or modify matching UNIT records.")

        shell = ttk.Frame(dialog, padding=14)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(1, weight=1)
        shell.columnconfigure(3, weight=1)
        owner_values = ("Any owner",) + tuple(str(i) for i in range(16))
        type_values = ("Any type",) + tuple(
            f"0x{type_id:02X} — {self.unit_names.get(type_id, 'Unknown / reserved')}" for type_id in range(256)
        )

        ttk.Label(shell, text="Scope:").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        ttk.Combobox(shell, state="readonly", textvariable=scope_var, values=("All objects", "Current selection"), width=24).grid(
            row=0, column=1, sticky="ew", padx=6, pady=6
        )
        ttk.Label(shell, text="Owner filter:").grid(row=0, column=2, sticky="w", padx=6, pady=6)
        ttk.Combobox(shell, state="readonly", textvariable=owner_var, values=owner_values, width=24).grid(
            row=0, column=3, sticky="ew", padx=6, pady=6
        )
        ttk.Label(shell, text="Type filter:").grid(row=1, column=0, sticky="w", padx=6, pady=6)
        ttk.Combobox(shell, state="readonly", textvariable=type_var, values=type_values, width=42).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=6, pady=6
        )
        ttk.Checkbutton(shell, text="Resource nodes only", variable=resources_only_var).grid(
            row=2, column=0, columnspan=4, sticky="w", padx=6, pady=6
        )

        def parse_type():
            text = type_var.get()
            if text == "Any type":
                return None
            return int(text.split()[0], 0)

        def filtered_indices():
            owner = None if owner_var.get() == "Any owner" else int(owner_var.get())
            indices = matching_unit_indices(
                self.pud.units,
                owner=owner,
                type_id=parse_type(),
                resources_only=resources_only_var.get(),
            )
            if scope_var.get() == "Current selection":
                selected = set(self.selected_unit_indices)
                indices = [index for index in indices if index in selected]
            return indices

        def update_count(*_args):
            try:
                count = len(filtered_indices())
                status_var.set(f"{count:,} object(s) match the current filters.")
            except Exception as exc:
                status_var.set(str(exc))

        def refresh_after_change(message):
            self.mark_dirty()
            self.refresh_units_tree()
            self.refresh_map_render()
            self.refresh_map_stats()
            self.refresh_validation()
            status_var.set(message)
            self.status_var.set(message)

        def select_matching():
            indices = filtered_indices()
            self._select_unit_indices(indices, primary=indices[0] if indices else None)
            status_var.set(f"Selected {len(indices):,} matching object(s).")

        def change_owner():
            indices = filtered_indices()
            try:
                owner = int(new_owner_var.get().strip(), 0)
            except ValueError:
                messagebox.showerror("Invalid owner", "New owner must be a whole number from 0 to 15.", parent=dialog)
                return
            if not 0 <= owner <= 15:
                messagebox.showerror("Invalid owner", "New owner must be from 0 to 15.", parent=dialog)
                return
            if not indices:
                return
            self.push_undo()
            units = list(self.pud.units)
            for index in indices:
                units[index].owner = owner
            self.pud.units = units
            refresh_after_change(f"Changed owner on {len(indices):,} object(s) to player {owner}.")

        def replace_type():
            indices = filtered_indices()
            if not indices:
                status_var.set("No matching objects.")
                return
            try:
                new_type = int(replacement_type_var.get().split()[0], 0)
            except Exception:
                messagebox.showerror("Invalid type", "Choose a replacement object type.", parent=dialog)
                return
            units = list(self.pud.units)
            changed = 0
            skipped = 0
            self.push_undo()
            for index in indices:
                old = units[index]
                candidate = UnitRecord(old.x, old.y, new_type, old.owner, old.data)
                # Validate against the original object list while ignoring this slot.
                self.pud.units = units
                issue = self._placement_issue(candidate, ignore_index=index)
                if issue:
                    skipped += 1
                    continue
                units[index] = candidate
                changed += 1
            self.pud.units = units
            if not changed:
                if self.undo_stack:
                    self.undo_stack.pop()
                status_var.set(f"No objects changed; {skipped:,} replacement(s) would be invalid.")
                return
            refresh_after_change(f"Replaced type on {changed:,} object(s); skipped {skipped:,} invalid placement(s).")

        def arrange_matching():
            indices = filtered_indices()
            if len(indices) < 2:
                status_var.set("At least two matching objects are required.")
                return
            try:
                spacing = max(0, int(spacing_var.get(), 0))
                columns = max(1, int(grid_columns_var.get(), 0))
            except ValueError:
                messagebox.showerror("Invalid arrangement", "Columns and spacing must be whole numbers.", parent=dialog)
                return
            units = list(self.pud.units)
            operation = arrange_var.get()
            selected = [units[index] for index in indices]
            candidates: dict[int, UnitRecord] = {}
            if operation == "Align Left":
                target = min(unit.x for unit in selected)
                candidates = {index: UnitRecord(target, units[index].y, units[index].type_id, units[index].owner, units[index].data) for index in indices}
            elif operation == "Align Right":
                edge = max(units[index].x + self._object_footprint(units[index].type_id)[0] for index in indices)
                candidates = {index: UnitRecord(edge - self._object_footprint(units[index].type_id)[0], units[index].y, units[index].type_id, units[index].owner, units[index].data) for index in indices}
            elif operation == "Align Bottom":
                edge = max(units[index].y + self._object_footprint(units[index].type_id)[1] for index in indices)
                candidates = {index: UnitRecord(units[index].x, edge - self._object_footprint(units[index].type_id)[1], units[index].type_id, units[index].owner, units[index].data) for index in indices}
            elif operation == "Distribute Horizontally":
                ordered = sorted(indices, key=lambda index: units[index].x)
                left = units[ordered[0]].x
                right = units[ordered[-1]].x
                step = (right - left) / max(1, len(ordered) - 1)
                candidates = {index: UnitRecord(round(left + position * step), units[index].y, units[index].type_id, units[index].owner, units[index].data) for position, index in enumerate(ordered)}
            elif operation == "Distribute Vertically":
                ordered = sorted(indices, key=lambda index: units[index].y)
                top = units[ordered[0]].y
                bottom = units[ordered[-1]].y
                step = (bottom - top) / max(1, len(ordered) - 1)
                candidates = {index: UnitRecord(units[index].x, round(top + position * step), units[index].type_id, units[index].owner, units[index].data) for position, index in enumerate(ordered)}
            elif operation == "Grid Formation":
                origin_x = min(unit.x for unit in selected)
                origin_y = min(unit.y for unit in selected)
                cell_w = max(self._object_footprint(unit.type_id)[0] for unit in selected) + spacing
                cell_h = max(self._object_footprint(unit.type_id)[1] for unit in selected) + spacing
                ordered = sorted(indices, key=lambda index: (units[index].y, units[index].x))
                for position, index in enumerate(ordered):
                    x = origin_x + (position % columns) * cell_w
                    y = origin_y + (position // columns) * cell_h
                    unit = units[index]
                    candidates[index] = UnitRecord(x, y, unit.type_id, unit.owner, unit.data)
            else:  # Align Top
                target = min(unit.y for unit in selected)
                candidates = {index: UnitRecord(units[index].x, target, units[index].type_id, units[index].owner, units[index].data) for index in indices}
            issue = self._group_placement_issue(candidates)
            if issue:
                status_var.set(f"Arrangement rejected: {issue}")
                return
            self.push_undo()
            for index, candidate in candidates.items():
                units[index] = candidate
            self.pud.units = units
            self._select_unit_indices(indices, primary=indices[0])
            refresh_after_change(f"Applied {operation} to {len(indices):,} object(s).")

        def set_resource_amount():
            indices = [index for index in filtered_indices() if self.pud.units[index].is_resource_node]
            try:
                amount = int(amount_var.get().strip(), 0)
                if amount < 0 or amount % RESOURCE_STEP:
                    raise ValueError
            except ValueError:
                messagebox.showerror(
                    "Invalid resource amount",
                    f"Amount must be zero or a multiple of {RESOURCE_STEP:,}.", parent=dialog,
                )
                return
            if not indices:
                status_var.set("No matching resource nodes.")
                return
            self.push_undo()
            units = list(self.pud.units)
            for index in indices:
                units[index].set_resource_amount(amount)
            self.pud.units = units
            refresh_after_change(f"Set {len(indices):,} resource node(s) to {amount:,}.")

        def randomize_resource_amounts():
            import random
            indices = [index for index in filtered_indices() if self.pud.units[index].is_resource_node]
            try:
                minimum = int(minimum_var.get().strip(), 0)
                maximum = int(maximum_var.get().strip(), 0)
                seed = int(seed_var.get().strip(), 0)
                if minimum < 0 or maximum < minimum:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid range", "Use a valid non-negative minimum, maximum, and seed.", parent=dialog)
                return
            low = (minimum + RESOURCE_STEP - 1) // RESOURCE_STEP
            high = maximum // RESOURCE_STEP
            if high < low:
                messagebox.showerror("Invalid range", f"Range must include at least one multiple of {RESOURCE_STEP:,}.", parent=dialog)
                return
            if not indices:
                status_var.set("No matching resource nodes.")
                return
            rng = random.Random(seed)
            self.push_undo()
            units = list(self.pud.units)
            for index in indices:
                units[index].data = rng.randint(low, high)
            self.pud.units = units
            refresh_after_change(
                f"Randomized {len(indices):,} resource node(s) from {low * RESOURCE_STEP:,} to {high * RESOURCE_STEP:,}."
            )

        def delete_matching():
            indices = filtered_indices()
            if not indices:
                return
            if not messagebox.askyesno("Delete matching objects", f"Delete {len(indices):,} matching object(s)?", parent=dialog):
                return
            self.push_undo()
            remove = set(indices)
            self.pud.units = [unit for index, unit in enumerate(self.pud.units) if index not in remove]
            self.selected_unit_indices.clear()
            self.selected_unit_index = None
            refresh_after_change(f"Deleted {len(indices):,} matching object(s).")

        filters = ttk.LabelFrame(shell, text="Matching objects")
        filters.grid(row=3, column=0, columnspan=4, sticky="ew", padx=6, pady=10)
        ttk.Button(filters, text="Count Matches", command=update_count).pack(side="left", padx=6, pady=8)
        ttk.Button(filters, text="Select Matches", command=select_matching).pack(side="left", padx=6, pady=8)
        ttk.Button(filters, text="Delete Matches", command=delete_matching).pack(side="left", padx=6, pady=8)

        owner_box = ttk.LabelFrame(shell, text="Change owner or object type")
        owner_box.grid(row=4, column=0, columnspan=4, sticky="ew", padx=6, pady=8)
        ttk.Label(owner_box, text="New owner 0–15:").grid(row=0, column=0, padx=6, pady=6)
        ttk.Entry(owner_box, textvariable=new_owner_var, width=10).grid(row=0, column=1, padx=6, pady=6)
        ttk.Button(owner_box, text="Apply Owner", command=change_owner).grid(row=0, column=2, padx=6, pady=6)
        ttk.Label(owner_box, text="Replacement type:").grid(row=1, column=0, padx=6, pady=6)
        ttk.Combobox(owner_box, state="readonly", textvariable=replacement_type_var, values=type_values[1:], width=46).grid(row=1, column=1, columnspan=2, sticky="ew", padx=6, pady=6)
        ttk.Button(owner_box, text="Replace Matching Types", command=replace_type).grid(row=1, column=3, padx=6, pady=6)
        owner_box.columnconfigure(1, weight=1)

        arrange_box = ttk.LabelFrame(shell, text="Align / distribute / formation")
        arrange_box.grid(row=5, column=0, columnspan=4, sticky="ew", padx=6, pady=8)
        ttk.Combobox(arrange_box, state="readonly", textvariable=arrange_var, values=("Align Left", "Align Right", "Align Top", "Align Bottom", "Distribute Horizontally", "Distribute Vertically", "Grid Formation"), width=28).grid(row=0, column=0, padx=6, pady=6)
        ttk.Label(arrange_box, text="Grid columns:").grid(row=0, column=1, padx=6, pady=6)
        ttk.Entry(arrange_box, textvariable=grid_columns_var, width=8).grid(row=0, column=2, padx=6, pady=6)
        ttk.Label(arrange_box, text="Spacing:").grid(row=0, column=3, padx=6, pady=6)
        ttk.Entry(arrange_box, textvariable=spacing_var, width=8).grid(row=0, column=4, padx=6, pady=6)
        ttk.Button(arrange_box, text="Apply Arrangement", command=arrange_matching).grid(row=0, column=5, padx=6, pady=6)

        amount_box = ttk.LabelFrame(shell, text="Resource amounts")
        amount_box.grid(row=6, column=0, columnspan=4, sticky="ew", padx=6, pady=8)
        ttk.Label(amount_box, text="Exact amount:").grid(row=0, column=0, padx=6, pady=6)
        ttk.Entry(amount_box, textvariable=amount_var, width=14).grid(row=0, column=1, padx=6, pady=6)
        ttk.Button(amount_box, text="Set Exact Amount", command=set_resource_amount).grid(row=0, column=2, padx=6, pady=6)
        ttk.Label(amount_box, text="Random minimum:").grid(row=1, column=0, padx=6, pady=6)
        ttk.Entry(amount_box, textvariable=minimum_var, width=14).grid(row=1, column=1, padx=6, pady=6)
        ttk.Label(amount_box, text="Maximum:").grid(row=1, column=2, padx=6, pady=6)
        ttk.Entry(amount_box, textvariable=maximum_var, width=14).grid(row=1, column=3, padx=6, pady=6)
        ttk.Label(amount_box, text="Seed:").grid(row=2, column=0, padx=6, pady=6)
        ttk.Entry(amount_box, textvariable=seed_var, width=14).grid(row=2, column=1, padx=6, pady=6)
        ttk.Button(amount_box, text="Randomize Matching Resources", command=randomize_resource_amounts).grid(
            row=2, column=2, columnspan=2, sticky="ew", padx=6, pady=6
        )

        ttk.Label(shell, textvariable=status_var, wraplength=820, justify="left").grid(
            row=7, column=0, columnspan=4, sticky="w", padx=6, pady=10
        )
        ttk.Button(shell, text="Close", command=dialog.destroy).grid(row=8, column=3, sticky="e", padx=6, pady=10)
        for variable in (owner_var, type_var, scope_var, resources_only_var):
            variable.trace_add("write", update_count)
        update_count()

    def _audit_grid_complete(self, tag: str, dimensions: tuple[int, int]) -> bool:
        chunk = self.pud.get_chunk(tag)
        width, height = dimensions
        return chunk is not None and len(chunk.data) >= width * height * 2

    def _collect_placement_findings(self) -> list[PlacementFinding]:
        if not self.pud:
            return []
        checker = PlacementChecker(self.pud, self.unit_names)
        dimensions = checker.dimensions
        if dimensions is None:
            raise PUDFormatError("Placement checks require supported map dimensions.")
        checker.check_terrain = self._audit_grid_complete("REGM", dimensions)
        return checker.findings()

    def _build_map_audit_text(self, findings: list[PlacementFinding] | None = None) -> str:
        if not self.pud:
            return "No map is open."
        dimensions = PlacementChecker(self.pud, self.unit_names).dimensions
        units = self.pud.units
        totals = resource_totals(units)
        owner_counts = Counter(unit.owner for unit in units)
        type_counts = Counter(unit.type_id for unit in units)
        start_counts = Counter(unit.owner for unit in units if unit.type_id in (0x5E, 0x5F))
        if findings is None:
            findings = self._collect_placement_findings() if dimensions is not None else []
        lines = [
            f"PUD STUDIO {APP_VERSION} — MAP AUDIT",
            "=" * 54,
            f"Description: {self.pud.description}",
        ]
        if dimensions is not None:
            width, height = dimensions
            lines.append(f"Dimensions: {width} x {height} ({width * height:,} cells)")
        else:
            lines.append("Map dimensions are unavailable or outside the supported range.")
        lines.append(f"Units / buildings: {len(units):,}")

        materials = None
        if dimensions is not None and self._audit_grid_complete("MTXM", dimensions):
            terrain = self.pud.terrain
            materials = material_grid(terrain, self.atlas)
            terrain_counts = Counter(materials)
            regions = connected_region_sizes(materials, width, height)
            walkable = sum(terrain_counts.get(name, 0) for name in ("light_ground", "dark_ground"))
            water = sum(terrain_counts.get(name, 0) for name in ("light_water", "dark_water"))
            blocked = sum(terrain_counts.get(name, 0) for name in ("forest", "mountains", "human_wall", "orc_wall"))
            largest_region = regions[0] if regions else 0
            connectivity_percent = 100.0 * largest_region / walkable if walkable else 0.0
            lines.extend([f"Unique tile IDs: {len(set(terrain)):,}", "", "TERRAIN MATERIALS"])
            for name, count in sorted(terrain_counts.items(), key=lambda item: (-item[1], item[0])):
                lines.append(f"  {name:18s} {count:8,d}  {100.0 * count / (width * height):6.2f}%")
            lines.extend([
                "",
                "PLAYABILITY",
                f"  Walkable ground cells: {walkable:,}",
                f"  Water cells: {water:,}",
                f"  Blocking feature cells: {blocked:,}",
                f"  Walkable regions: {len(regions):,}",
                f"  Largest walkable region: {largest_region:,} cells ({connectivity_percent:.1f}% of walkable ground)",
                f"  Five largest regions: {', '.join(str(value) for value in regions[:5]) or 'none'}",
            ])
        else:
            lines.extend(["", "TERRAIN MATERIALS", "  Terrain analysis requires supported dimensions and a complete MTXM layer."])
        lines.extend([
            "",
            "RESOURCES",
            f"  Resource nodes: {totals['resource_nodes']:,}",
            f"  Total gold: {totals['gold']:,}",
            f"  Total oil: {totals['oil']:,}",
        ])
        if materials is not None:
            fairness = start_fairness_metrics(units, materials, width, height)
            gold_spread = fairness_spread(fairness, "nearest_gold")
            forest_spread = fairness_spread(fairness, "forest_tiles")
            build_spread = fairness_spread(fairness, "buildable_tiles")
            lines.extend([
                "",
                "START FAIRNESS",
                f"  Start records analyzed: {len(fairness):,}",
                f"  Nearest-gold distance range: {gold_spread[0]:.2f} to {gold_spread[1]:.2f} (spread {gold_spread[2]:.2f})",
                f"  Nearby forest range: {forest_spread[0]:.0f} to {forest_spread[1]:.0f} tiles (spread {forest_spread[2]:.0f})",
                f"  Nearby buildable range: {build_spread[0]:.0f} to {build_spread[1]:.0f} tiles (spread {build_spread[2]:.0f})",
            ])
            for row in fairness:
                oil_text = "none" if float(row["nearest_oil"]) < 0 else f"{row['nearest_oil']:.2f}"
                gold_text = "none" if float(row["nearest_gold"]) < 0 else f"{row['nearest_gold']:.2f}"
                lines.append(
                    f"  P{int(row['owner']):02d} start ({int(row['x'])},{int(row['y'])})  "
                    f"goldDist={gold_text} oilDist={oil_text} localGold={int(row['local_gold']):,} "
                    f"forest={int(row['forest_tiles'])} buildable={int(row['buildable_tiles'])} water={int(row['water_tiles'])}"
                )
        lines.extend(["", "OBJECTS BY OWNER"])
        for owner, count in sorted(owner_counts.items()):
            lines.append(f"  Player {owner:2d}: {count:5,d} objects; {start_counts.get(owner, 0)} start location(s)")
        lines.extend(["", "MOST COMMON OBJECT TYPES"])
        for type_id, count in type_counts.most_common(20):
            lines.append(f"  0x{type_id:02X}  {count:5,d}  {self.unit_names.get(type_id, 'Unknown / reserved')}")
        lines.extend(["", "PLACEMENT CHECKS"])
        if dimensions is None:
            lines.append("  Placement checks require supported map dimensions.")
        else:
            udta = self.pud.get_chunk("UDTA")
            if not self._audit_grid_complete("REGM", dimensions) or udta is None or len(udta.data) != UDTAData.SIZE:
                lines.append("  Land / water checks require complete REGM and UDTA layers.")
            lines.append(f"  Objects with a detected issue: {len(findings):,}")
            for finding in findings:
                unit = finding.unit
                lines.append(f"  #{finding.unit_index} 0x{unit.type_id:02X} at ({unit.x},{unit.y}): {finding.message}")
        lines.extend([
            "",
            "STRUCTURAL VALIDATION",
            *[f"  {issue}" for issue in self.pud.validate()],
        ])
        return "\n".join(lines)

    def map_audit_dialog(self):
        if not self.pud:
            return
        existing = getattr(self, "_map_audit_window", None)
        if existing is not None:
            dialog, refresh_report = existing
            if dialog.winfo_exists():
                dialog.deiconify()
                dialog.lift()
                refresh_report()
                return

        dialog = self._create_dialog(self)
        dialog.title("Map Audit Report")
        dialog.geometry("1000x780")
        dialog.minsize(760, 560)
        toolbar = ttk.Frame(dialog)
        toolbar.pack(fill="x", padx=8, pady=8)
        tabs = ttk.Notebook(dialog)
        tabs.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        issues_tab = ttk.Frame(tabs)
        report_tab = ttk.Frame(tabs)
        tabs.add(issues_tab, text="Placement Issues")
        tabs.add(report_tab, text="Full Report")

        filters = ttk.Frame(issues_tab, padding=(6, 7))
        filters.pack(fill="x")
        search_var = tk.StringVar(master=dialog)
        category_var = tk.StringVar(master=dialog, value="All categories")
        ttk.Label(filters, text="Search").pack(side="left", padx=(0, 5))
        ttk.Entry(filters, textvariable=search_var, width=27).pack(side="left", padx=(0, 12))
        ttk.Label(filters, text="Category").pack(side="left", padx=(0, 5))
        category_filter = ttk.Combobox(
            filters, textvariable=category_var, width=20, state="readonly",
        )
        category_filter.pack(side="left")

        issue_footer = ttk.Frame(issues_tab, padding=(6, 6))
        issue_footer.pack(side="bottom", fill="x")
        issue_detail_var = tk.StringVar(master=dialog)
        ttk.Label(
            issue_footer, textvariable=issue_detail_var, wraplength=520, justify="left", anchor="w",
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        issue_list = ttk.Frame(issues_tab)
        issue_list.pack(fill="both", expand=True, padx=6)
        columns = {
            "record": ("Record", 67, False),
            "object": ("Object", 158, False),
            "player": ("Player", 67, False),
            "tile": ("Tile", 90, False),
            "category": ("Category", 115, False),
            "issue": ("Issue", 360, True),
        }
        tree = ttk.Treeview(issue_list, columns=tuple(columns), show="headings", selectmode="browse")
        issue_vbar = ttk.Scrollbar(issue_list, orient="vertical", command=tree.yview)
        issue_hbar = ttk.Scrollbar(issue_list, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=issue_vbar.set, xscrollcommand=issue_hbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        issue_vbar.grid(row=0, column=1, sticky="ns")
        issue_hbar.grid(row=1, column=0, sticky="ew")
        issue_list.rowconfigure(0, weight=1)
        issue_list.columnconfigure(0, weight=1)

        text = tk.Text(report_tab, wrap="none", font=("Consolas", 10), state="disabled")
        vbar = ttk.Scrollbar(report_tab, orient="vertical", command=text.yview)
        hbar = ttk.Scrollbar(report_tab, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
        text.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        report_tab.rowconfigure(0, weight=1)
        report_tab.columnconfigure(0, weight=1)

        status_var = tk.StringVar(master=dialog)
        ttk.Label(dialog, textvariable=status_var, style="Status.TLabel", anchor="w").pack(fill="x")
        findings = {}
        scanned_map = None
        scanned_bytes = None
        full_report = ""
        scan_error = ""
        report_error = ""
        sort_column = "record"
        sort_reverse = False

        def object_label(finding):
            unit = finding.unit
            return self.unit_names.get(unit.type_id, f"Type 0x{unit.type_id:02X}")

        sort_keys = {
            "record": lambda item: item.unit_index,
            "object": lambda item: object_label(item).casefold(),
            "player": lambda item: item.unit.owner,
            "tile": lambda item: (item.unit.x, item.unit.y),
            "category": lambda item: item.rule.casefold(),
            "issue": lambda item: item.message.casefold(),
        }

        def selected_finding():
            selected = tree.selection()
            return findings.get(selected[0]) if selected else None

        def update_selection(_event=None):
            finding = selected_finding()
            show_button.state(["!disabled"] if finding else ["disabled"])
            issue_detail_var.set(finding.message if finding else "")

        def update_rows(*_args):
            selection = tree.selection()
            tree.delete(*tree.get_children())
            category = category_var.get()
            terms = search_var.get().casefold().split()
            visible = 0
            for finding in sorted(findings.values(), key=sort_keys[sort_column], reverse=sort_reverse):
                if category != "All categories" and category != finding.rule:
                    continue
                unit = finding.unit
                values = (
                    f"#{finding.unit_index}", object_label(finding),
                    f"P{unit.owner + 1}", f"{unit.x}, {unit.y}", finding.rule, finding.message,
                )
                if terms:
                    searchable = " ".join((*values, f"0x{unit.type_id:02X}", f"{unit.x},{unit.y}")).casefold()
                    if not all(term in searchable for term in terms):
                        continue
                tree.insert("", "end", iid=str(finding.unit_index), values=values)
                visible += 1
            if selection and tree.exists(selection[0]):
                tree.selection_set(selection[0])
                tree.see(selection[0])
            update_selection()
            if scan_error or report_error:
                status_var.set(scan_error or report_error)
            elif findings:
                status_var.set(f"Showing {visible:,} of {len(findings):,} placement issues.")
            else:
                status_var.set("No placement issues found.")

        def set_sort(column):
            nonlocal sort_column, sort_reverse
            tree.heading(sort_column, text=columns[sort_column][0])
            sort_reverse = column == sort_column and not sort_reverse
            sort_column = column
            direction = "↓" if sort_reverse else "↑"
            tree.heading(column, text=f"{columns[column][0]} {direction}")
            update_rows()

        for column, (label, width, stretch) in columns.items():
            tree.heading(column, text=label, command=lambda key=column: set_sort(key))
            tree.column(
                column, width=width, minwidth=width if not stretch else 200, stretch=stretch,
                anchor="center" if column in {"record", "player", "tile"} else "w",
            )
        tree.heading("record", text="Record ↑")

        def show_on_map(_event=None):
            finding = selected_finding()
            if not finding:
                return "break"
            if self.pud is not scanned_map or self.pud.to_bytes() != scanned_bytes:
                status_var.set("The map changed. Refresh the audit before opening a finding.")
                return "break"
            dialog.withdraw()
            self.focus_map_object(finding.unit_index)
            return "break"

        def open_clicked_finding(event):
            row = tree.identify_row(event.y)
            if row and tree.identify_region(event.x, event.y) == "cell":
                tree.selection_set(row)
                return show_on_map()

        show_button = ttk.Button(issue_footer, text="Show on Map", command=show_on_map)
        show_button.pack(side="right")
        tree.bind("<<TreeviewSelect>>", update_selection)
        tree.bind("<Return>", show_on_map)
        tree.bind("<Double-Button-1>", open_clicked_finding)
        search_var.trace_add("write", update_rows)
        category_filter.bind("<<ComboboxSelected>>", update_rows)

        def refresh_report():
            nonlocal scanned_map, scanned_bytes, full_report, scan_error, report_error
            previous_map, previous_bytes = scanned_map, scanned_bytes
            scanned_map = self.pud
            scanned_bytes = None
            findings.clear()
            scan_error = report_error = ""
            try:
                if scanned_map is None:
                    raise PUDFormatError("No map is open.")
                findings.update(
                    (str(finding.unit_index), finding)
                    for finding in self._collect_placement_findings()
                )
                scanned_bytes = scanned_map.to_bytes()
            except (ValueError, struct.error) as exc:
                findings.clear()
                scan_error = f"Could not check placements. {exc}"
            if scanned_map is not previous_map or scanned_bytes != previous_bytes:
                tree.selection_remove(*tree.selection())
            try:
                full_report = self._build_map_audit_text(findings=list(findings.values()))
            except (ValueError, struct.error) as exc:
                full_report = ""
                report_error = f"Could not build the full report. {exc}"

            categories = ("All categories", *sorted({finding.rule for finding in findings.values()}))
            category_filter.configure(values=categories)
            if category_var.get() not in categories:
                category_var.set(categories[0])
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", full_report or report_error)
            text.configure(state="disabled")
            state = ["!disabled"] if full_report else ["disabled"]
            copy_button.state(state)
            save_button.state(state)
            update_rows()

        def copy_report():
            self.clipboard_clear()
            self.clipboard_append(full_report)
            status_var.set("Copied the full report.")

        def save_report():
            path = filedialog.asksaveasfilename(
                parent=dialog, defaultextension=".txt", filetypes=(("Text report", "*.txt"), ("All files", "*.*"))
            )
            if path:
                try:
                    Path(path).write_text(full_report, encoding="utf-8")
                except OSError as exc:
                    messagebox.showerror("Could not save report", str(exc), parent=dialog)
                else:
                    status_var.set(f"Saved {Path(path).name}.")

        def close_dialog(_event=None):
            self._map_audit_window = None
            dialog.destroy()
            return "break"

        ttk.Button(toolbar, text="Refresh", command=refresh_report).pack(side="left", padx=4)
        copy_button = ttk.Button(toolbar, text="Copy Report", command=copy_report)
        copy_button.pack(side="left", padx=4)
        save_button = ttk.Button(toolbar, text="Save Report", command=save_report)
        save_button.pack(side="left", padx=4)
        ttk.Button(toolbar, text="Close", command=close_dialog).pack(side="right", padx=4)
        dialog.protocol("WM_DELETE_WINDOW", close_dialog)
        dialog.bind("<Escape>", close_dialog)
        self._map_audit_window = (dialog, refresh_report)
        refresh_report()

    def repair_tree_rock_flags(self):
        if not self.pud:
            return
        width, height = self.pud.dimensions
        terrain = self.pud.terrain
        sqm = self.pud.grid_words("SQM ", default=1)
        regm = self.pud.grid_words("REGM", default=0x4000)

        changed = 0
        forest_count = 0
        rock_count = 0
        cleared_stale = 0
        special_regions = {0xFEFF, 0xFDFF, 0xFFFE, 0xFFFD}

        for index, tile_id in enumerate(terrain):
            expected_sqm, expected_regm = GameTileset.movement_values_for_tile(tile_id)
            is_forest = expected_regm == 0xFFFE
            is_rock = expected_regm == 0xFFFD
            if is_forest:
                forest_count += 1
            elif is_rock:
                rock_count += 1

            if is_forest or is_rock:
                if sqm[index] != expected_sqm or regm[index] != expected_regm:
                    sqm[index] = expected_sqm
                    regm[index] = expected_regm
                    changed += 1
            elif regm[index] in special_regions:
                # Remove stale tree/rock labels left behind when terrain was
                # repainted without synchronizing neighboring transition cells.
                regm[index] = 0x4000
                if sqm[index] == 0x0081:
                    sqm[index] = 0x0001
                changed += 1
                cleared_stale += 1

        if not changed:
            messagebox.showinfo(
                "Tree / rock flags",
                f"No repairs were needed.\n\nForest cells: {forest_count:,}\nRock cells: {rock_count:,}",
            )
            return

        self.push_undo()
        self.pud.set_grid_words("SQM ", sqm)
        self.pud.set_grid_words("REGM", regm)
        self.mark_dirty()
        self.refresh_chunks_tree()
        if self.layer_combo.get() in {"SQM Pathing", "Region Map", "Buildability"}:
            self.refresh_map_render()
        messagebox.showinfo(
            "Tree / rock flags repaired",
            f"Repaired {changed:,} map cells.\n\n"
            f"Forest gameplay cells: {forest_count:,}\n"
            f"Rock gameplay cells: {rock_count:,}\n"
            f"Stale special regions cleared: {cleared_stale:,}",
        )

    def rebuild_sqm_passable(self):
        if not self.pud:
            return
        if not messagebox.askyesno("Rebuild SQM", "Replace the entire SQM pathing grid with value 1? This is experimental."):
            return
        self.push_undo()
        width, height = self.pud.dimensions
        self.pud.set_grid_words("SQM ", [1] * (width * height))
        self.mark_dirty()
        self.refresh_chunks_tree()
        if self.layer_combo.get() == "SQM Pathing":
            self.refresh_map_render()

    # ------------------------------------------------------------------
    # Misc
    # ------------------------------------------------------------------

    def show_about(self):
        dialog = self._create_dialog(self)
        dialog.title("About PUD Studio")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        frame = ttk.Frame(dialog, padding=22)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="PUD Studio", style="Title.TLabel", font=("TkDefaultFont", 16, "bold")).pack(anchor="w")
        ttk.Label(frame, text=f"Version {APP_VERSION} — {APP_CHANNEL}", style="Muted.TLabel").pack(anchor="w", pady=(2, 14))
        ttk.Label(
            frame,
            text=(
                "A Warcraft II PUD map editor and reverse-engineering workbench with Remastered HD terrain and object rendering, "
                "smart terrain tools, image-to-map conversion, procedural generation, object editing, player data, UDTA/UGRD editing, "
                "validation, repair tools, map auditing, and lossless PUD round trips."
            ),
            wraplength=560, justify="left",
        ).pack(anchor="w")
        ttk.Label(
            frame,
            text=(
                "Warcraft and Warcraft II are trademarks of Blizzard Entertainment. PUD Studio is an independent community tool and "
                "uses the Warcraft II installation configured by the user for compatible game display data."
            ),
            style="Muted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(14, 14))
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Open User Guide", command=lambda: self.open_help()).pack(side="left")
        ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="right")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.wait_window()

    def on_exit(self):
        if self.confirm_discard():
            self.destroy()


def main():
    app = PUDStudio()
    if app.winfo_exists():
        app.protocol("WM_DELETE_WINDOW", app.on_exit)
        app.mainloop()


if __name__ == "__main__":
    main()
