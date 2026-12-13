PUD Studio 0.42 Professional Beta
=================================

PUD Studio is a professional Warcraft II .PUD map editor and reverse-engineering workbench.

0.42: Eight-player Classic BNE Battlefield default, playable expansions, local smart terrain painting, safe tileset switching and PNG clipboard export. See CHANGELOG_0_42.txt.

QUICK START
-----------
1. Start PUD Studio.
2. Choose Game Assets > Configure Warcraft II Game Folder.
3. Select the Warcraft II Remastered x86 folder, normally:
   C:\Program Files (x86)\Warcraft II Remastered\x86
4. Open an existing .pud or create a new map.
5. Press F1 for the complete offline User Guide.

WHAT'S NEW IN 0.41 PROFESSIONAL BETA
------------------------------------
- Improved map editing, navigation and save reliability.
- Corrected stock tileset transitions and unit/building placement rules, including coordinate grids and Town Hall–gold mine clearance.
- Terrain region selection, exact copy/paste of terrain and gameplay layers, and cross-map clipboard support.
- Actionable Map Audit with filtering, object navigation and refreshed findings.
- Improved object list search, owner filtering and selection synchronization.
- Added regression coverage for placement, map editing, terrain regions, validation and tileset transitions.

WHAT WAS NEW IN 0.40 PROFESSIONAL BETA
------------------------------------
- Professional command bar with New/Open/Save/Undo/Redo/Generate/Validate/Help always visible.
- Responsive terrain painting: rapid brush-motion events are coalesced instead of forcing a complete map/minimap rebuild for every mouse event.
- Live buildability overlay on top of the normal terrain view.
- Reactive terrain HUD showing coordinates, MTXM ID, SQM gameplay class, and object information.
- Live brush-footprint preview before painting.
- Selected-unit/building range visualization using the map's actual UDTA values:
  * attack range
  * sight/unmask range
  * human/player AI range
  * computer AI range
- Selection inspector now reports footprint and range values.
- Ctrl+mouse wheel zoom and Shift+mouse wheel horizontal pan.
- New Natural World generator preset and randomizer profile.
- New World Realism control: removes isolated terrain noise and shapes organic feature edges.
- New Biome Cohesion control: grows coherent forest/mountain regions and fills tiny holes.
- Natural forest clearings create irregular tactical pockets inside mature forests.
- Generator still protects starts, hall exits, mine lanes, route corridors, forests, oil placement, and legal Warcraft II shoreline/terrain transitions.
- Fixed the 0.37 generator-dialog mouse-wheel crash caused by a global callback surviving a destroyed Canvas.

EXISTING MAJOR FEATURES
-----------------------
- Remastered HD terrain and unit/building display using the user's installed game assets.
- Independent map width/height from 1 through 256.
- Smart Terrain, Solid Material, and Raw Tile editing.
- Terrain Fill, Rectangle, Picker, natural variants, movement synchronization.
- Searchable object palette, placement checks, multi-select, drag/drop, copy/paste/duplicate/delete.
- Mini map with exact terrain/sprites and buildability heat map.
- Players, starting resources, AI profiles.
- Structured UDTA and UGRD editors.
- Raw chunk/hex workbench with byte-preserving PUD round trips.
- Picture -> Playable Map conversion.
- Resize, scale, combine, rotate, flip, decorate, repair, audit, validation, and PNG export.
- Procedural maps with 1-8 players, starts, routes, bases, mines, oil, rivers, forests, mountains, critters, landmarks, ruins, fairness scoring, and deterministic multi-pass quality selection.

SHORTCUTS
---------
Ctrl+1              Terrain mode
Ctrl+2              Units & Buildings mode
Ctrl+G              Generate World
Ctrl+Shift+C        Copy full map PNG to clipboard
F5                  Refresh validation
Ctrl+Mouse Wheel    Zoom
Shift+Mouse Wheel   Horizontal pan
F1                  Help

IMPORTANT
---------
- Remastered HD display uses artwork from the Warcraft II installation configured by the user.
- Back up important maps and test finished maps in the exact Warcraft II runtime/mod players will use.
- Extended/rectangular PUD dimensions may require compatible Warcraft II runtime support.

SUPPORT / BUG REPORTS
---------------------
Include the PUD Studio version, reproducing map, exact steps, screenshot if useful, and the newest crash log from:
  %USERPROFILE%\.pudstudio\logs

Warcraft and Warcraft II are trademarks of Blizzard Entertainment.
PUD Studio is an independent community utility and is not affiliated with or endorsed by Blizzard Entertainment.
