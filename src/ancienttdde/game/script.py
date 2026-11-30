"""Bind named scenario variables and validated content to the shared XS engine."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum

from AoE2ScenarioParser.datasets.buildings import BuildingInfo
from AoE2ScenarioParser.datasets.other import OtherInfo
from AoE2ScenarioParser.datasets.techs import TechInfo
from AoE2ScenarioParser.datasets.units import UnitInfo

from ancienttdde.common.data import asset_text
from ancienttdde.game.catalog import (
    PAYOUTS,
    AgeUp,
    Investment,
    Population,
    Raider,
    RelicEnclosure,
    Relics,
    Repair,
    Shop,
    SiegePowerUp,
    TowerAttack,
)
from ancienttdde.game.civilizations import Profile, Profiles, owned_mask
from ancienttdde.game.config import (
    LOBBY_DIFFICULTIES,
    MAX_HIT_POINTS,
    Balance,
    EngineLane,
    Keeper,
    Towers,
)
from ancienttdde.game.controls import CONTROLS, MODES, controls
from ancienttdde.game.messages import MESSAGES
from ancienttdde.game.sites import RAIDER_MEDIA, SIEGE_ISLETS, SIEGE_ROWS, SiegeRows
from ancienttdde.game.spawns import Spawned, center, purchase_spawns, spawned_population
from ancienttdde.game.stock import Stock
from ancienttdde.scenario.objects import (
    TRADER_ATTRIBUTES,
    TRADER_SIZE,
    TRADER_UNITS,
    display_name,
)
from ancienttdde.scenario.triggers import PIERCE

# The siege's stages in game.siege_phase: 0 is none.
SIEGE_PHASE_WARNING, SIEGE_PHASE_ACTIVE = 1, 2


class State(IntEnum):
    INITIALIZATION = 0
    SETUP = 1
    PREPARATION = 2
    WAVE = 3
    BOSS = 4
    ELIMINATION = 5
    VICTORY = 6
    # The lobby has no computer player, so nothing can play the enemy.
    UNPLAYABLE = 7
    DEFEAT = 8


# What follows the scheduled waves: nothing yet, endless waves in a solo Endless run, or endless
# waves and a growing loss of lives for every competitor who survives the finale.
STAGES = ("scheduled", "endless", "sudden")
# The object classes a defense lane's units belong to, as DE numbers them: trade cogs, buildings,
# villagers, used-up pastures and the like, raiders, torches, monks, trade carts, fire ships,
# flags, monks carrying relics, farms and pastures, packed and unpacked trebuchets, towers and
# Kings. Clearing a lane queries these classes only. The DAT check compares them with what a
# lane can own.
LANE_CLASSES = (2, 3, 4, 11, 12, 14, 18, 19, 22, 30, 43, 49, 51, 52, 54, 59)
# The pierce armor endless waves may add stays within the engine's 16-bit armor values.
ARMOR_LIMIT = 30000
# The most attack or armor one technology-style effect adds: it shares a value with the class.
CLASS_CHUNK = 255
# Every this many seconds, the enemy count looks at every enemy type, not only the current
# wave's.
SWEEP_TICKS = 5
# Seconds after a batch by which its enemies have left the spawn column when the enemy's AI
# walks them. One still there later is reported.
WALK_WAIT = 8


GLOBAL_VARIABLES = (
    "phase",
    "participants",
    "survivors",
    "winner",
    # The player whose units the waves are: the highest-numbered computer in the game.
    "enemy",
    "wave",
    "elapsed",
    "remaining",
    "batches",
    "spawn_clock",
    # Seconds since preparation began. Investments and repairs pay on its multiples.
    "economy",
    # Seconds the run options were open before preparation began.
    "setup_elapsed",
    "resume_phase",
    "sudden_round",
    # What the objectives show: the current wave number and seconds until the next one.
    "display_wave",
    "countdown",
    # The run options: mode, difficulty level and PvP, the lane that chooses them, whether
    # they are fixed, and how many practice controls were used.
    "mode",
    "difficulty",
    "pvp",
    "chooser",
    "locked",
    "assists",
    # Waves cleared, for the result.
    "cleared",
    # After the schedule: the stage, the pierce armor added, and seconds until sudden death
    # next costs lives. wave_display asks the native triggers to count down to the next
    # endless wave (1), to clear the countdown when a wave starts (2), to count down the
    # choice window (3) or to count down to the first wave (4).
    "stage",
    "armor",
    "drain",
    "wave_display",
    # The siege power-up: its holder, stage (warning, then active), seconds left in the stage,
    # the shared cooldown, and a request to show a countdown for a new stage.
    "siege_owner",
    "siege_phase",
    "siege_left",
    "siege_cooldown",
    "siege_display",
)
# A lane's purchase, King and message fields are requests its native triggers acknowledge;
# owned holds its once-only purchases as bits, kills the kill rewards already paid.
LANE_VARIABLES = (
    "active",
    "lives",
    "initialized",
    "purchase",
    "cleanup",
    "count",
    "owned",
    "kings",
    "kills",
    "notice",
    "message",
    # A new selection of a control, waiting for the XS to act on it, and the control the lane's
    # player holds selected, which the native triggers keep to notice the next new selection.
    "control",
    "control_held",
    # Seconds until this lane may buy the siege power-up again.
    "siege_cooldown",
    # The hit points the lane's boss has left in all, which its unit draws on as it fights.
    "boss",
    # The native effect set of the lane's civilization profile, 0 for none.
    "profile",
    # Set a tick after the lane's elimination, once the result is posted: the native defeat
    # trigger then declares its player defeated.
    "fallen",
)
# Seconds between repeated explanations of the same refused purchase.
NOTICE_SECONDS = 10
# Kings per lane the shop follows between samples to tell standing Kings from walking ones.
KING_SLOTS = 128
# Consecutive one-second samples a King must stand still on a pad before it pays.
STILL_SAMPLES = 2
# A King kept shuffling for room by a crowd pays once it has stayed within this many tiles of
# a spot for this many consecutive one-second samples. A King walking at its own speed leaves
# the radius first.
SHUFFLE_SAMPLES = 4
SHUFFLE_RADIUS = 2
# The technology a civilization tech tree disables to remove a tower family member.
# Members without one, such as the Watch Tower the game enables everywhere, are always built.
TOWER_TECHS = {"GUARD_TOWER": "GUARD_TOWER", "KEEP": "KEEP", "BOMBARD_TOWER": "BOMBARD_TOWER"}


def tower_access(towers: Towers) -> tuple[tuple[str, int], ...]:
    """The towers whose availability differs by civilization, in tower family order."""
    access: list[tuple[str, int]] = []
    for _, members in towers.families:
        for member in members:
            name = display_name(member)
            if member in TOWER_TECHS and (name, TechInfo[TOWER_TECHS[member]].ID) not in access:
                access.append((name, TechInfo[TOWER_TECHS[member]].ID))
    return tuple(access)


def bombard_research(towers: Towers) -> int:
    """The Bombard Tower research the runtime makes free, or 0 when no family holds the tower."""
    members = {member for _, members in towers.families for member in members}
    return TechInfo[TOWER_TECHS["BOMBARD_TOWER"]].ID if "BOMBARD_TOWER" in members else 0


def variable_names() -> tuple[str, ...]:
    return tuple(f"game.{name}" for name in GLOBAL_VARIABLES) + tuple(
        f"lane.p{p}.{name}" for p in range(1, 8) for name in LANE_VARIABLES
    )


def camel(name: str) -> str:
    return "".join(word.title() for word in name.split("_"))


@dataclass(frozen=True)
class ArrayTable:
    """An integer lookup table the XS keeps in an array: every index below the size reads its
    value or the default, and any other index reads the default."""

    name: str
    size: int
    default: int
    values: Mapping[int, int]

    @property
    def array(self) -> str:
        return f"{self.name}Table"

    @property
    def filler(self) -> str:
        return f"ancientFill{self.name[0].upper()}{self.name[1:]}"

    def fill(self) -> str:
        """The function that creates and fills the array: one per table, so no function grows
        past one table's values."""
        create = f'xsArrayCreateInt({self.size}, {self.default}, "{self.name}")'
        lines = [f"    {self.array} = {create};"]
        lines += [
            f"    xsArraySetInt({self.array}, {index}, {value});"
            for index, value in sorted(self.values.items())
            if value != self.default
        ]
        return f"void {self.filler}() {{\n" + "\n".join(lines) + "\n}\n\n"

    def accessor(self) -> str:
        return (
            f"int {self.name}(int index = 0) {{\n"
            "    ancientEnsureTables();\n"
            f"    if ((index < 0) || (index >= {self.size})) return ({self.default});\n"
            f"    return (xsArrayGetInt({self.array}, index));\n"
            "}\n"
        )


def table(name: str, values: list[int]) -> ArrayTable:
    return ArrayTable(name, max(1, len(values)), 0, dict(enumerate(values)))


def sparse(name: str, values: Mapping[int, int], fallback: int = 0) -> ArrayTable:
    """A table over scattered indexes. Any index it does not list reads the fallback."""
    return ArrayTable(name, max(values, default=0) + 1, fallback, values)


def array_tables(tables: Sequence[ArrayTable]) -> str:
    """Declare the tables' arrays, fill them all before the first lookup, and look them up.

    The fill waits for the first lookup, so it runs whether or not DE keeps XS globals and
    arrays when a saved game loads.
    """
    return (
        "".join(f"int {t.array} = -1;\n" for t in tables)
        + "bool ancientTablesReady = false;\n\n"
        + "".join(t.fill() for t in tables)
        + "void ancientTables() {\n"
        + "".join(f"    {t.filler}();\n" for t in tables)
        + "}\n\n"
        + "void ancientEnsureTables() {\n"
        + "    if (ancientTablesReady == false) {\n"
        + "        ancientTablesReady = true;\n"
        + "        ancientTables();\n"
        + "    }\n"
        + "}\n\n"
        + "".join(t.accessor() for t in tables)
    )


def sparse_strings(name: str, values: Mapping[int, str], fallback: str) -> str:
    """A string table over scattered indexes. Any index it does not list reads the fallback."""
    for value in (*values.values(), fallback):
        xs_text(value, name)
    cases = "\n".join(
        f'    if (index == {i}) return ("{v}");' for i, v in sorted(values.items()) if v != fallback
    )
    return f'string {name}(int index = 0) {{\n{cases}\n    return ("{fallback}");\n}}\n'


def raider_table(profiles: Profiles) -> str:
    """Extra living raiders by medium (1 upward, in RAIDER_MEDIA order) and civilization ID: a
    listed civilization reads its own profile, any other the default."""
    default = profiles.default
    lines = [
        f"    if ((medium == {number}) && (civ == {c.id})) return ({extra});"
        for number, medium in enumerate(RAIDER_MEDIA, 1)
        for c in profiles.civilizations
        if (extra := c.profile.raider_extra(medium)) != default.raider_extra(medium)
    ]
    lines += [
        f"    if (medium == {number}) return ({default.raider_extra(medium)});"
        for number, medium in enumerate(RAIDER_MEDIA, 1)
    ]
    return (
        "int civRaiders(int medium = 1, int civ = 0) {\n"
        + "\n".join(lines)
        + "\n    return (0);\n}\n"
    )


def granted_indexes(profile: Profile, shop: Shop) -> list[int]:
    return [shop.get(key).index for key in profile.purchases]


def grant_slots(profiles: Profiles, shop: Shop) -> int:
    """How many purchases the longest grant list holds. The XS loops over this many slots."""
    lists = [profiles.default, *(c.profile for c in profiles.civilizations)]
    return max(1, *(len(granted_indexes(profile, shop)) for profile in lists))


def grant_table(profiles: Profiles, shop: Shop) -> str:
    """Granted purchase indexes by civilization ID and slot (0 upward), -1 past the last: a
    listed civilization reads its own list, any other the default's."""
    default = granted_indexes(profiles.default, shop)
    slots = grant_slots(profiles, shop)

    def at(listed: list[int], slot: int) -> int:
        return listed[slot] if slot < len(listed) else -1

    lines: list[str] = []
    for civilization in profiles.civilizations:
        own = granted_indexes(civilization.profile, shop)
        lines += [
            f"    if ((civ == {civilization.id}) && (slot == {slot})) return ({at(own, slot)});"
            for slot in range(slots)
            if at(own, slot) != at(default, slot)
        ]
    lines += [f"    if (slot == {slot}) return ({index});" for slot, index in enumerate(default)]
    return (
        "int civGrant(int civ = 0, int slot = 0) {\n" + "\n".join(lines) + "\n    return (-1);\n}\n"
    )


def civilization_arrays(profiles: Profiles, shop: Shop) -> list[ArrayTable]:
    """Per-civilization profile values the XS applies. Unlisted civilizations read the default."""
    default = profiles.default
    tables = {
        "civOwned": (
            {c.id: owned_mask(c.profile, shop) for c in profiles.civilizations},
            owned_mask(default, shop),
        ),
        "civKings": ({c.id: c.profile.kings for c in profiles.civilizations}, default.kings),
        "civGoldPercent": (
            {c.id: c.profile.king_gold_percent for c in profiles.civilizations},
            default.king_gold_percent,
        ),
        "civKillPercent": (
            {c.id: c.profile.kill_reward_percent for c in profiles.civilizations},
            default.kill_reward_percent,
        ),
        "civNative": (
            {c.id: profiles.native_index(c.profile) for c in profiles.civilizations},
            profiles.native_index(default),
        ),
    }
    return [sparse(name, values, fallback) for name, (values, fallback) in tables.items()]


def attack_table(profiles: Profiles, families: Sequence[str]) -> str:
    """Tower attack by family (0 upward, in family order) and civilization ID: a listed
    civilization reads its own profile, any other the default."""
    default = dict(profiles.default.attack)
    lines = [
        f"    if ((family == {index}) && (civ == {c.id})) return ({amount});"
        for index, family in enumerate(families)
        for c in profiles.civilizations
        if (amount := dict(c.profile.attack).get(family, 0)) != default.get(family, 0)
    ]
    lines += [
        f"    if (family == {index}) return ({default[family]});"
        for index, family in enumerate(families)
        if default.get(family, 0)
    ]
    return (
        "int civAttack(int family = 0, int civ = 0) {\n"
        + "".join(f"{line}\n" for line in lines)
        + "    return (0);\n}\n"
    )


def civilization_tables(profiles: Profiles, shop: Shop, families: Sequence[str]) -> str:
    """Per-civilization raider caps, grants, tower attack and chat lines, read while a lane is
    set up."""
    return (
        raider_table(profiles)
        + grant_table(profiles, shop)
        + attack_table(profiles, families)
        + sparse_strings("civName", {c.id: c.name for c in profiles.civilizations}, "")
        + sparse_strings(
            "civText",
            {c.id: profiles.chat(c) for c in profiles.civilizations},
            profiles.chat(None),
        )
    )


def xs_text(value: str, name: str) -> str:
    """Text an XS string table may hold: no quotes or backslashes, and no percent signs, which
    xsChatData reads as format specifiers and refuses."""
    if any(character in value for character in '"\\%'):
        raise ValueError(f"XS text cannot hold quotes, backslashes or percent signs: {name}")
    return value


def strings(name: str, values: list[str]) -> str:
    for value in values:
        xs_text(value, name)
    cases = "\n".join(
        f'    if (index == {i}) return ("{value}");' for i, value in enumerate(values)
    )
    return f'string {name}(int index = 0) {{\n{cases}\n    return ("");\n}}\n'


def relics_per_purchase(lanes: Sequence[EngineLane]) -> int:
    """The relics the relic purchase creates, the same in every lane."""
    counts = sorted({len(lane.sites.relics) for lane in lanes})
    if len(counts) > 1:
        raise ValueError(f"Lanes differ in the relics a purchase creates: {counts}")
    return counts[0] if counts else 0


def render_prelude(
    balance: Balance,
    lanes: tuple[EngineLane, ...],
    shop: Shop,
    profiles: Profiles,
    stock: Stock,
    keeper: Keeper,
    islets: SiegeRows,
    *,
    extern: bool = False,
) -> str:
    """Declare this build's constants and lookup tables for assets/runtime.xs.

    The parser's xs-check 0.2.30 sees constants declared in another file only when they are
    extern, so the build's prelude sidecar sets extern for checking runtime.xs on its own.
    """
    if len(islets) != SIEGE_ROWS or any(len(row) != SIEGE_ISLETS for row in islets):
        raise ValueError(f"The siege needs {SIEGE_ROWS} islet rows of {SIEGE_ISLETS}")
    economy = balance.economy
    difficulty = balance.difficulty
    purchases = shop.purchases
    investments = shop.investments()
    repair = shop.first(Repair)
    repairs = repair.effect if repair and isinstance(repair.effect, Repair) else Repair(1, 0)
    relics = shop.first(Relics)
    enclosure = shop.first(RelicEnclosure)
    siege = shop.first(SiegePowerUp)
    population = shop.first(Population)
    interaction = balance.interaction
    lines = [interaction.raiders.kind(medium).line_ids for medium in RAIDER_MEDIA]
    line_size = max(len(line) for line in lines)
    access = tower_access(balance.towers)
    constants: dict[str, int] = {f"v{camel(n)}": i for i, n in enumerate(GLOBAL_VARIABLES)}
    constants.update({f"f{camel(n)}": i for i, n in enumerate(LANE_VARIABLES)})
    constants.update({f"s{camel(s.name.lower())}": s.value for s in State})
    constants.update({f"cPays{camel(n)}": i for i, n in enumerate(PAYOUTS)})
    constants.update({f"cMessage{camel(key)}": i for i, (key, _) in enumerate(MESSAGES, 1)})
    constants.update({f"cMode{camel(mode)}": i for i, mode in enumerate(MODES)})
    constants.update({f"cStage{camel(stage)}": i for i, stage in enumerate(STAGES)})
    constants.update({f"cControl{camel(c.key)}": i for i, c in enumerate(CONTROLS, 1)})
    constants.update(
        cLaneBase=len(GLOBAL_VARIABLES),
        cLaneStride=len(LANE_VARIABLES),
        cLives=balance.lives,
        cBossLeakLives=balance.boss_leak_lives,
        cChoice=balance.choice_seconds,
        cPreparation=balance.preparation_seconds,
        cIntermission=balance.intermission_seconds,
        cEnemyCap=balance.max_enemies_per_lane,
        cPopulationCap=balance.population_cap,
        cPopulationPurchase=population.index if population else 0,
        cHitPointCap=MAX_HIT_POINTS,
        cLaneClasses=len(LANE_CLASSES),
        cSuddenInterval=balance.sudden_death_interval,
        cSuddenDamage=balance.sudden_death_damage,
        cWaveCount=len(balance.waves),
        cKing=UnitInfo["KING"].ID,
        cRelic=OtherInfo["RELIC"].ID,
        cWaveKings=economy.wave_kings,
        cKillsPerReward=economy.kills_per_reward,
        cKillStone=economy.kill_stone,
        cKillWood=economy.kill_wood,
        cRewardsPerKing=economy.rewards_per_king,
        cNoticeSeconds=NOTICE_SECONDS,
        cKingSlots=KING_SLOTS,
        cStillSamples=STILL_SAMPLES,
        cShuffleSamples=SHUFFLE_SAMPLES,
        cShuffleRadius=SHUFFLE_RADIUS,
        cLifeObject=BuildingInfo["OUTPOST"].ID,
        cKeeperBuilding=BuildingInfo["WATCH_TOWER"].ID,
        # Where an enemy holding a lane slot keeps its King and tower, in tenths of a tile.
        cKeeperKingX10=center(keeper.lane_king_tile)[0],
        cKeeperKingY10=center(keeper.lane_king_tile)[1],
        cKeeperTowerX10=center(keeper.lane_tower_tile)[0],
        cKeeperTowerY10=center(keeper.lane_tower_tile)[1],
        cShopCount=len(purchases),
        cInvestCount=len(investments),
        cRelicsPurchase=relics.index if relics else 0,
        cRelicEnclosurePurchase=enclosure.index if enclosure else 0,
        cRelicsPerPurchase=relics_per_purchase(lanes),
        cMonastery=BuildingInfo["MONASTERY"].ID,
        cMonkWithRelic=UnitInfo["MONK_WITH_RELIC"].ID,
        cMonasteryRelics=stock.monastery_relics,
        cRepairMask=repair.mask if repair else 0,
        cRepairInterval=repairs.interval,
        cRepairStone=repairs.stone,
        cTowerKinds=len(access),
        cBombardTowerResearch=bombard_research(balance.towers),
        cRunOptions=len(controls("run")),
        cLobbyLow=min(LOBBY_DIFFICULTIES.values()),
        cLobbyHigh=max(LOBBY_DIFFICULTIES.values()),
        cFallbackLevel=difficulty.fallback,
        cPracticeKings=balance.practice.kings,
        cPracticeResources=balance.practice.resources,
        cEndlessTemplates=len(balance.endless.templates),
        cArmorStep=balance.endless.armor_step,
        cArmorLimit=ARMOR_LIMIT,
        cRaiderLineSize=line_size,
        cRaiderMedia=len(RAIDER_MEDIA),
        cTraderUnits=len(TRADER_UNITS),
        cTraderAttributes=len(TRADER_ATTRIBUTES),
        # The traders' size in hundredths of a tile: the prelude holds only integers.
        cTraderSize100=round(100 * TRADER_SIZE),
        cSiegePurchase=siege.index if siege else 0,
        cSiegeRows=SIEGE_ROWS,
        cSiegePhaseWarning=SIEGE_PHASE_WARNING,
        cSiegePhaseActive=SIEGE_PHASE_ACTIVE,
        cSiegeTrebuchets=interaction.siege.trebuchets_per_row,
        cSiegeWarning=interaction.siege.warning_seconds,
        cSiegeActive=interaction.siege.active_seconds,
        cSiegeSharedCooldown=interaction.siege.shared_cooldown,
        cSiegeBuyerCooldown=interaction.siege.buyer_cooldown,
        cSiegeSlots=SIEGE_ISLETS,
        cTrebuchet=UnitInfo["TREBUCHET"].ID,
        cPackedTrebuchet=UnitInfo["TREBUCHET_PACKED"].ID,
        cPierceClass=PIERCE,
        cClassChunk=CLASS_CHUNK,
        cSweepTicks=SWEEP_TICKS,
        cWalkWait=WALK_WAIT,
        cFamilies=len(balance.towers.families),
    )
    stride = len(purchases) + 1
    starts: dict[int, int] = {}
    counts: dict[int, int] = {}
    entries: list[Spawned] = []
    # The population each purchase's units take, which must be the same in every lane.
    taken: dict[int, int] = {}
    for lane in lanes:
        for purchase in purchases:
            made = purchase_spawns(lane, purchase, interaction.raiders)
            population = spawned_population(made)
            if taken.setdefault(purchase.index, population) != population:
                raise ValueError(f"Lanes differ in the population {purchase.key} takes")
            if made:
                starts[lane.player * stride + purchase.index] = len(entries)
                counts[lane.player * stride + purchase.index] = len(made)
                entries.extend(made)
    constants.update(
        cSpawnStride=stride,
        cSpawnSlots=max(counts.values(), default=1),
        cGrantSlots=grant_slots(profiles, shop),
    )
    pads = [(0, 0, 0, 0)] + [
        (p.pad_region[0], p.pad_region[1], p.pad_region[2], p.pad_region[3]) for p in purchases
    ]
    invested = [p.effect for p in investments if isinstance(p.effect, Investment)]
    families = [name for name, _ in balance.towers.families]
    members = [balance.towers.family_ids(name) for name in families]
    bosses = {w.object_id for w in balance.waves if w.boss}
    enemies = sorted({w.object_id for w in balance.waves})
    tables: dict[str, list[int]] = {
        "waveUnit": [w.object_id for w in balance.waves],
        "waveCount": [w.count for w in balance.waves],
        "waveBatches": [w.batches for w in balance.waves],
        "waveInterval": [w.interval for w in balance.waves],
        "waveDuration": [w.duration for w in balance.waves],
        "waveBoss": [int(w.boss) for w in balance.waves],
        "waveEnemies": [w.enemies for w in balance.waves],
        # The pierce armor a wave's enemies carry instead of the unit's own, -1 to keep it.
        "wavePierceArmor": [
            -1 if w.pierce_armor is None else w.pierce_armor for w in balance.waves
        ],
        # Indexed by level * cWaveCount + wave.
        "waveHitPoints": [
            balance.hit_points(wave, level)
            for level in range(len(difficulty.levels))
            for wave in range(len(balance.waves))
        ],
        # xsGetDifficulty reports cLobbyLow for Extreme to cLobbyHigh for Easiest. The table
        # starts at Extreme.
        "lobbyLevel": [level for _, level in sorted(difficulty.lobby)],
        "kingGold": [level.king_gold for level in difficulty.levels],
        # The medium a purchase buys raiders for: 0 for none, then land and naval.
        "shopRaider": [0]
        + [
            RAIDER_MEDIA.index(p.effect.medium) + 1 if isinstance(p.effect, Raider) else 0
            for p in purchases
        ],
        "raiderCap": [0] + [interaction.raiders.kind(medium).cap for medium in RAIDER_MEDIA],
        # The accuracy percent each medium's raider line takes, 0 to keep the units' own.
        "raiderAccuracy": [0]
        + [100 if interaction.raiders.kind(medium).full_accuracy else 0 for medium in RAIDER_MEDIA],
        "traderUnit": list(TRADER_UNITS),
        "traderAttribute": [int(attribute) for attribute in TRADER_ATTRIBUTES],
        # Indexed by medium * cRaiderLineSize + member. A shorter line ends in zeros.
        "raiderLine": [0] * line_size
        + [unit for line in lines for unit in line + (0,) * (line_size - len(line))],
        # Indexed by lane, in tenths of a tile: where a cleared lane's King stands.
        "keeperX10": [0] + [center(tile)[0] for tile in keeper.lane_kings],
        "keeperY10": [0] + [center(tile)[1] for tile in keeper.lane_kings],
        # Indexed by row * cSiegeSlots + position, in tenths of a tile at the islet centers.
        "siegeX10": [0] * SIEGE_ISLETS + [center(tile)[0] for row in islets for tile in row],
        "siegeY10": [0] * SIEGE_ISLETS + [center(tile)[1] for row in islets for tile in row],
        "endlessTemplate": list(balance.endless.templates),
        # The enemies endless waves bring, once each: they take every armor step.
        "endlessUnit": list(
            dict.fromkeys(balance.waves[t].object_id for t in balance.endless.templates)
        ),
        "laneSpawnX": [0] + [lane.spawn_x for lane in lanes],
        "laneExitX": [0] + [lane.exit_x for lane in lanes],
        "laneY": [0] + [lane.center_y for lane in lanes],
        "laneLowY": [0] + [lane.path[1] for lane in lanes],
        "laneHighY": [0] + [lane.path[3] for lane in lanes],
        "laneLife": [0] + [lane.life_reference for lane in lanes],
        "laneStallX10": [0] + [center(lane.sites.king_spawn)[0] for lane in lanes],
        "laneStallY10": [0] + [center(lane.sites.king_spawn)[1] for lane in lanes],
        "lanePocketX1": [0] + [lane.sites.relic_pocket[0] for lane in lanes],
        "lanePocketY1": [0] + [lane.sites.relic_pocket[1] for lane in lanes],
        "lanePocketX2": [0] + [lane.sites.relic_pocket[2] for lane in lanes],
        "lanePocketY2": [0] + [lane.sites.relic_pocket[3] for lane in lanes],
        "laneEnclosureX1": [0] + [lane.sites.relic_enclosure[0] for lane in lanes],
        "laneEnclosureY1": [0] + [lane.sites.relic_enclosure[1] for lane in lanes],
        "laneEnclosureX2": [0] + [lane.sites.relic_enclosure[2] for lane in lanes],
        "laneEnclosureY2": [0] + [lane.sites.relic_enclosure[3] for lane in lanes],
        "laneEconomyX1": [0] + [lane.economy[0] for lane in lanes],
        "laneEconomyY1": [0] + [lane.economy[1] for lane in lanes],
        "laneEconomyX2": [0] + [lane.economy[2] for lane in lanes],
        "laneEconomyY2": [0] + [lane.economy[3] for lane in lanes],
        "enemyType": enemies,
        # Whether each enemy type is a boss's, and the lives its leak costs, in enemyType order.
        "enemyBoss": [int(enemy in bosses) for enemy in enemies],
        "enemyLives": [balance.boss_leak_lives if enemy in bosses else 1 for enemy in enemies],
        # Each scheduled wave's enemy type, as an index in enemyType.
        "waveKind": [enemies.index(w.object_id) for w in balance.waves],
        "laneClass": list(LANE_CLASSES),
        "shopX1": [pad[0] for pad in pads],
        "shopY1": [pad[1] for pad in pads],
        "shopX2": [pad[2] for pad in pads],
        "shopY2": [pad[3] for pad in pads],
        "shopPrice": [0] + [p.kings for p in purchases],
        "shopMask": [0] + [p.mask for p in purchases],
        "shopRequires": [0] + [shop.get(p.requires).index if p.requires else 0 for p in purchases],
        # The population each purchase's units take. The siege's trebuchets take none.
        "shopPopulation": [0] + [taken[p.index] for p in purchases],
        "shopUpgrade": [0]
        + [TechInfo[p.effect.upgrade].ID if isinstance(p.effect, AgeUp) else 0 for p in purchases],
        "shopTech": [0] + [TechInfo[p.only_with[0]].ID if p.only_with else 0 for p in purchases],
        "spawnUnit": [e.unit for e in entries],
        "spawnGaia": [int(e.gaia) for e in entries],
        "spawnShared": [int(e.shared) for e in entries],
        "spawnX10": [e.x10 for e in entries],
        "spawnY10": [e.y10 for e in entries],
        "investMask": [p.mask for p in investments],
        "investPeriod": [e.period for e in invested],
        "investPays": [PAYOUTS.index(e.pays) for e in invested],
        "investAmount": [e.amount for e in invested],
        "investFamily": [families.index(e.family) if e.family else 0 for e in invested],
        # The tower definitions of each family, flattened: family f holds familyCount(f)
        # members from familyStart(f).
        "familyStart": [sum(len(m) for m in members[:f]) for f in range(len(members))],
        "familyCount": [len(m) for m in members],
        "familyUnit": [unit for m in members for unit in m],
        # The tower attack a purchase adds, and to which family.
        "shopAttack": [0]
        + [p.effect.amount if isinstance(p.effect, TowerAttack) else 0 for p in purchases],
        "shopAttackFamily": [0]
        + [
            families.index(p.effect.family) if isinstance(p.effect, TowerAttack) else 0
            for p in purchases
        ],
        "towerTech": [tech for _, tech in access],
    }
    texts: dict[str, list[str]] = {
        "waveKey": [wave.key for wave in balance.waves],
        "towerName": [name for name, _ in access],
        "difficultyName": [level.name for level in difficulty.levels],
        "modeName": [mode.title() for mode in MODES],
        "modeText": [
            "the scheduled waves, then victory",
            "waves keep coming and growing after the finale until the lane falls",
            "practice controls below the shop. The result counts the help used",
        ],
    }
    constants["cEnemyTypes"] = len(tables["enemyType"])
    constants["cEndlessUnits"] = len(tables["endlessUnit"])
    declaration = "extern const int" if extern else "const int"
    arrays = [table(name, values) for name, values in tables.items()]
    arrays += [sparse("spawnStart", starts), sparse("spawnCount", counts)]
    arrays += civilization_arrays(profiles, shop)
    return (
        "\n".join(f"{declaration} {name} = {value};" for name, value in constants.items())
        + "\n"
        + array_tables(arrays)
        + civilization_tables(profiles, shop, families)
        + "\n".join(strings(name, values) for name, values in texts.items())
    )


def render_xs(
    balance: Balance,
    lanes: tuple[EngineLane, ...],
    shop: Shop,
    profiles: Profiles,
    stock: Stock,
    keeper: Keeper,
    islets: SiegeRows,
) -> str:
    """Prefix the shared runtime with this build's constants and lookup tables.

    The runtime eliminates a lane once xsGetPlayerInGame turns false, which DE reports for
    defeated, resigned and dropped players. DE numbers a multiplayer game's players by their
    lobby colors and skips closed slots, so the runtime takes the highest-numbered computer in
    the game as the enemy rather than player 8. assets/runtime.xs is embedded verbatim in the
    game scenario, so notes about it live here rather than in its comments.
    """
    return render_prelude(balance, lanes, shop, profiles, stock, keeper, islets) + asset_text(
        "runtime.xs"
    )
