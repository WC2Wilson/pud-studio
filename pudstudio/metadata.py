from __future__ import annotations

# Names below are derived from the enums and data records in UNITDATA.ARR and
# UPGRADES.ARR. Friendly text is kept beside the original internal meaning.
PROJECTILE_NAMES: dict[int, str] = {
    0x00: "Lightning (BT_LIGHTNING)",
    0x01: "Hammer (BT_HAMMER)",
    0x02: "Fireball / Dragon Breath (BT_FIREBALL)",
    0x03: "Fire Shield projectile (BT_FIRESHIELD)",
    0x04: "Flame Spin (BT_FLAMESPIN)",
    0x05: "Blizzard (BT_BLIZZARD)",
    0x06: "Death and Decay / Rot (BT_ROT)",
    0x07: "Human Battleship shot (BT_HBATTLE)",
    0x08: "Exorcism (BT_EXORCISM)",
    0x09: "Heal effect (BT_HEAL)",
    0x0A: "Dark Attack / Death Coil (BT_DARK_ATTACK)",
    0x0B: "Rune (BT_RUNE)",
    0x0C: "Typhoon / Whirlwind (BT_TYPHOON)",
    0x0D: "Stone / Catapult rock (BT_STONE)",
    0x0E: "Bolt / Ballista bolt (BT_BOLT)",
    0x0F: "Arrow (BT_ARROW)",
    0x10: "Axe (BT_AXE)",
    0x11: "Human torpedo (BT_HTORPEDO)",
    0x12: "Orc torpedo (BT_OTORPEDO)",
    0x13: "Light fire (BT_LIGHT_FIRE)",
    0x14: "Heavy fire (BT_HEAVY_FIRE)",
    0x15: "Catapult/Ballista impact (BT_CAT_HIT)",
    0x16: "Sparkle (BT_SPARKLE)",
    0x17: "Boom fire (BT_BOOM_FIRE)",
    0x18: "Cannon (BT_CANNON)",
    0x19: "Cannon fire (BT_CANNON_FIRE)",
    0x1A: "Cannon boom (BT_CANNON_BOOM)",
    0x1B: "Demon fire (BT_DEMON_FIRE)",
    0x1C: "Black X (BT_BLACK_X)",
    0x1D: "None (BT_NONE)",
}

RIGHT_CLICK_ACTIONS: dict[int, str] = {
    0x00: "None (RCLICK_NONE)",
    0x01: "Attacker / Attack (RCLICK_ATTACKER)",
    0x02: "Mover / Move (RCLICK_MOVER)",
    0x03: "Peon / Harvest & Build (RCLICK_PEON)",
    0x04: "Tanker / Haul Oil (RCLICK_TANKER)",
    0x05: "Bomber / Demolish (RCLICK_BOMBER)",
    0x06: "Transport / Load-Unload (RCLICK_TRANSPORT)",
}

UNITDATA_INTERNAL_NAMES: tuple[str, ...] = (
    'H_GRUNT', 'O_GRUNT', 'H_PEON', 'O_PEON', 'H_CATAPULT', 'O_CATAPULT',
    'H_KNIGHT', 'O_OGRE', 'H_SPEAR', 'O_SPEAR', 'H_WIZARD', 'O_DEATHKNIGHT',
    'H_PALADIN', 'O_OGREMAGE', 'H_DWARVES', 'O_GOBLINS', 'H_ATTACK_PEON', 'O_ATTACK_PEON',
    'H_RANGER', 'O_BERSERKER', 'H_ALLERIA', 'O_TERON', 'H_KURDRAN', 'O_DENTARG',
    'H_KHADGAR', 'O_GROMM', 'H_TANKER', 'O_TANKER', 'H_TRANSPORT', 'O_TRANSPORT',
    'H_DESTROYER', 'O_DESTROYER', 'H_BATTLESHIP', 'O_BATTLESHIP', 'UNUSED_TYPE_A100', 'O_DEATHWING',
    'H_MINELAYER', 'O_MINELAYER', 'H_SUBMARINE', 'O_SUBMARINE', 'H_FLYER', 'O_BALLOON',
    'H_GRIFFON', 'O_DRAGON', 'H_TURALYON', 'O_EYE', 'H_DANATH', 'O_KORGATH',
    'UNUSED_TYPE_A5', 'O_CHOGAL', 'H_LOTHAR', 'O_GULDAN', 'H_UTHER', 'O_ZULJIN',
    'UNUSED_TYPE_A600', 'M_SKELETON', 'M_DEMON', 'M_SHEEP', 'H_FARM', 'O_FARM',
    'H_BARRACKS', 'O_BARRACKS', 'H_CHURCH', 'O_TEMPLE', 'H_TOWER', 'O_TOWER',
    'H_STABLES', 'O_STABLES', 'H_INVENTOR', 'O_INVENTOR', 'H_AVIARY', 'O_AVIARY',
    'H_SHIPYARD', 'O_SHIPYARD', 'H_TOWNHALL', 'O_TOWNHALL', 'H_LUMBER', 'O_LUMBER',
    'H_FOUNDRY', 'O_FOUNDRY', 'H_WIZARD_TOWER', 'O_DEATH_TOWER', 'H_BLACKSMITH', 'O_BLACKSMITH',
    'H_REFINERY', 'O_REFINERY', 'H_OILRIG', 'O_OILRIG', 'H_KEEP', 'O_STRONGHOLD',
    'H_STORMWIND', 'O_BLACK_ROCK', 'GOLDMINE', 'OILPATCH', 'H_STARTUP_LOC', 'O_STARTUP_LOC',
    'H_ATOWER', 'O_ATOWER', 'H_CTOWER', 'O_CTOWER', 'VCIRCLE', 'STARGATE',
    'RUNESTONE', 'H_WALLUNIT', 'O_WALLUNIT', 'DEAD_GUY', 'DEAD_BLDG_1x1', 'DEAD_BLDG_2x2',
    'DEAD_BLDG_3x3', 'DEAD_BLDG_4x4',
)

UPGRADE_INTERNAL_NAMES: tuple[str, ...] = (
    "UG_UPSWORD1", "UG_UPSWORD2", "UG_UPAXE1", "UG_UPAXE2", "UG_UPARROW1", "UG_UPARROW2",
    "UG_UPSPEAR1", "UG_UPSPEAR2", "UG_UPSHIELD1", "UG_UPSHIELD2", "UG_UPOSHIELD1",
    "UG_UPOSHIELD2", "UG_UPBOAT_ATTACK1", "UG_UPBOAT_ATTACK2", "UG_UPOBOAT_ATTACK1",
    "UG_UPOBOAT_ATTACK2", "UG_UPBOAT_ARMOR1", "UG_UPBOAT_ARMOR2", "UG_UPOBOAT_ARMOR1",
    "UG_UPOBOAT_ARMOR2", "UG_CATDMG1", "UG_CATDMG2", "UG_BALDMG1", "UG_BALDMG2",
    "UG_UPRANGERS", "UG_UPLONGBOW", "UG_UPHSCOUTS", "UG_UPHMARKS", "UG_UPBERSERKERS",
    "UG_UPLIGHTAXE", "UG_UPOSCOUTS", "UG_UPOMARKS", "UG_SP_OGREMAGE", "UG_SP_PALADIN",
    "UG_SP_VISION", "UG_SP_HEAL", "UG_SP_EXORCISM", "UG_SP_FIRESHIELD", "UG_SP_FIREBALL",
    "UG_SP_SLOW", "UG_SP_INVIS", "UG_SP_POLYMORPH", "UG_SP_BLIZZARD", "UG_SP_EYE",
    "UG_SP_BLOODLUST", "UG_SP_RAISEDEAD", "UG_SP_DRAINLIFE", "UG_SP_WHIRLWIND",
    "UG_SP_HASTE", "UG_SP_ARMOR", "UG_SP_RUNES", "UG_SP_ROT",
)


def choice_values(values: dict[int, str]) -> tuple[str, ...]:
    return tuple(f"0x{value:02X} — {label}" for value, label in values.items())


def choice_text(value: int, values: dict[int, str]) -> str:
    return f"0x{value:02X} — {values.get(value, 'Custom / Unknown')}"
