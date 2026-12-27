"""Recognize the original Super Mario World songs in supported AddmusicK hacks.

The keys are full AMK-relative-v1 sequence fingerprints from distinct local
ROMs. No song bytes, ROM identities or paths are needed for lookup. The
numbers in comments are reference slots and counts of supporting builds.
Only the most frequent digest at each default slot was retained, and only
when the intro structure, active channel mask and initial tempo agreed with
the labeled MML. Bowser scenes 2 and 3 also differ at a later tempo change.
The 45-byte intro cue at 1E falls below song_keys' 64-byte minimum.

Reference list and #SPC credits in music/originals, AddMusicKFF revision
b553d29c83d31cb07fea7018662e6c765435d5bb
https://github.com/KungFuFurby/AddMusicKFF/blob/b553d29c83d31cb07fea7018662e6c765435d5bb/Addmusic_list.txt
"""

from dataclasses import dataclass
import hashlib

_STOCK_TITLES = {
    "9532cffa5259a01ddac6ed01b9997411f0d3d445fb82c37ccd6cfcdfc9ae4e19": "Piano",  # 0A (1490)
    "5f8071e9a5bb74c8be3071958e20e6a8fed4b4a2009c9dae5300b3fd15f68c1f": "Here We Go!",  # 0B (1304)
    "bae20055dd981095cb8841fbd3b91f352c1feadcb926a615c5bcbdcc7117b21b": "Water",  # 0C (1473)
    "2ed536d92aadbbc0ccc4375d86d0492bf89b92203b45c2be0f32e388e5dfb792": "Bowser",  # 0D (1580)
    "bac91e46ab52846a764ac88f3b83f7176847b1c4ed4db3fc4fe26d89580a710c": "Boss",  # 0E (1478)
    "fb091b9bdea8b0aee51177c08ec597e9679f273bdaa191a6703bff0e085c2a8d": "Cave",  # 0F (1545)
    "de11a47080a6a908ecda7d7e99ae66874465922229664ac0c631190fc5ab0147": "Ghost House",  # 10 (1537)
    "a3f66a1bdb1ab7bcf0dfc39e94aeceafca50d55106bec07c03df5d3363eba268": "Castle",  # 11 (1509)
    "6f820e17121727113183da6a95aff0f7ffe468ea7b159a7dfae4982cb16fb6ff": "Switch Palace",  # 12 (1522)
    "1fc049546cf2f04bedc4652788611f75f95b7c70ce51f8602bd61fadae98f14a": "Welcome",  # 13 (1457)
    "a26b37dd7fe0b6ca5ae90a5cd2a0eddc5af19e99278759fd3d708801e72a746f": "Egg is rescued",  # 14 (1584)
    "6bba8461b06cfb9bbf6d7869c92c03f2a6bb5d23972907aef6b7c0103c1876f1": "Title",  # 15 (450)
    "3102332dd49e22e2a07c33c4cdcb596c2c7c8e73b453b0db6c9ee9dfcbfda1b5": "Valley of Bowser Appears",  # 16 (1514)
    "4b489957a778ce5eefa38e047ec711aa838a49fb02413127c7d591e28673d9ff": "Overworld",  # 17 (1447)
    "c5f398617df2d0772f91ddf21f4c08171f82cd45d2d39750e59dbc02abc79f09": "Yoshi's Island",  # 18 (1458)
    "56505149db6675ca648751b34deac6272b8249ce6119cf5f9b3812aeb3427c30": "Vanilla Dome",  # 19 (1506)
    "008ae5454070df63226802b37a88b0a2e41e38b5f81b68af7ba97d659365f748": "Star Road",  # 1A (1512)
    "145f87d1ea04a0639da60c0c03b4f282f4259db533298ba1aaa5610deda17ad8": "Forest of Illusion",  # 1B (1511)
    "6580c5b77ab7b0622289a89be9327f9a3b7b5d663f69777e04dae622142980a4": "Valley of Bowser",  # 1C (1506)
    "67cdf6c98c074eeacb674df97ae82f5911e5204b795debaf89309d9b64c36390": "Special World",  # 1D (1500)
    "4fc2416b84a76eee1402b1612e4463a986733b16f83b169bb4083f337388f382": "Bowser Scene 2",  # 1F (1542)
    "09d4818009080bba0497ccd7f4387dfbecd49d6bde4c4e14f5a0c6acd832ba40": "Bowser Scene 3",  # 20 (1545)
    "65540ac91f863162925181498a2db4d9e85c38f34d03ce876b659bc0ab687525": "Bowser Defeated",  # 21 (1279)
    "79064bb6629ab52260a303cc8d55a33c5cdf3e6f02357fb54ad616f0eac0d026": "Bowser Interlude",  # 22 (1555)
    "f03ee30414cfb408143a2325432992dd99d58d4a19100a2cae58359e990b4c22": "Bowser Zoom In",  # 23 (1555)
    "6853310dfc3046cd72429b7f0a5fafe2d7a187c5973487ab5da77aef10732ad7": "Bowser Zoom Out",  # 24 (1285)
    "c579fb6e10512cfb9cafc058d4ee6e03630269b012e51bb5d20d0c85b70027e6": "Princess Rescued",  # 25 (1551)
    "767deb075357c303201e25689f8209e72f816638b31962ec50993d1edc6b9808": "Staff Roll",  # 26 (1422)
    "7ac1e68166834d4e91831a91461e812ed9d680a3bed6ea766a603653c451f59c": "Yoshis' Home",  # 27 (1507)
    "d83b34be13ff9664039fe0d9a710d0ddeafd01d40dcb9f56d6fb14ff0ee7b7ad": "Cast List",  # 28 (1475)
}


def stock_song(keys: tuple[str, ...]) -> dict[str, str]:
    """Match the pointer-normalized sequence, regardless of its in-game slot."""
    # Index 0 is the raw digest. Later, less specific keys may deliberately
    # ignore musical edits. Neither is a stock reference in this table.
    if len(keys) < 2:
        return {}
    title = _STOCK_TITLES.get(keys[1])
    if not title:
        return {}
    return _stock_result(title)


def _stock_result(title):
    return {
        "title": f"Super Mario World - {title}",
        "author": "Koji Kondo",
        "strategy": "Stock SMW",
    }


def verified_stock_title(title):
    """Only the built-in soundtrack can supply a title without a catalog ID."""
    return _stock_result(title) if title in _STOCK_TITLES.values() else None


def is_stock_song(result) -> bool:
    """A title-only result must come from the known original soundtrack."""
    if not isinstance(result, dict) or result.get("strategy") != "Stock SMW":
        return False
    return any(result == _stock_result(title) for title in _STOCK_TITLES.values())


# The original US engine loads separate banks for levels and maps. These
# numbers have no meaning for AddmusicK or any other patched music engine.
# See SMWDisX constants.asm, bank_00.asm and bank_04.asm.
_LEVEL = {1: "Piano", 2: "Here We Go!", 3: "Water", 4: "Bowser",
          5: "Boss", 6: "Cave", 7: "Ghost House", 8: "Castle",
          0x12: "Switch Palace"}
_MAP = {1: "Title", 2: "Overworld", 3: "Yoshi's Island", 4: "Vanilla Dome",
        5: "Star Road", 6: "Forest of Illusion", 7: "Valley of Bowser",
        8: "Valley of Bowser Appears", 9: "Special World"}


@dataclass(frozen=True)
class OriginalMusic:
    submaps: bytes
    title_slot: int = 1
    level_slots = frozenset(_LEVEL)
    map_slots = frozenset(_MAP)

    @staticmethod
    def resolve(slot, overworld):
        title = (_MAP if overworld else _LEVEL).get(slot)
        return _stock_result(title) if title else None


def original_music(rom):
    """Only recognize the original engine with intact uploads and song banks."""
    if len(rom) < 0x80000 or rom[0x7FD5] not in (0x20, 0x30):
        return None
    # Check engine, effects and both complete transfers. Some older custom
    # drivers leave all these bytes intact but redirect the upload routines.
    if hashlib.sha256(rom[0x70000:0x770DB]).hexdigest() != (
            "5e28ea2b4324abf486af24249cee644045937f5da352bab7ba29521f74d1b09b"):
        return None
    hooks = (rom[0x52:0x55] + rom[0xE8:0x159] + rom[0x1702:0x1705]
             + rom[0x1728:0x1740] + rom[0x20B3:0x20B6]
             + rom[0x20E38:0x20E49] + rom[0x25BF3:0x25C02])
    if hashlib.sha256(hooks).hexdigest() != (
            "0c850a410013b2e51576fa422f76dc4cec8c0f001dedca58993d73c7329ffd90"):
        return None
    # The two map-selection paths must agree. A hack can leave custom
    # numbers in individual submaps even with both stock banks intact.
    # Test those entries only when the player visits the relevant map.
    submaps = rom[0x20D8A:0x20D91]
    if submaps != rom[0x25BC8:0x25BCF]:
        return None
    # The title loads the overworld bank and requests its own track.
    # A patched call site is not evidence that the default title plays.
    title = 0
    if (rom[0x16C3:0x16C7] == bytes.fromhex("20 0e 81 a9")
            and rom[0x16C8:0x16CB] == bytes.fromhex("8d fb 1d")
            and rom[0x16C7] in _MAP):
        title = rom[0x16C7]
    return OriginalMusic(submaps, title)
