"""Trade income by route length, and how fast a raider kills a trader."""

from dataclasses import dataclass
from typing import Literal

from AoE2ScenarioParser.datasets.trigger_lists.action_type import ActionType
from AoE2ScenarioParser.datasets.trigger_lists.attack_stance import AttackStance
from AoE2ScenarioParser.datasets.trigger_lists.object_attribute import ObjectAttribute
from AoE2ScenarioParser.datasets.trigger_lists.operation import Operation

from ancienttdde.probes.arena import Arena, fit_traders, tile_text
from ancienttdde.probes.models import ProbeCase, ProbeDefinition, ProbeId
from ancienttdde.scenario.objects import TRADER_SIZE
from ancienttdde.scenario.triggers import TriggerHandle, condition, effect

HOME_X = 8
# Partner markets and docks stand this far east of the home ones: a short and a long route.
ROUTES = (("short", 28), ("long", 54))
LAND_Y = (12, 22)
WATER_Y = (36, 48)
CART_PAD, COG_PAD = (20, 24), (32, 24)
SMALL_PAD, ACCURATE_PAD = (44, 24), (56, 24)
KINGS = (40, 19)
PEN_WEST, PEN_EAST = 2, 8
RAID_TWO_TIMEOUT = 60

type Trader = Literal["cart", "cog"]


@dataclass(frozen=True)
class RaidPad:
    key: str
    label: str
    tile: tuple[int, int]
    # Each pair starts six tiles apart in its own pen or pool. The tile is the raider's.
    pairs: tuple[tuple[Trader, tuple[int, int]], ...]


RAIDS = (
    RaidPad("cart", "Raid 1 stock cart", CART_PAD, (("cart", (48, 4)),)),
    RaidPad("cog", "Raid 1 stock cog", COG_PAD, (("cog", (50, 58)),)),
    RaidPad("small", "Raid 2 small traders", SMALL_PAD, (("cart", (32, 4)), ("cog", (27, 58)))),
    RaidPad("accurate", "Raid 3 accurate galley", ACCURATE_PAD, (("cog", (4, 58)),)),
)

DEFINITION = ProbeDefinition(
    ProbeId.TRADE_INCOME,
    "Trade income and raider kill times",
    f"P1 has two home markets and two home docks at x={HOME_X} with allied P2 partners "
    f"{ROUTES[0][1] - HOME_X} and {ROUTES[1][1] - HOME_X} tiles east of them. One cart and one "
    "cog trade on each route from two seconds in. For manual orders, target P2's marked "
    "market or dock so the trader returns to P1. Gold starts at zero. Without Caravan, "
    "trips take a fifth longer than in the game. "
    "Each P1 raider holds fire until its pad sends it against P8's trader. The carts wait "
    "in northern pens. Each naval raid starts its cog's patrol before ordering the galley "
    "to attack. Start Raid 2 after both Raid 1 targets die. Start Raid 3 when both Raid 2 "
    f"targets die or {RAID_TWO_TIMEOUT} game seconds after Raid 2's start message, whichever "
    f"comes first. Kings wait at {tile_text(KINGS)}. Use Raid 1 as the baseline. The modeled "
    "20 seconds for a cart and 10 seconds for a cog are references.",
    (
        ProbeCase(
            "trade-income.cart-short",
            f"Watch the cart on the {ROUTES[0][1] - HOME_X}-tile land route for three returns.",
            "Record the gold each return adds and the seconds per round trip.",
        ),
        ProbeCase(
            "trade-income.cart-long",
            f"Watch the cart on the {ROUTES[1][1] - HOME_X}-tile land route for three returns.",
            "Record the gold each return adds and the seconds per round trip.",
        ),
        ProbeCase(
            "trade-income.cog-short",
            f"Watch the cog on the {ROUTES[0][1] - HOME_X}-tile water route for three returns.",
            "Record the gold each return adds and the seconds per round trip.",
        ),
        ProbeCase(
            "trade-income.cog-long",
            f"Watch the cog on the {ROUTES[1][1] - HOME_X}-tile water route for three returns.",
            "Record the gold each return adds and the seconds per round trip.",
        ),
        ProbeCase(
            "trade-income.raid-cart",
            f"For Raid 1, put a King on {tile_text(CART_PAD)} to attack the stock cart.",
            "Record the seconds from the first hit to the cart's death.",
        ),
        ProbeCase(
            "trade-income.raid-cog",
            f"For Raid 1, put a King on {tile_text(COG_PAD)} to attack the stock cog.",
            "Record the seconds from the first hit to the cog's death.",
        ),
        ProbeCase(
            "trade-income.raid-small",
            f"After Raid 1, put a King on {tile_text(SMALL_PAD)} to give P8's traders the "
            "game's size and attack the fresh cart and cog with stock accuracy.",
            f"The raid chat confirms a size of {TRADER_SIZE} for each target. Record their "
            "first-hit-to-death times from the replay and compare with Raid 1. "
            f"Note a timeout for any target still alive {RAID_TWO_TIMEOUT} game seconds after "
            "the raid starts. If the size check fails, record the case as blocked.",
        ),
        ProbeCase(
            "trade-income.raid-accurate",
            f"After Raid 2 ends or reaches its timeout, put a King on {tile_text(ACCURATE_PAD)} "
            "to give Raid 3's fire galley 100% accuracy and attack the last small cog.",
            f"The raid chat confirms the cog's size is {TRADER_SIZE}. Record the seconds "
            "from the first hit to its death and compare with Raid 1. If the size check "
            "fails, record the case as blocked.",
        ),
    ),
)


def raid_pair(
    arena: Arena,
    init: TriggerHandle,
    raid: TriggerHandle,
    key: str,
    trader: Trader,
    tile: tuple[int, int],
    label: str,
) -> tuple[int, int]:
    x, y = tile
    raider = "light-cavalry" if trader == "cart" else "fire-galley"
    left, right = x - PEN_WEST, x + PEN_EAST
    if trader == "cart":
        perimeter = {(col, row) for col in range(left, right + 1) for row in (y - 3, y + 3)}
        perimeter |= {(col, row) for row in range(y - 2, y + 3) for col in (left, right)}
        for col, row in sorted(perimeter):
            arena.unit(f"income.boundary.{key}.{col}.{row}", "hay-stack", 0, col, row)
    else:
        arena.terrain((left, y - 3, right, y + 4), 1)

    attacker = arena.unit(f"income.raider.{key}", raider, 1, x, y, label)
    prey = arena.unit(f"income.prey.{key}", trader, 8, x + 6, y, f"P8 {trader} for {label}")
    for player, unit in ((1, attacker), (8, prey)):
        effect(
            init,
            "change_object_stance",
            source_player=player,
            selected_object_ids=[unit],
            attack_stance=AttackStance.NO_ATTACK_STANCE,
        )
    if trader == "cog":
        effect(
            raid,
            "task_object",
            source_player=8,
            selected_object_ids=[prey],
            action_type=ActionType.PATROL,
            location_x=x,
            location_y=y + 3,
        )
    return attacker, prey


def report_raid_size(
    arena: Arena, raid: TriggerHandle, spec: RaidPad, trader: Trader, tile: tuple[int, int]
) -> None:
    # Scenario reference IDs address native effects. XS finds the live target in its own pen.
    x, _ = tile
    function = f"probeRaid{spec.key.title()}{trader.title()}Size"
    target = f"The {trader} for {spec.label}"
    script = f'''void {function}() {{
    int units = xsGetPlayerUnitIds(8, {arena.stock(trader)}, -1);
    for (index = 0; < xsArrayGetSize(units)) {{
        int unit = xsArrayGetInt(units, index);
        float x = xsVectorGetX(xsGetUnitPosition(unit));
        if ((x >= {x - PEN_WEST}.0) && (x < {x + PEN_EAST + 1}.0)
            && (xsGetUnitHitpoints(unit) > 0)) {{
            float delta = xsGetUnitAttribute(unit, cUnitSizeX) - {TRADER_SIZE};
            if ((delta > -0.001) && (delta < 0.001)) {{
                xsChatData("{target} has size {TRADER_SIZE}.");
            }} else {{
                xsChatData("{target} differs from size {TRADER_SIZE}. Mark this case blocked.");
            }}
            return;
        }}
    }}
    xsChatData("{target} is missing. Mark this case blocked.");
}}'''
    effect(raid, "script_call", message=script)


def build(arena: Arena, init: TriggerHandle) -> None:
    # Leave a land shore between the trade channel and the three raid pools.
    arena.terrain((0, 30, 63, 52), 1)
    endpoints: list[int] = []
    start = arena.trigger("income.start", looping=False)
    condition(start, "timer", timer=2)
    for kind, trader, rows in (("market", "cart", LAND_Y), ("dock", "cog", WATER_Y)):
        for (length, partner_x), y in zip(ROUTES, rows, strict=True):
            caption = f"P2 partner {kind}, {partner_x - HOME_X} tiles from home"
            endpoints.extend(
                arena.trade_pair(
                    start,
                    f"income.{trader}.{length}",
                    kind,
                    trader,
                    HOME_X,
                    partner_x,
                    y,
                    2,
                    caption,
                )
            )
    # Trade units keep no player in the game, so P8's prey needs a counted, protected King.
    endpoints.append(arena.unit("income.keeper", "king", 8, 61, 16, "P8 marker: stays"))
    arena.protect(init, endpoints)
    arena.kings("income.payment", 1, 6, *KINGS)
    for spec in RAIDS:
        name = f"income.raid.{spec.key}"
        pad = arena.pad(f"{name}.pad", *spec.tile, spec.label)
        raid = arena.trigger(name, looping=False)
        arena.on_pad(raid, pad)
        if spec.key == "small":
            effect(raid, "script_call", message=f"void fitRaidTraders() {{ {fit_traders(8)}}}")
        if spec.key in ("small", "accurate"):
            for victim, tile in spec.pairs:
                report_raid_size(arena, raid, spec, victim, tile)
        for victim, tile in spec.pairs:
            attacker, prey = raid_pair(
                arena, init, raid, f"{spec.key}.{victim}", victim, tile, spec.label
            )
            if spec.key == "accurate":
                effect(
                    raid,
                    "modify_object_attribute",
                    source_player=1,
                    selected_object_ids=[attacker],
                    object_attributes=ObjectAttribute.ACCURACY_PERCENT,
                    operation=Operation.SET,
                    quantity=100,
                )
            effect(
                raid,
                "change_object_stance",
                source_player=1,
                selected_object_ids=[attacker],
                attack_stance=AttackStance.AGGRESSIVE_STANCE,
            )
            effect(
                raid,
                "task_object",
                source_player=1,
                selected_object_ids=[attacker],
                location_object_reference=prey,
                action_type=ActionType.DEFAULT,
            )
        effect(raid, "send_chat", source_player=1, message=f"{spec.label} started.")
