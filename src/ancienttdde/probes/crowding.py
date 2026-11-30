"""Compare trader sizes at crowded markets and docks."""

from dataclasses import dataclass
from itertools import cycle

from AoE2ScenarioParser.datasets.trigger_lists.action_type import ActionType
from AoE2ScenarioParser.datasets.trigger_lists.capture_flag import CaptureFlag
from AoE2ScenarioParser.datasets.trigger_lists.comparison import Comparison
from AoE2ScenarioParser.datasets.trigger_lists.diplomacy_state import DiplomacyState
from AoE2ScenarioParser.datasets.trigger_lists.operation import Operation

from ancienttdde.models import Rect
from ancienttdde.probes.arena import Arena, fit_traders, tile_text
from ancienttdde.probes.models import ProbeCase, ProbeDefinition, ProbeId
from ancienttdde.scenario.objects import TRADER_SIZE
from ancienttdde.scenario.triggers import TriggerHandle, area, condition, effect

# The home row's owners from west to east. P1 has the middle home and P2 owns the partner row.
OWNERS = (8, 3, 4, 1, 5, 6, 7)
# Each trader has one home and a distinct ally's destination directly across the map.
NEIGHBOR_PLAYERS = (2, 1, 3)
NEIGHBOR_HOMES = (7, 8, *NEIGHBOR_PLAYERS, 7, 8)
NEIGHBOR_PARTNERS = (8, 7, 4, 5, 6, 8, 7)
NEIGHBOR_START_SECONDS = 2
WATER, DEEP_WATER, ROAD = 1, 22, 24
# Land: the pocket's Hay Stack wall runs down from the north edge for POCKET_DEPTH rows, a
# diagonal stretch runs from below it to the corridor's west wall, and a wall closes the
# corridor's east side.
POCKET_WALL_X, POCKET_DEPTH, CORRIDOR_WEST_X, CORRIDOR_EAST_X = 25, 7, 34, 63
# Water: the channel ends at CHANNEL_EAST_X. Beside its docks a pocket ends at the diagonal
# shore x + y = SHORE, and a pond lies beyond that shore down to POND_END_Y.
CHANNEL_EAST_X, SHORE, POND_END_Y = 20, 31, 12
# The traders P1 starts with near each home endpoint, and the batch More traders adds.
CROWD, BATCH = 80, 10
# More traders counts this down a second at a time and sends its batch at 1, so the native
# order reaches units the script has just created.
SEND_COUNTDOWN = 3
START_ROW, START_DEPTH = 22, 3
MORE_PAD = (27, 40)
KINGS = (22, 50)


@dataclass(frozen=True)
class Strip:
    medium: str
    building: str
    trader: str
    # DE's class of the medium's traders, which counts loaded carts too.
    trader_class: int
    footprint: int
    # The westmost home's anchor tile, then the homes' and the partners' rows.
    first_x: int
    home_y: int
    partner_y: int
    # Where the crowd waits, where More traders adds a batch, and the marked tile beyond the
    # diagonal stretch that closes the pocket.
    crowd: Rect
    pocket: Rect
    beyond: tuple[int, int]
    # The columns of the stock and small start pads.
    start_columns: tuple[int, int]


# Markets along the north edge and their allied partners along the south edge.
LAND = Strip(
    medium="land",
    building="market",
    trader="cart",
    trader_class=919,
    footprint=4,
    first_x=37,
    home_y=2,
    partner_y=62,
    crowd=(39, 7, 58, 10),
    pocket=(POCKET_WALL_X + 1, 0, CORRIDOR_WEST_X, POCKET_DEPTH - 1),
    beyond=(28, 11),
    start_columns=(22, 25),
)
# Docks across the north end of the channel and their partners across the south end.
SEA = Strip(
    medium="water",
    building="dock",
    trader="cog",
    trader_class=902,
    footprint=3,
    first_x=1,
    home_y=1,
    partner_y=62,
    crowd=(1, 7, 20, 10),
    pocket=(CHANNEL_EAST_X + 1, 0, POCKET_WALL_X - 1, POCKET_DEPTH - 1),
    beyond=(23, 11),
    start_columns=(28, 31),
)
STRIPS = (LAND, SEA)
SIZES = ("stock", "small")


def pad_tile(strip: Strip, size: str) -> tuple[int, int]:
    return strip.start_columns[SIZES.index(size)], START_ROW


DEFINITION = ProbeDefinition(
    ProbeId.TRADE_CROWDING,
    "Trade crowding at touching markets and docks",
    "Seven markets touch along the north edge between Hay Stack walls, P1's in the middle and "
    "passive players' around it. Allied P2 owns the touching partners along the south edge. "
    "Seven docks and their partners do the same in the water channel to the west. A pocket "
    "beside each home row ends in a diagonal stretch, as in the game. "
    f"P1's {CROWD} carts and {CROWD} cogs wait near their own market and dock. "
    "Caravan is researched. Restart the scenario between runs. "
    "Each start pad has its own entrance from the south. "
    f"Send a King to land stock {tile_text(pad_tile(LAND, 'stock'))}, land small "
    f"{tile_text(pad_tile(LAND, 'small'))}, water stock {tile_text(pad_tile(SEA, 'stock'))} or "
    f"water small {tile_text(pad_tile(SEA, 'small'))}. Small pads set size and clearance to "
    f"{TRADER_SIZE} tiles. The pad starts trade with P2 for that medium, and the others "
    "stay put. Send newly trained traders to the marked P2 market or dock so they return to P1. "
    f"A King on More traders {tile_text(MORE_PAD)} adds {BATCH} traders of the running "
    "medium in its pocket and sends them to trade. Every 30 seconds the chat reports gold "
    "since the start, trader count, stalls seen in that interval, and ranges for both axes of "
    "size and clearance. A trader stalls when it stays within 2 tiles of a spot for 20 seconds "
    f"or more. Stalls that clear before the report are included. Kings wait at {tile_text(KINGS)}.",
    (
        ProbeCase(
            "trade-crowding.land",
            "Run land stock, then land small, for about 5 minutes each. If stock never "
            "stalls, run both again with the same More traders batches.",
            "Record the gold and stalls from the chat. Small shows no sustained "
            "stall and at least the stock run's gold. If small stalls too, Obstruction Type 0 "
            "is the next thing to try.",
        ),
        ProbeCase(
            "trade-crowding.water",
            "Run water stock, then water small, for about 5 minutes each. If stock never "
            "stalls, run both again with the same More traders batches.",
            "Record the gold and stalls from the chat. Small shows no sustained "
            "stall and at least the stock run's gold. If small stalls too, Obstruction Type 0 "
            "is the next thing to try.",
        ),
        ProbeCase(
            "trade-crowding.live-size",
            "In each small run, train a trader of its medium and add a More traders batch, then "
            "read the chat's size and clearance ranges, loaded carts included.",
            f"Size X, size Y, clearance X and clearance Y each read {TRADER_SIZE}. "
            "Record the axis and range of any value that differs.",
        ),
        ProbeCase(
            "trade-crowding.walls",
            f"In the small runs, order a cart to {tile_text(LAND.beyond)} and a cog to "
            f"{tile_text(SEA.beyond)}, the marked tiles beyond the diagonal stretches.",
            "They go around or stop at the stretch, never through it.",
        ),
        ProbeCase(
            "trade-crowding.selection",
            "Click single traders in a pile at a market or dock.",
            "Each click selects one trader.",
        ),
    ),
)


NEIGHBORS_DEFINITION = ProbeDefinition(
    ProbeId.TRADE_NEIGHBORS,
    "Trade on neighboring routes",
    f"P1, P2 and P3 each have {CROWD} carts and {CROWD} cogs with Caravan and "
    f"{TRADER_SIZE} tile size and clearance. All six groups get their trade orders "
    f"together after {NEIGHBOR_START_SECONDS} game seconds. P2 takes the left route to P4, "
    "P1 the center route to P5, and P3 the right route to P6. The three destinations touch "
    "in each row, and traders return to their own building on the north edge.",
    (
        ProbeCase(
            "trade-neighbors.crowding",
            "Watch the neighboring markets and docks at both ends for about five minutes.",
            "All three owners make repeat deliveries on land and water. Record the owner, "
            "medium and location of any crowd that stays stuck.",
        ),
    ),
)


def lay_terrain(arena: Arena) -> None:
    """The channel, the pocket beside its docks, and the pond beyond the pocket's diagonal
    shore, which touches the pocket at corners only. Road and deep water mark the tiles
    beyond the diagonal stretches."""
    arena.terrain((0, 0, CHANNEL_EAST_X, 63), WATER)
    west, _, east, _ = SEA.pocket
    for x in range(west, east + 1):
        for y in range(POND_END_Y + 1):
            if x + y < SHORE or (x > west and x + y > SHORE):
                arena.terrain((x, y, x, y), WATER)
    arena.terrain((*SEA.beyond, *SEA.beyond), DEEP_WATER)
    arena.terrain((*LAND.beyond, *LAND.beyond), ROAD)


def lay_walls(arena: Arena, *, with_start_pads: bool = True) -> None:
    """Hay Stacks down from the north edge beside the pocket, diagonally on to the corridor's
    west wall, and along both sides of the corridor, as beside the game's markets."""
    steps = CORRIDOR_WEST_X - POCKET_WALL_X - 1
    hay = {(POCKET_WALL_X, y) for y in range(POCKET_DEPTH)}
    hay |= {(POCKET_WALL_X + 1 + step, POCKET_DEPTH + step) for step in range(steps)}
    hay |= {(CORRIDOR_WEST_X, y) for y in range(POCKET_DEPTH + steps - 1, 64)}
    hay |= {(CORRIDOR_EAST_X, y) for y in range(64)}
    if with_start_pads:
        # The walls give each start pad its own approach from the south.
        for strip in STRIPS:
            for x in strip.start_columns:
                hay |= {(column, START_ROW - 1) for column in range(x - 1, x + 3)}
                hay |= {
                    (column, y)
                    for column in (x - 1, x + 2)
                    for y in range(START_ROW, START_ROW + START_DEPTH)
                }
    for x, y in sorted(hay):
        arena.unit(f"crowding.hay.{x}.{y}", "hay-stack", 0, x, y)


def lay_rows(
    arena: Arena,
    strip: Strip,
    homes: tuple[int, ...],
    partners: tuple[int, ...],
    trading_players: tuple[int, ...],
) -> tuple[dict[int, int], list[int]]:
    """Place both touching rows. Return each trading player's destination and all endpoints."""
    endpoints: list[int] = []
    destinations: dict[int, int] = {}
    for index, (owner, partner) in enumerate(zip(homes, partners, strict=True)):
        x = strip.first_x + index * strip.footprint
        trades = owner in trading_players
        endpoints.append(
            arena.unit(
                f"crowding.{strip.building}.home.{index}",
                strip.building,
                owner,
                x,
                strip.home_y,
                f"P{owner} home {strip.building}" if trades else "",
            )
        )
        across = arena.unit(
            f"crowding.{strip.building}.partner.{index}",
            strip.building,
            partner,
            x,
            strip.partner_y,
            f"P{partner} trade partner {strip.building}" if trades else "",
            capture_flag=CaptureFlag.NEVER,
        )
        endpoints.append(across)
        if trades:
            destinations[owner] = across
    return destinations, endpoints


def place_crowds(arena: Arena, strip: Strip, players: tuple[int, ...]) -> dict[int, list[int]]:
    """Give each player a full crowd at the same end of the strip."""
    crowds: dict[int, list[int]] = {player: [] for player in players}
    x1, y1, x2, y2 = strip.crowd
    rows = (y2 - y1 + 1) * len(players)
    # Interleave players so each crowd starts at similar distances from its destination.
    owners = cycle(players)
    for y in range(y1, y1 + rows):
        for x in range(x1, x2 + 1):
            player = next(owners)
            unit = arena.unit(f"crowding.{strip.trader}.{x}.{y}", strip.trader, player, x, y)
            crowds[player].append(unit)
    return crowds


def start(
    arena: Arena, strip: Strip, code: int, size: str, crowd: list[int], partner: int
) -> TriggerHandle:
    """Apply the selected size and start trade for the pad's medium."""
    trigger = arena.trigger(f"crowding.{strip.medium}.{size}", looping=False)
    x, y = pad_tile(strip, size)
    arena.unit(f"crowding.pad.{strip.medium}.{size}", "sign", 0, x + 1, y, f"{strip.medium} {size}")
    pad = (x, y, x + 1, y + START_DEPTH - 1)
    arena.terrain(pad, 4)
    arena.on_pad(trigger, pad)
    fit = fit_traders(1) if size == "small" else ""
    x1, y1, x2, y2 = strip.pocket
    begin = (
        f"ancientCrowdingStart({code}, {SIZES.index(size)}, {arena.stock(strip.trader)}, "
        f"{strip.trader_class}, {x1}, {y1}, {x2}, {y2}); "
    )
    name = f"probeCrowding{strip.medium.title()}{size.title()}"
    effect(trigger, "script_call", message=f"void {name}() {{ {fit}{begin}}}")
    arena.set_value(trigger, "crowding.medium", code)
    effect(
        trigger,
        "task_object",
        source_player=1,
        selected_object_ids=crowd,
        location_object_reference=partner,
        action_type=ActionType.DEFAULT,
    )
    return trigger


def more_traders(arena: Arena, partners: dict[str, int]) -> None:
    """A King on the pad adds a batch of the running medium's traders in its pocket. Once the
    countdown reaches 1, that medium's trigger sends them to trade with P1's partner."""
    pad = arena.pad("crowding.pad.more", *MORE_PAD, "More traders")
    more = arena.trigger("crowding.more", looping=True)
    arena.on_pad(more, pad)
    arena.value(more, "crowding.medium", 0, Comparison.LARGER)
    arena.value(more, "crowding.more.wait", 0)
    arena.pay(more, pad, 1, 1)
    batch = f"void probeCrowdingMore() {{ ancientCrowdingMore({BATCH}); }}"
    effect(more, "script_call", message=batch)
    arena.set_value(more, "crowding.more.wait", SEND_COUNTDOWN)
    clock = arena.trigger("crowding.more.clock", looping=True)
    condition(clock, "timer", timer=1)
    arena.value(clock, "crowding.more.wait", 1, Comparison.LARGER)
    arena.set_value(clock, "crowding.more.wait", 1, Operation.SUBTRACT)
    for code, strip in enumerate(STRIPS, 1):
        send = arena.trigger(f"crowding.more.{strip.medium}", looping=True)
        arena.value(send, "crowding.medium", code)
        arena.value(send, "crowding.more.wait", 1)
        effect(
            send,
            "task_object",
            source_player=1,
            object_list_unit_id=arena.stock(strip.trader),
            location_object_reference=partners[strip.medium],
            action_type=ActionType.DEFAULT,
            **area(strip.pocket),
        )
        arena.set_value(send, "crowding.more.wait", 0)


def build(arena: Arena, init: TriggerHandle) -> None:
    arena.resources(init, 10000)
    arena.research(init, "FEUDAL_AGE")
    # The game's lanes start with it.
    arena.research(init, "CARAVAN")
    lay_terrain(arena)
    lay_walls(arena)
    arena.variable("crowding.medium")
    arena.variable("crowding.more.wait")
    endpoints: list[int] = []
    partners: dict[str, int] = {}
    starts: list[TriggerHandle] = []
    for code, strip in enumerate(STRIPS, 1):
        destinations, placed = lay_rows(arena, strip, OWNERS, (2,) * len(OWNERS), (1,))
        endpoints += placed
        partner = destinations[1]
        partners[strip.medium] = partner
        crowd = place_crowds(arena, strip, (1,))[1]
        starts += [start(arena, strip, code, size, crowd, partner) for size in SIZES]
    for trigger in starts:
        for other in starts:
            if other.trigger_id != trigger.trigger_id:
                effect(trigger, "deactivate_trigger", trigger_id=other.trigger_id)
    more_traders(arena, partners)
    arena.protect(init, endpoints)
    arena.kings("crowding.payment", 1, 12, *KINGS)


def build_neighbors(arena: Arena, init: TriggerHandle) -> None:
    lay_terrain(arena)
    lay_walls(arena, with_start_pads=False)
    alliances: list[tuple[int, int]] = [(1, 3), (2, 3)]
    alliances.extend(
        (home, partner)
        for home, partner in zip(NEIGHBOR_HOMES, NEIGHBOR_PARTNERS, strict=True)
        if home in NEIGHBOR_PLAYERS
    )
    for player, ally in alliances:
        effect(
            init,
            "change_diplomacy",
            source_player=player,
            target_player=ally,
            diplomacy=DiplomacyState.ALLY,
            mutual_diplomacy=True,
        )
    for player in NEIGHBOR_PLAYERS:
        arena.research(init, "FEUDAL_AGE", player=player)
        arena.research(init, "CARAVAN", player=player)
        fit = fit_traders(player)
        effect(init, "script_call", message=f"void fitNeighborTraders{player}() {{ {fit}}}")

    start_all = arena.trigger("neighbors.start", looping=False)
    condition(start_all, "timer", timer=NEIGHBOR_START_SECONDS)
    endpoints: list[int] = []
    for strip in STRIPS:
        destinations, placed = lay_rows(
            arena, strip, NEIGHBOR_HOMES, NEIGHBOR_PARTNERS, NEIGHBOR_PLAYERS
        )
        endpoints += placed
        for player, traders in place_crowds(arena, strip, NEIGHBOR_PLAYERS).items():
            effect(
                start_all,
                "task_object",
                source_player=player,
                selected_object_ids=traders,
                location_object_reference=destinations[player],
                action_type=ActionType.DEFAULT,
            )
    arena.protect(init, endpoints)
    effect(start_all, "send_chat", source_player=1, message="Trade orders sent to P1, P2 and P3.")
