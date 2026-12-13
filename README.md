# PUD Studio 0.42 Professional Beta

[Download the latest Windows release](https://github.com/WC2Wilson/pud-studio/releases/latest).

PUD Studio is a professional Warcraft II `.PUD` map editor and map-development workbench. It is designed for normal map editing, advanced terrain work, custom map sizes, procedural map generation, unit/building placement, player setup, map repair, validation, and low-level PUD data editing.

The editor can display Warcraft II Remastered terrain and unit/building graphics by reading them from **your own installed game folder**.

## What you can do

- Create and edit Warcraft II PUD maps.
- Use independent map width and height from **1 through 256**.
- Paint terrain with Smart Terrain, Solid Material, or exact Raw Tile/MTXM editing.
- Place, select, move, duplicate, delete, and inspect units and buildings.
- Edit player ownership, starting resources, and AI profiles.
- View buildability, pathing, oil, region, attack-range, sight-range, and AI-range overlays.
- Generate realistic Warcraft II worlds with players, bases, roads/routes, forests, mountains, mines, oil, rivers, scenery, and fairness checks.
- Convert a picture into a playable Warcraft II map.
- Resize, crop, pad, scale, rotate, flip, combine, decorate, and repair maps.
- Edit UDTA unit data and UGRD upgrade data.
- Inspect or edit raw PUD chunks while preserving unknown data.
- Validate a map before saving or testing it in Warcraft II.
- Copy a full-resolution map image to the Windows clipboard (Ctrl+Shift+C), with optional clean artwork mode.
- Switch between all four tilesets with safe visual-variant conversion.

---

# Installation

## World generator

The default Classic BNE Battlefield preset creates 128 x 128 eight-player maps with eight starting mines and twelve expansion mines. Playable Skirmish remains available for prebuilt economy bases. The preview checks final terrain and building footprints, and prioritizes candidates with fewer critical playability issues.

Use Generate World, choose a preset and size, choose Fast / Balanced / Best, then Preview & Generate. Review the map, fairness metrics, resource markers and warnings before applying. Stop cancels after the current pass. Compact light-mud shorelines are enabled by default.

## Portable Windows ZIP (recommended)

Download the Windows x86 ZIP from Releases, extract the entire archive, and double-click `PUDStudio.exe`. Keep the `Help` folder beside the executable. No Python installation is required.

## Windows quick install from source

1. Download or clone this repository.
2. Extract it to a normal writable folder. Do **not** run it from inside a ZIP preview.
3. Double-click:

```text
INSTALL_AND_RUN_WINDOWS.bat
```

The installer sets up the required Python packages and starts PUD Studio.

After the first setup, start the editor with:

```text
run_pudstudio.bat
```

You can also launch it manually with Python:

```text
py -3 run_pudstudio.py
```

## Requirements

- Windows 10/11 recommended
- Python 3
- Packages listed in `requirements.txt`
- Warcraft II Remastered installation only if you want Remastered terrain/unit/building graphics in the editor

---

# First-time setup

When PUD Studio opens for the first time:

1. Open **Game Assets**.
2. Choose **Configure Warcraft II Game Folder**.
3. Select the Warcraft II Remastered **x86** game folder.

A common install location is:

```text
C:\Program Files (x86)\Warcraft II Remastered\x86
```

PUD Studio reads compatible display assets from that folder. The game does not need to be running while you edit maps.

Without a configured game folder, the editor displays terrain colors and object markers. Smart Terrain uses solid material tiles in this mode. Configure the game folder to use automatic terrain transitions and display the original artwork.

---

# Basic map-editing workflow

## 1. Create a new map or open an existing PUD

Use the command bar at the top of the window:

- **New** — create a new map.
- **Open** — open an existing `.pud`.
- **Save** — save the current map.
- **Undo / Redo** — undo or restore edits.
- **Generate** — open the realistic-world generator.
- **Validate** — open the report for the current map.
- **Help** — open the complete offline manual.

For important maps, keep an untouched backup before major edits.

## 2. Edit terrain

Press **Ctrl+1** or choose the **Terrain** editing mode.

PUD Studio provides three main terrain-placement styles:

### Smart Terrain

Use this for normal map painting. Choose a terrain type/material and paint on the map. PUD Studio selects compatible transition tiles so shorelines, forests, mountains, dirt, grass, and other terrain connect correctly.

### Solid Material

Use this when you want to paint a consistent terrain material over an area without manually choosing each transition tile.

### Raw Tile

Use this when you need exact MTXM tile control. This is the advanced mode for placing specific Warcraft II map-tile IDs directly.

Useful terrain tools include:

- Brush painting
- Fill
- Rectangle
- Tile picker
- Natural variants
- Terrain repair
- Material replacement
- Decoration tools

While painting, the live HUD can show the cursor coordinates, MTXM tile ID, SQM gameplay class, and object information. The brush-footprint preview shows what will be changed before you paint.

Drag to paint a continuous stroke. One Undo reverses the whole stroke. Use **Fit Map** beside the zoom selector to see the full map, or drag with the middle mouse button to pan.

Press **Ctrl+L** to go to a tile by its zero-based X and Y coordinates. The editor marks the tile at your current zoom.

### Copy a terrain region

1. Choose **Select Region** under **Terrain Region** and drag over the tiles to copy.
2. Click **Copy** or press **Ctrl+C**. The clipboard stores the exact terrain, movement, region, and oil data for those tiles.
3. Click **Paste** or press **Ctrl+V**, then move the pointer to preview the footprint. Click once to stamp the region. Repeat as needed, or press **Esc** to finish. Each stamp has its own Undo step.

The clipboard stays available when you open another map. The destination must use the same effective tileset and have room for the entire rectangle. Use the **Units & Buildings** tools to copy objects.

## 3. Place units and buildings

Press **Ctrl+2** or switch to **Units & Buildings**.

1. Choose a player/owner.
2. Search or browse the object palette.
3. Select the unit or building you want.
4. Click the map to place it.

To edit existing objects:

- Click an object to select it.
- Drag selected objects to move them.
- Use multi-select for groups.
- Copy/paste, duplicate, or delete selected objects.
- In **Object List**, search by name or type ID and filter by owner. Use **Edit Objects on Map** to go to the selected record. Selecting an object on the map reveals its row if a filter would hide it.

Placement checks cover map bounds, overlap, and land or water requirements. Town Hall-class buildings and gold mines need at least three clear tiles between their footprints. Flying units and ships start on even columns and rows, while oil patches start on odd columns and rows. Use **Tools → Map Audit Report** to find these placement problems on an existing map.

## 4. Configure players

Open the **Players** section to set map-player information such as:

- Player ownership/setup
- Starting gold
- Starting lumber
- Starting oil
- AI/profile settings where supported

When building a multiplayer map, verify every intended player has a legal start location, resources, and usable space around the starting base.

## 5. Check buildability and ranges

PUD Studio can display gameplay overlays directly on the map.

### Buildability overlay

Shows areas where structures can or cannot be placed according to the map data.

### Selected unit/building ranges

Select a unit or building to visualize values from the map's current UDTA data:

- Attack range
- Sight/unmask range
- Player/human AI range
- Computer AI range

This is useful for tower placement, defensive layouts, custom unit testing, and checking whether edited UDTA values match the map design.

## 6. Validate the map

Press **F5** or click **Validate** to open the report with error and warning counts.

Validation and audit tools can help find problems such as:

- Invalid or suspicious terrain data
- Bad object placement
- Broken map dimensions/layers
- Terrain/gameplay mismatches
- Resource/start-area problems
- Data that may need repair

Fix important validation problems before distributing the map.

Use **Map Audit** or **Shift+F5** to review placement issues. Search or filter the list by issue type, then select a row and choose **Show on Map** to locate the object. Records with coordinates outside the map open in **Object List**. Refresh the audit after editing to review the current map. The **Full Report** tab includes terrain, resources, start fairness, and structural checks and can be copied or saved as text.

## 7. Save and test in Warcraft II

Use **Save As** the first time you make major changes so the original map stays untouched.

After saving:

1. Put the map in the correct Warcraft II map folder.
2. Start the exact game/runtime configuration you intend players to use.
3. Test starts, resources, pathing, building placement, combat, minimap behavior, and win/loss conditions.

A map that validates structurally still needs real in-game testing.

---

# Generate a realistic Warcraft II world

Press **Ctrl+G** or click **Generate**.

The generator can create complete playable worlds instead of simple random noise. Depending on the selected options it can generate:

- 1–8 player starts
- Starting bases
- Gold mines
- Oil resources
- Forest regions
- Mountain/rock regions
- Rivers and coastlines
- Routes between important areas
- Clearings around bases/resources
- Scenery and landmarks
- Critters and ruins
- Fairness-aware layouts

Important controls include:

### Generation style

Choose the general world style/preset. **Natural World** is intended for more organic layouts.

### World Realism

Higher values reduce isolated terrain noise, smooth unnatural shapes, and form more believable terrain regions.

### Biome Cohesion

Higher values encourage forests, mountains, and other terrain to form larger coherent regions instead of scattered single tiles.

### Protected gameplay areas

The generator protects important areas such as player starts, Town Hall exits, mine access, route corridors, and legal shoreline transitions.

### Quality selection

Generation can evaluate multiple candidate layouts and select a better result based on playability/fairness checks.

Always validate and playtest a generated map before release.

---

# Picture → Playable Map

PUD Studio can use an image as the starting point for a Warcraft II map.

Typical workflow:

1. Open **Picture → Playable Map**.
2. Select an image.
3. Choose the target map dimensions.
4. Configure how image colors/regions map to Warcraft II terrain pools.
5. Select the gameplay-safety profile.
6. Generate the PUD.
7. Inspect terrain transitions and repair problem areas.
8. Add players, resources, units, and gameplay objects as needed.
9. Validate and test the result in-game.

The goal is a playable Warcraft II interpretation of an image, not a literal pixel-for-pixel screenshot conversion.

---

# Resize and transform maps

PUD Studio includes several whole-map tools:

- **Resize / Crop / Pad Map** — change dimensions while preserving selected content.
- **Scale a PUD File** — enlarge or reduce a map layout.
- **Combine Four Maps (2×2)** — assemble four maps into one larger layout.
- **Rotate / Flip Entire Map** — transform the complete map.
- **Decorate Solid Terrain** — add natural visual variation.
- **Replace Terrain Material** — replace one terrain material with another.
- **Bulk Object Tools** — manipulate many units/buildings at once.
- **Auto-Repair Object Placement** — attempt to correct invalid placements.

After any large transformation, run **Validate** and inspect important areas manually.

---

# Advanced map data

## UDTA — Unit Data

The UDTA editor exposes supported unit/building values such as:

- Stats and costs
- Geometry/footprint information
- Attack and sight ranges
- Behavior-related values
- Graphics-table references

Changes stored in a map's UDTA data apply to that map where supported by Warcraft II.

## UGRD — Upgrade Data

Use the UGRD editor for supported upgrade-related values stored in the PUD.

## Raw Chunk Workbench

For advanced editing, the raw chunk workbench lets you inspect map chunks and raw bytes while preserving data that PUD Studio does not need to reinterpret.

Use this mode carefully and keep backups.

---

# Map sizes and compatibility

PUD Studio can edit independent width/height values from **1 through 256**.

Standard Warcraft II installations do not automatically support every extended or rectangular map size. Creating a large map and running that map are two separate requirements.

For example:

- Standard-size maps can be used with the normal compatible game runtime.
- Extended maps such as 256×256 require compatible runtime support.
- Rectangular/experimental dimensions require a runtime that explicitly supports those dimensions.

Always test the finished map with the exact Warcraft II version/mod/runtime your players will use.

---

# Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+1` | Terrain mode |
| `Ctrl+2` | Units & Buildings mode |
| `Ctrl+G` | Generate World |
| `Ctrl+L` | Go to a tile by X and Y coordinates |
| `F5` | Open the updated validation report |
| `Shift+F5` | Open Map Audit |
| `Ctrl + Mouse Wheel` | Zoom around the pointer |
| `Shift + Mouse Wheel` | Horizontal pan |
| `Middle Mouse Drag` | Pan the map |
| `F1` | Open Help |

---

# Troubleshooting

## “Tileset unavailable”

Configure the Warcraft II game folder under **Game Assets** and confirm the selected installation contains the expected game data.

## Unit/building thumbnails are missing

Reconfigure the Warcraft II game folder and restart PUD Studio if needed.

## A generated map blocks a base or resource

Run validation, inspect protected start/resource areas, and regenerate with stronger gameplay protection or lower terrain density around starts.

## A map saves but Warcraft II will not load it

Check:

- Map dimensions are supported by your runtime.
- Required PUD layers/chunks are valid.
- The map is in the correct Warcraft II map folder.
- Extended maps are being tested with the matching large-map runtime/plugin.

## Unexpected crash

The newest PUD Studio crash log is normally stored under:

```text
%USERPROFILE%\.pudstudio\logs
```

When reporting a problem, include:

- PUD Studio version
- The map that reproduces the problem
- Exact steps
- Screenshot if useful
- Latest crash log

---

# Documentation

- `README.txt` — compact release/quick-start notes
- `Help/PUD_Studio_Help.html` — complete offline user guide
- `CHANGELOG_0_41.txt` — latest release changes
- `CHANGELOG_0_40.txt` — previous release changes

Press **F1** inside PUD Studio at any time to open the full manual.

---

# Project layout

- `pudstudio/` — editor and map-processing code
- `run_pudstudio.py` — Python launcher
- `run_pudstudio.bat` — normal Windows launcher
- `INSTALL_AND_RUN_WINDOWS.bat` — first-time setup/launcher
- `Help/` — offline documentation
- `requirements.txt` — Python dependencies

---

Warcraft and Warcraft II are trademarks of Blizzard Entertainment. PUD Studio is an independent community utility and is not affiliated with or endorsed by Blizzard Entertainment.
