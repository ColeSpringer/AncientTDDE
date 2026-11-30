"""Per-probe trigger and placement checks over the generated suite."""

import math

import pytest
from conftest import (
    BARRACKS,
    KING,
    ROOT,
    ProbeSuite,
    attr_int,
    attr_list,
    attr_number,
    attr_text,
    load_scenario,
    probe_snapshot,
    tiles,
    triggers_by_name,
    variables_by_name,
)

from ancienttdde.scenario.snapshot import MapUnit, ScenarioSnapshot, TriggerRecord


def test_siege_life_markers_are_counted_objects_distinct_from_payment_kings(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    request = triggers_by_name(snapshot)["siege.p8.purchase"]
    life = {
        attr_int(c["attributes"], "object_list")
        for c in request["conditions"]
        if c["type"] == "own_objects" and c["attributes"]["source_player"] == 8
    }
    assert life == {BARRACKS}
    kept = [u for u in snapshot["units"] if u["player_id"] == 8 and u["unit_const"] in life]
    assert len(kept) == 1
    # Nobody receives stockpile resources in this arena, so the Barracks cannot train units.
    grants = [
        e["attributes"]
        for t in snapshot["triggers"]
        for e in t["effects"]
        if e["type"] == "modify_resource"
        and e["attributes"]["tribute_list"] in {0, 1, 2, 3}
        and attr_number(e["attributes"], "quantity") > 0
    ]
    assert grants == []
    stockpiles = {(p["food"], p["wood"], p["gold"], p["stone"]) for p in snapshot["players"][1:]}
    assert stockpiles == {(0, 0, 0, 0)}


@pytest.mark.parametrize("name,partner_owner", [("trade", 2), ("trade-gaia", 0)])
def test_trade_comparisons_have_one_unambiguous_home_per_medium(
    probe_suite: ProbeSuite, name: str, partner_owner: int
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, name)
    for building, trader in ((84, 128), (45, 17)):
        endpoints = [u for u in snapshot["units"] if u["unit_const"] == building]
        assert sorted(u["player_id"] for u in endpoints) == sorted([1, partner_owner])
        home = next(u for u in endpoints if u["player_id"] == 1)
        partner = next(u for u in endpoints if u["player_id"] == partner_owner)
        assert home["x"] < partner["x"] and home["y"] == partner["y"]
        if partner_owner == 0:
            assert partner.get("capture_flag") == 0
        traders = [u for u in snapshot["units"] if u["unit_const"] == trader]
        assert len(traders) == 1 and traders[0]["player_id"] == 1
        task = next(
            e["attributes"]
            for e in triggers_by_name(snapshot)["trade.start"]["effects"]
            if e["type"] == "task_object"
            and e["attributes"]["selected_object_ids"] == [traders[0]["reference_id"]]
        )
        assert task["location_object_reference"] == partner["reference_id"]
        assert task["source_player"] == 1


@pytest.mark.parametrize("name", ["trade", "trade-gaia"])
def test_endpoint_attackers_wait_for_the_protection_control_pad(
    probe_suite: ProbeSuite, name: str
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, name)
    attack = triggers_by_name(snapshot)["trade.attack.endpoints"]
    assert any(c["type"] == "objects_in_area" for c in attack["conditions"])
    assert not any(c["type"] == "timer" for c in attack["conditions"])
    initialization = triggers_by_name(snapshot)["probe.initialize"]
    attackers = [
        u for u in snapshot["units"] if u["player_id"] == 8 and u["unit_const"] in {448, 539}
    ]
    idle = {
        i
        for e in initialization["effects"]
        if e["type"] == "change_object_stance" and e["attributes"]["attack_stance"] == 3
        for i in attr_list(e["attributes"], "selected_object_ids")
    }
    assert {u["reference_id"] for u in attackers} <= idle


def test_payment_trigger_consumes_only_the_price_and_preserves_rejected_kings(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "payments")
    purchase = triggers_by_name(snapshot)["shop.purchase"]
    threshold = next(
        c["attributes"] for c in purchase["conditions"] if c["type"] == "objects_in_area"
    )
    payment = next(e["attributes"] for e in purchase["effects"] if e["type"] == "remove_object")
    assert threshold["quantity"] == payment["max_units_affected"] == 3
    assert threshold["object_list"] == payment["object_list_unit_id"] == 434
    assert threshold["source_player"] == payment["source_player"] == 1
    assert [threshold[f"area_{k}"] for k in ("x1", "y1", "x2", "y2")] == [
        payment[f"area_{k}"] for k in ("x1", "y1", "x2", "y2")
    ]
    assert purchase["looping"]
    rejected = triggers_by_name(snapshot)["shop.rejected"]
    assert all(e["type"] not in {"remove_object", "modify_resource"} for e in rejected["effects"])


def test_tower_bonus_targets_explicit_types_and_upgrade_controls(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "towers")
    bonus = triggers_by_name(snapshot)["tower.bonus"]
    changes = [e["attributes"] for e in bonus["effects"] if e["type"] == "modify_attribute"]
    assert {attr_int(e, "object_list_unit_id") for e in changes} == {79, 234, 235}
    assert all(e["armour_attack_quantity"] == 4 and e["armour_attack_class"] == 3 for e in changes)
    assert not bonus["looping"]
    technologies = {
        attr_int(e["attributes"], "technology")
        for t in snapshot["triggers"]
        for e in t["effects"]
        if e["type"] == "research_technology"
    }
    assert {101, 102, 103, 140, 63} <= technologies


def test_tower_script_pads_add_attack_past_255_and_test_the_class_packing(
    probe_suite: ProbeSuite,
) -> None:
    from ancienttdde.probes.towers import DEFINITION

    directory, _ = probe_suite
    triggers = triggers_by_name(probe_snapshot(directory, "towers"))
    calls: dict[str, list[str]] = {}
    for name in ("tower.beyond", "tower.encoding"):
        trigger = triggers[name]
        assert not trigger["looping"]
        assert any(c["type"] == "objects_in_area" for c in trigger["conditions"])
        calls[name] = [
            attr_text(e["attributes"], "message")
            for e in trigger["effects"]
            if e["type"] == "script_call"
        ]
    # The pierce class (3) packed with each step: 3 * 256 + 255, then 3 * 256 + 45, on the
    # Watch Tower, Guard Tower and Keep, as the game raises them, so upgrades keep the bonus.
    [beyond] = calls["tower.beyond"]
    [encoding] = calls["tower.encoding"]
    # Each pad says in the chat that its script ran, so a script call DE skipped is not read
    # as a result.
    assert 'xsChatData("Script pad: ' in beyond and 'xsChatData("Encoding pad: ' in encoding
    for tower in (79, 234, 235):
        assert f"xsEffectAmount(cAddAttribute, {tower}, cAttack, 1023.0, 1);" in beyond
        assert f"xsEffectAmount(cAddAttribute, {tower}, cAttack, 813.0, 1);" in beyond
        # The same class in the upper 16 bits instead: 3 * 65536 + 7.
        assert f"xsEffectAmount(cAddAttribute, {tower}, cAttack, 196615.0, 1);" in encoding
    assert {"towers.beyond-255", "towers.encoding", "towers.beyond-persists"} <= {
        case.id for case in DEFINITION.cases
    }


@pytest.mark.parametrize("name", ["trade", "trade-gaia", "raiders"])
def test_trade_endpoints_are_protected_and_traders_remain_attackable(
    probe_suite: ProbeSuite, name: str
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, name)
    protected = {
        i
        for t in snapshot["triggers"]
        for e in t["effects"]
        if e["type"] == "disable_unit_attackable"
        for i in attr_list(e["attributes"], "selected_object_ids")
    }
    assert protected
    units = {u["reference_id"]: u for u in snapshot["units"]}
    assert {units[i]["unit_const"] for i in protected} >= {84, 45}
    assert all(units[i]["unit_const"] not in {128, 17} for i in protected)


def test_raider_payment_gates_accept_three_owner_kings(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "raiders")
    for name in ("land", "naval"):
        purchase = triggers_by_name(snapshot)[f"raider.{name}.purchase"]
        payment = next(
            c["attributes"] for c in purchase["conditions"] if c["type"] == "objects_in_area"
        )
        assert payment["quantity"] == 3 and payment["object_list"] == KING
        assert payment["source_player"] == 1
    assert any(u["unit_const"] == 1776 for u in snapshot["units"])


def variable_names(scenario: ScenarioSnapshot) -> dict[int, str]:
    return {identifier: name for name, identifier in variables_by_name(scenario).items()}


def variable_conditions(row: TriggerRecord, names: dict[int, str]) -> dict[tuple[str, int], int]:
    return {
        (names[attr_int(attributes, "variable")], attr_int(attributes, "comparison")): attr_int(
            attributes, "quantity"
        )
        for c in row["conditions"]
        if c["type"] == "variable_value"
        for attributes in (c["attributes"],)
    }


def variable_effects(row: TriggerRecord, names: dict[int, str]) -> dict[tuple[str, int], int]:
    return {
        (names[attr_int(attributes, "variable")], attr_int(attributes, "operation")): attr_int(
            attributes, "quantity"
        )
        for e in row["effects"]
        if e["type"] == "change_variable"
        for attributes in (e["attributes"],)
    }


EQUAL, LARGER, LARGER_OR_EQUAL = 0, 2, 4


SET, ADD, SUBTRACT = 1, 2, 3


def test_siege_claims_lock_before_payment_and_cleans_both_forms(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    names = variable_names(snapshot)
    for player in (1, 8):
        purchase = triggers_by_name(snapshot)[f"siege.p{player}.purchase"]
        assert purchase["effects"][0]["type"] == "change_variable"
        owner = purchase["effects"][0]["attributes"]
        assert owner["quantity"] == player and names[attr_int(owner, "variable")] == "siege.owner"
        assert variable_conditions(purchase, names)[("siege.owner", EQUAL)] == 0
        assert (
            next(e["attributes"] for e in purchase["effects"] if e["type"] == "remove_object")[
                "max_units_affected"
            ]
            == 25
        )
        for ending in ("expiry", "eliminated", "defeated"):
            cleanup = triggers_by_name(snapshot)[f"siege.p{player}.{ending}"]
            removed = {
                attr_int(e["attributes"], "object_list_unit_id")
                for e in cleanup["effects"]
                if e["type"] == "remove_object"
            }
            assert {42, 331} <= removed
            assert variable_effects(cleanup, names)[("siege.owner", SET)] == 0


def test_siege_stage_timing_uses_variables_instead_of_reactivated_timers(
    probe_suite: ProbeSuite,
) -> None:
    # A Timer condition keeps its elapsed count while its trigger is disabled, so a one-shot
    # stage trigger that is activated again fires at once. Stages therefore stay enabled and
    # looping, and compare a seconds variable that a one-second clock advances.
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    names = variable_names(snapshot)
    assert not any(
        e["type"] in {"activate_trigger", "deactivate_trigger"}
        for t in snapshot["triggers"]
        for e in t["effects"]
    )
    for row in snapshot["triggers"]:
        if row["name"].startswith("siege.") and not row["name"].endswith(".control"):
            assert row["enabled"] and row["looping"], row["name"]
        for c in row["conditions"]:
            if c["type"] == "timer":
                assert c["attributes"]["timer"] == 1 and row["looping"], row["name"]
    clock = triggers_by_name(snapshot)["siege.clock"]
    assert variable_conditions(clock, names) == {("siege.phase", LARGER): 0}
    assert variable_effects(clock, names) == {("siege.elapsed", ADD): 1}
    for player in (1, 8):
        purchase = triggers_by_name(snapshot)[f"siege.p{player}.purchase"]
        assert variable_effects(purchase, names) == {
            ("siege.owner", SET): player,
            ("siege.phase", SET): 1,
            ("siege.elapsed", SET): 0,
        }
        warning = triggers_by_name(snapshot)[f"siege.p{player}.warning"]
        assert variable_conditions(warning, names) == {
            ("siege.owner", EQUAL): player,
            ("siege.phase", EQUAL): 1,
            ("siege.elapsed", LARGER_OR_EQUAL): 10,
        }
        assert variable_effects(warning, names) == {
            ("siege.phase", SET): 2,
            ("siege.elapsed", SET): 0,
        }
        expiry = triggers_by_name(snapshot)[f"siege.p{player}.expiry"]
        assert variable_conditions(expiry, names) == {
            ("siege.owner", EQUAL): player,
            ("siege.phase", EQUAL): 2,
            ("siege.elapsed", LARGER_OR_EQUAL): 60,
        }
        assert variable_effects(expiry, names) == {
            ("siege.owner", SET): 0,
            ("siege.phase", SET): 0,
            ("siege.shared.cooldown", SET): 60,
            (f"siege.p{player}.cooldown", SET): 120,
        }


def test_siege_cooldowns_count_down_and_gate_the_next_purchase(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    names = variable_names(snapshot)
    for key in ("siege.shared", "siege.p1", "siege.p8"):
        clock = triggers_by_name(snapshot)[f"{key}.clock"]
        assert variable_conditions(clock, names) == {(f"{key}.cooldown", LARGER): 0}
        assert variable_effects(clock, names) == {(f"{key}.cooldown", SUBTRACT): 1}
    for player in (1, 8):
        purchase = triggers_by_name(snapshot)[f"siege.p{player}.purchase"]
        gates = variable_conditions(purchase, names)
        assert gates[("siege.shared.cooldown", EQUAL)] == 0
        assert gates[(f"siege.p{player}.cooldown", EQUAL)] == 0
        assert (f"siege.p{8 if player == 1 else 1}.cooldown", EQUAL) not in gates


def test_siege_cleanup_waits_until_the_owner_has_no_life_marker(probe_suite: ProbeSuite) -> None:
    # Own Fewer Objects is inclusive: it holds when the player owns at most the quantity, so
    # quantity 1 would hold while the single Barracks still stands and cancel every siege.
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    for player in (1, 8):
        eliminated = triggers_by_name(snapshot)[f"siege.p{player}.eliminated"]
        [marker] = [
            c["attributes"] for c in eliminated["conditions"] if c["type"] != "variable_value"
        ]
        assert marker["object_list"] == BARRACKS
        assert marker["source_player"] == player
        assert marker["quantity"] == 0


def test_siege_trebuchets_spawn_deployed(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    created = [
        e["attributes"]["object_list_unit_id"]
        for t in snapshot["triggers"]
        for e in t["effects"]
        if e["type"] == "create_object"
    ]
    assert created and set(created) == {42}


def test_siege_rival_kings_cannot_walk_off_their_pad(probe_suite: ProbeSuite) -> None:
    # The engine walks a computer player's Kings into any garrisonable building it owns,
    # regardless of the AI script, so P8's payment Kings are made immobile while P1's stay
    # movable for the human tester.
    directory, _ = probe_suite
    scenario = load_scenario(directory / "siege.aoe2scenario")
    initialization = scenario.sections["Triggers"].trigger_data[0]
    frozen = {
        (e.source_player, e.object_list_unit_id): e.quantity_float
        for e in initialization.effect_data
        if e.effect_type == 51 and e.object_attributes == 5
    }
    assert frozen[(8, KING)] == 0.0
    assert (1, KING) not in frozen
    assert {frozen[(p, unit)] for p in (1, 8) for unit in (42, 331)} == {0.0}


def test_siege_islets_are_isolated_and_both_positions_can_reach_rival_towers(
    probe_suite: ProbeSuite,
) -> None:
    from ancienttdde.map.geometry import flood

    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    land = {(i % 64, i // 64) for i, tile in enumerate(tiles(snapshot)) if tile[0] in {0, 4}}
    for player, rival in ((1, 8), (8, 1)):
        target = next(
            u for u in snapshot["units"] if u["player_id"] == rival and u["unit_const"] == 235
        )
        warning = triggers_by_name(snapshot)[f"siege.p{player}.warning"]
        placements = [e["attributes"] for e in warning["effects"] if e["type"] == "create_object"]
        assert len(placements) == 2
        for placement in placements:
            x, y = attr_int(placement, "location_x"), attr_int(placement, "location_y")
            assert math.dist((x, y), (target["x"], target["y"])) <= 15
            assert flood({(x, y)}, land) == {
                (px, py) for px in range(x - 1, x + 2) for py in range(y - 1, y + 2)
            }


def test_siege_reserve_payment_can_exercise_buyer_cooldown(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    request = triggers_by_name(snapshot)["siege.p1.purchase"]
    pad = next(c["attributes"] for c in request["conditions"] if c["type"] == "objects_in_area")
    spare_kings = [
        u
        for u in snapshot["units"]
        if u["player_id"] == 1
        and u["unit_const"] == 434
        and not (
            attr_int(pad, "area_x1") <= u["x"] < attr_int(pad, "area_x2") + 1
            and attr_int(pad, "area_y1") <= u["y"] < attr_int(pad, "area_y2") + 1
        )
    ]
    assert len(spare_kings) >= 25


def test_siege_visible_countdowns_use_game_seconds(probe_suite: ProbeSuite) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "siege")
    displayed = [
        e["attributes"]
        for row in snapshot["triggers"]
        for e in row["effects"]
        if e["type"] == "display_timer"
    ]
    assert displayed and all(d["time_unit"] == 2 for d in displayed)
    assert {attr_int(d, "display_time") for d in displayed} == {10, 60, 120}
    # The buyer cooldown is shown beside the shared cooldown instead of replacing it.
    for row in snapshot["triggers"]:
        shown = [e["attributes"] for e in row["effects"] if e["type"] == "display_timer"]
        assert len({attr_int(d, "timer") for d in shown}) == len(shown), row["name"]


def units_of(snapshot: ScenarioSnapshot, player: int, kind: int) -> list[MapUnit]:
    return [u for u in snapshot["units"] if u["player_id"] == player and u["unit_const"] == kind]


def test_trade_income_routes_pair_each_trader_with_a_partner_at_a_known_distance(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-income")
    triggers = triggers_by_name(snapshot)
    for building, trader in ((84, 128), (45, 17)):
        homes = units_of(snapshot, 1, building)
        partners = units_of(snapshot, 2, building)
        assert len(homes) == 2 and len(partners) == 2
        assert all(p.get("capture_flag") == 0 for p in partners)
        traders = units_of(snapshot, 1, trader)
        assert len(traders) == 2
        lengths: list[float] = []
        for unit in traders:
            task = next(
                e["attributes"]
                for e in triggers["income.start"]["effects"]
                if e["type"] == "task_object"
                and e["attributes"]["selected_object_ids"] == [unit["reference_id"]]
            )
            assert task["source_player"] == 1 and task["action_type"] == 0
            partner = next(
                p for p in partners if p["reference_id"] == task["location_object_reference"]
            )
            home = min(homes, key=lambda h: abs(h["y"] - partner["y"]))
            assert home["y"] == partner["y"]
            lengths.append(partner["x"] - home["x"])
        # A short and a long route, so the income's growth with distance can be read.
        assert sorted(lengths) == [20, 46]


# Each raid pad's trigger, in the order the raids run, and the light cavalry (546) or fire
# galley (1103) it sends against a P8 trade cart (128) or trade cog (17).
INCOME_RAIDS = {
    "income.raid.cart": [(546, 128)],
    "income.raid.cog": [(1103, 17)],
    "income.raid.small": [(546, 128), (1103, 17)],
    "income.raid.accurate": [(1103, 17)],
}
AGGRESSIVE, NO_ATTACK = 0, 3


def test_trade_income_raiders_hold_fire_until_their_pad_turns_them_aggressive(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-income")
    triggers = triggers_by_name(snapshot)
    units = {u["reference_id"]: u for u in snapshot["units"]}
    attackers = [
        u for u in snapshot["units"] if u["player_id"] == 1 and u["unit_const"] in (546, 1103)
    ]
    prey = [u for u in snapshot["units"] if u["player_id"] == 8 and u["unit_const"] in (128, 17)]
    assert len(attackers) == len(prey) == 5
    held = {
        i
        for e in triggers["probe.initialize"]["effects"]
        if e["type"] == "change_object_stance" and e["attributes"]["attack_stance"] == NO_ATTACK
        for i in attr_list(e["attributes"], "selected_object_ids")
    }
    assert {u["reference_id"] for u in attackers + prey} <= held
    sent: list[int] = []
    hunted: list[int] = []
    for name, pairs in INCOME_RAIDS.items():
        raid = triggers[name]
        assert not raid["looping"]
        assert [c["type"] for c in raid["conditions"]] == ["objects_in_area"]
        player_effects = [e for e in raid["effects"] if e["attributes"].get("source_player") == 1]
        kinds = [e["type"] for e in player_effects]
        orders = [e["attributes"] for e in player_effects if e["type"] == "task_object"]
        assert len(orders) == len(pairs)
        for order, (raider, victim) in zip(orders, pairs, strict=True):
            [attacker] = attr_list(order, "selected_object_ids")
            target = attr_int(order, "location_object_reference")
            assert (units[attacker]["unit_const"], units[target]["unit_const"]) == (raider, victim)
            assert (units[attacker]["player_id"], units[target]["player_id"]) == (1, 8)
            sent.append(attacker)
            hunted.append(target)
        # The pad turns its raiders aggressive, then orders the attacks.
        freed = [
            e["attributes"]
            for e in raid["effects"]
            if e["type"] == "change_object_stance"
            and e["attributes"]["attack_stance"] == AGGRESSIVE
        ]
        assert sorted(i for f in freed for i in attr_list(f, "selected_object_ids")) == sorted(
            sent[-len(pairs) :]
        )
        assert kinds.index("change_object_stance") < kinds.index("task_object")
    # Every raid has fresh raiders and fresh prey.
    assert sorted(sent) == sorted(u["reference_id"] for u in attackers)
    assert sorted(hunted) == sorted(u["reference_id"] for u in prey)


def test_trade_income_raid_pairs_each_have_their_own_enclosure_or_pool(
    probe_suite: ProbeSuite,
) -> None:
    from ancienttdde.map.geometry import flood, footprint

    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-income")
    terrain = {(i % 64, i // 64): tile[0] for i, tile in enumerate(tiles(snapshot))}
    sizes = {857: 1, 84: 4, 45: 3}
    blocked = {
        cell
        for u in snapshot["units"]
        if u["unit_const"] in sizes
        for cell in footprint(u, sizes[u["unit_const"]])
    }
    for kind, wet in ((128, False), (17, True)):
        open_tiles = {cell for cell, t in terrain.items() if (t == 1) == wet} - blocked
        raiders = [
            (int(u["x"]), int(u["y"]))
            for u in snapshot["units"]
            if u["player_id"] == 1 and u["unit_const"] in (546, 1103)
        ]
        for prey in (
            u for u in snapshot["units"] if u["player_id"] == 8 and u["unit_const"] == kind
        ):
            region = flood({(int(prey["x"]), int(prey["y"]))}, open_tiles)
            assert len([r for r in raiders if r in region]) == 1
            # Walled off from the trade routes, too.
            assert not any(
                (int(u["x"]), int(u["y"])) in region
                for u in snapshot["units"]
                if u["player_id"] == 1 and u["unit_const"] in (128, 17)
            )


def test_trade_income_each_cog_starts_the_same_patrol_when_its_raid_fires(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-income")
    triggers = triggers_by_name(snapshot)
    units = {u["reference_id"]: u for u in snapshot["units"]}
    cogs = {u["reference_id"] for u in units_of(snapshot, 8, 17)}
    patrols = [
        (name, index, e["attributes"])
        for name, trigger in triggers.items()
        for index, e in enumerate(trigger["effects"])
        if e["type"] == "task_object" and e["attributes"]["source_player"] == 8
    ]
    assert sorted(name for name, _, _ in patrols) == [
        "income.raid.accurate",
        "income.raid.cog",
        "income.raid.small",
    ]
    patrolling: set[int] = set()
    positions: set[tuple[float, float, float, float]] = set()
    for name, index, patrol in patrols:
        assert patrol["action_type"] == 2
        [reference] = attr_list(patrol, "selected_object_ids")
        patrolling.add(reference)
        cog = units[reference]
        [attack] = [
            e["attributes"]
            for e in triggers[name]["effects"][index + 1 :]
            if e["type"] == "task_object"
            and e["attributes"]["source_player"] == 1
            and e["attributes"]["location_object_reference"] == reference
        ]
        [attacker] = attr_list(attack, "selected_object_ids")
        galley = units[attacker]
        destination = (attr_int(patrol, "location_x") + 0.5, attr_int(patrol, "location_y") + 0.5)
        assert math.dist(destination, (cog["x"], cog["y"])) >= 5
        positions.add(
            (
                cog["x"] - galley["x"],
                cog["y"] - galley["y"],
                destination[0] - galley["x"],
                destination[1] - galley["y"],
            )
        )
    assert patrolling == cogs
    assert len(positions) == 1


def test_trade_income_later_raids_shrink_p8s_traders_and_aim_only_raid_threes_galley(
    probe_suite: ProbeSuite,
) -> None:
    import re

    from ancienttdde.scenario.objects import TRADER_ATTRIBUTES, TRADER_SIZE, TRADER_UNITS

    directory, _ = probe_suite
    triggers = triggers_by_name(probe_snapshot(directory, "trade-income"))
    calls: dict[str, str] = {}
    for name in INCOME_RAIDS:
        effects = triggers[name]["effects"]
        scripts = [
            attr_text(e["attributes"], "message") for e in effects if e["type"] == "script_call"
        ]
        calls[name] = "".join(scripts)
        if scripts:
            kinds = [e["type"] for e in effects]
            assert kinds.index("script_call") < kinds.index("task_object")
    setting = re.compile(r"xsEffectAmount\(cSetAttribute, (\d+), (\d+), ([\d.]+), (\d)\);")
    # Raid 1 measures the stock baseline.
    assert not setting.search(calls["income.raid.cart"] + calls["income.raid.cog"])
    small = setting.findall(calls["income.raid.small"])
    assert sorted((int(u), int(a), int(p)) for u, a, _, p in small) == sorted(
        (unit, int(attribute), 8) for unit in TRADER_UNITS for attribute in TRADER_ATTRIBUTES
    )
    assert all(float(v) == pytest.approx(TRADER_SIZE) for _, _, v, _ in small)
    assert not setting.search(calls["income.raid.accurate"])
    accurate = triggers["income.raid.accurate"]["effects"]
    [order] = [
        e for e in accurate if e["type"] == "task_object" and e["attributes"]["source_player"] == 1
    ]
    [(name, change)] = [
        (name, e)
        for name in INCOME_RAIDS
        for e in triggers[name]["effects"]
        if e["type"] == "modify_object_attribute"
    ]
    assert name == "income.raid.accurate"
    assert accurate.index(change) < accurate.index(order)
    assert change["attributes"]["source_player"] == 1
    assert change["attributes"]["selected_object_ids"] == order["attributes"]["selected_object_ids"]
    assert change["attributes"]["object_attributes"] == 11  # Accuracy percent.
    assert change["attributes"]["operation"] == SET
    assert change["attributes"]["quantity"] == 100


@pytest.mark.parametrize(("raid", "prey_types"), [("small", (128, 17)), ("accurate", (17,))])
def test_trade_income_checks_live_small_targets_after_applying_attributes(
    probe_suite: ProbeSuite, raid: str, prey_types: tuple[int, ...]
) -> None:
    directory, _ = probe_suite
    triggers = triggers_by_name(probe_snapshot(directory, "trade-income"))
    effects = triggers[f"income.raid.{raid}"]["effects"]
    first_order = next(i for i, e in enumerate(effects) if e["type"] == "task_object")
    scripts = [
        attr_text(e["attributes"], "message")
        for e in effects[:first_order]
        if e["type"] == "script_call"
    ]
    if raid == "small":
        assert "xsEffectAmount(" in scripts[0]
    for prey in prey_types:
        [check] = [s for s in scripts if f"xsGetPlayerUnitIds(8, {prey}, -1)" in s]
        assert "xsGetUnitPosition(" in check
        assert "xsGetUnitAttribute(unit, cUnitSizeX)" in check
        assert "xsChatData(" in check


def test_tower_damage_lines_up_one_tower_of_each_kind_with_its_own_target_spot(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "tower-damage")
    triggers = triggers_by_name(snapshot)
    # The siege Keep stands far south. The measured towers share one row.
    towers = {
        u["unit_const"]: u
        for u in snapshot["units"]
        if u["player_id"] == 1 and u["unit_const"] in (79, 234, 235, 236, 684) and u["y"] < 20
    }
    assert set(towers) == {79, 234, 235, 236, 684}
    spots: dict[str, list[tuple[int, int]]] = {}
    for enemy in ("militia", "knight", "elephant"):
        trigger = triggers[f"damage.{enemy}"]
        created = [e["attributes"] for e in trigger["effects"] if e["type"] == "create_object"]
        assert len(created) == 5 and all(e["source_player"] == 8 for e in created)
        spots[enemy] = [(attr_int(e, "location_x"), attr_int(e, "location_y")) for e in created]
        assert any(c["type"] == "objects_in_area" for c in trigger["conditions"])
        [stance] = [
            e["attributes"] for e in trigger["effects"] if e["type"] == "change_object_stance"
        ]
        assert stance["attack_stance"] == 2 and stance["source_player"] == 8
    assert spots["militia"] == spots["knight"] == spots["elephant"]
    # Each spot lies within its own tower's range and beyond every other tower's.
    ranges = {79: 8, 234: 8, 235: 8, 236: 8, 684: 13}
    for spot in spots["militia"]:
        center = (spot[0] + 0.5, spot[1] + 0.5)
        near = [
            kind
            for kind, tower in towers.items()
            if math.dist(center, (tower["x"], tower["y"])) <= ranges[kind]
        ]
        assert len(near) == 1, spot


def test_tower_damage_enemies_take_the_scheduled_hit_points(probe_suite: ProbeSuite) -> None:
    from ancienttdde.game.config import load_balance

    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "tower-damage")
    init = triggers_by_name(snapshot)["probe.initialize"]
    balance = load_balance(ROOT / "content/balance/game.json")
    normal = balance.difficulty.index("normal")
    hit_points = {
        attr_int(e["attributes"], "object_list_unit_id"): attr_number(e["attributes"], "quantity")
        for e in init["effects"]
        if e["type"] == "modify_attribute"
        and e["attributes"]["source_player"] == 8
        and e["attributes"]["object_attributes"] == 0
    }
    waves: dict[str, int] = {}
    for index, wave in enumerate(balance.waves):
        waves.setdefault(wave.unit, index)
    assert hit_points == {
        74: balance.hit_points(waves["MILITIA"], normal),
        38: balance.hit_points(waves["KNIGHT"], normal),
        239: balance.hit_points(waves["WAR_ELEPHANT"], normal),
    }


def test_tower_damage_attack_pad_raises_the_four_towers_and_the_siege_pad_places_trebuchets(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "tower-damage")
    triggers = triggers_by_name(snapshot)
    attack = triggers["damage.attack"]
    raised = {
        attr_int(e["attributes"], "object_list_unit_id"): attr_int(
            e["attributes"], "armour_attack_quantity"
        )
        for e in attack["effects"]
        if e["type"] == "modify_attribute"
    }
    assert raised == {79: 100, 234: 100, 235: 100, 236: 100}
    siege = triggers["damage.siege"]
    trebuchets = [e["attributes"] for e in siege["effects"] if e["type"] == "create_object"]
    assert len(trebuchets) == 2 and all(e["object_list_unit_id"] == 42 for e in trebuchets)
    [keep] = [
        u
        for u in snapshot["units"]
        if u["player_id"] == 1 and u["unit_const"] == 235 and u["y"] > 40
    ]
    for trebuchet in trebuchets:
        distance = math.dist(
            (attr_int(trebuchet, "location_x") + 0.5, attr_int(trebuchet, "location_y") + 0.5),
            (keep["x"], keep["y"]),
        )
        assert 8 < distance <= 16
    stuck = [
        e["attributes"]
        for e in triggers["probe.initialize"]["effects"]
        if e["type"] == "modify_attribute"
        and e["attributes"]["source_player"] == 8
        and e["attributes"]["object_list_unit_id"] in (42, 331)
    ]
    assert all(e["object_attributes"] == 5 and attr_number(e, "quantity") == 0 for e in stuck)
    assert len(stuck) == 2


def test_the_damage_probe_uses_the_games_accursed_tower_pierce() -> None:
    from ancienttdde.game.config import load_balance
    from ancienttdde.probes.damage import ACCURSED_PIERCE

    assert ACCURSED_PIERCE == load_balance(ROOT / "content/balance/game.json").towers.special_pierce


# Each medium's endpoint building, its footprint, and the trader the probe places.
CROWDING_MEDIA = {"land": (84, 4, 128), "water": (45, 3, 17)}
CROWDING_STARTS = [f"crowding.{m}.{s}" for m in CROWDING_MEDIA for s in ("stock", "small")]


def crowding_rows(snapshot: ScenarioSnapshot, building: int) -> tuple[list[MapUnit], list[MapUnit]]:
    """One medium's north and south rows, west to east."""
    placed = [u for u in snapshot["units"] if u["unit_const"] == building]
    homes = sorted((u for u in placed if u["y"] < 32), key=lambda u: u["x"])
    partners = sorted((u for u in placed if u["y"] >= 32), key=lambda u: u["x"])
    return homes, partners


def crowding_partner(snapshot: ScenarioSnapshot, building: int) -> MapUnit:
    """The partner straight across from P1's home."""
    homes, partners = crowding_rows(snapshot, building)
    [home] = [u for u in homes if u["player_id"] == 1]
    [partner] = [u for u in partners if u["x"] == home["x"]]
    return partner


@pytest.mark.parametrize("medium", list(CROWDING_MEDIA))
def test_trade_neighbors_starts_three_crowds_on_touching_routes_in_one_trigger(
    probe_suite: ProbeSuite, medium: str
) -> None:
    directory, manifest = probe_suite
    assert any(probe["id"] == "trade-neighbors" for probe in manifest["probes"])
    snapshot = probe_snapshot(directory, "trade-neighbors")
    start = triggers_by_name(snapshot)["neighbors.start"]
    assert not start["looping"]
    [timer] = start["conditions"]
    assert timer["type"] == "timer" and timer["attributes"]["timer"] == 2

    orders = [e["attributes"] for e in start["effects"] if e["type"] == "task_object"]
    assert len(orders) == 6
    building, footprint, trader = CROWDING_MEDIA[medium]
    homes, partners = crowding_rows(snapshot, building)
    assert len(homes) == len(partners) == 7
    assert [p["x"] for p in partners] == [h["x"] for h in homes]
    assert all(b["x"] - a["x"] == footprint for a, b in zip(partners, partners[1:], strict=False))
    for player, index in ((2, 2), (1, 3), (3, 4)):
        [home] = units_of(snapshot, player, building)
        assert home == homes[index]
        target = partners[index]
        assert target["player_id"] != player
        traders = {u["reference_id"] for u in units_of(snapshot, player, trader)}
        assert len(traders) == 80
        [order] = [
            order
            for order in orders
            if order["source_player"] == player
            and order["location_object_reference"] == target["reference_id"]
        ]
        assert order["action_type"] == 0
        assert set(attr_list(order, "selected_object_ids")) == traders


def test_trade_neighbors_fits_and_allies_each_trading_player_before_departure(
    probe_suite: ProbeSuite,
) -> None:
    import re

    directory, manifest = probe_suite
    assert any(probe["id"] == "trade-neighbors" for probe in manifest["probes"])
    snapshot = probe_snapshot(directory, "trade-neighbors")
    triggers = triggers_by_name(snapshot)
    init = triggers["probe.initialize"]
    assert init["id"] < triggers["neighbors.start"]["id"]
    research = {
        (e["attributes"]["source_player"], e["attributes"]["technology"])
        for e in init["effects"]
        if e["type"] == "research_technology"
    }
    assert research == {(player, technology) for player in (1, 2, 3) for technology in (48, 101)}
    allies = {
        frozenset(
            (attr_int(e["attributes"], "source_player"), attr_int(e["attributes"], "target_player"))
        )
        for e in init["effects"]
        if e["type"] == "change_diplomacy"
        and e["attributes"]["diplomacy"] == 0
        and e["attributes"]["mutual_diplomacy"] == 1
    }
    assert {frozenset(pair) for pair in ((2, 4), (1, 5), (3, 6))} <= allies
    calls = "".join(
        attr_text(e["attributes"], "message") for e in init["effects"] if e["type"] == "script_call"
    )
    sizes = re.findall(r"xsEffectAmount\(cSetAttribute, (\d+), (\d+), 0\.01, (\d+)\)", calls)
    assert {(int(unit), int(attr), int(player)) for unit, attr, player in sizes} == {
        (unit, attr, player)
        for player in (1, 2, 3)
        for unit in (17, 128, 204)
        for attr in (3, 4, 200, 201)
    }


@pytest.mark.parametrize("medium", list(CROWDING_MEDIA))
def test_trade_crowding_rows_touch_with_p1_in_the_middle(
    probe_suite: ProbeSuite, medium: str
) -> None:
    building, size, _ = CROWDING_MEDIA[medium]
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-crowding")
    homes, partners = crowding_rows(snapshot, building)
    # One home per owner: P1's sits between passive neighbours, so its return trip is certain.
    assert [u["player_id"] for u in homes] == [8, 3, 4, 1, 5, 6, 7]
    assert [u["player_id"] for u in partners] == [2] * 7
    for row in (homes, partners):
        assert len({u["y"] for u in row}) == 1
        assert [b["x"] - a["x"] for a, b in zip(row, row[1:], strict=False)] == [size] * 6
    # Each partner faces a home across the strip. The map's edges close the rows' backs, so a
    # trader reaches only their inner faces, as in the game.
    assert [u["x"] for u in partners] == [u["x"] for u in homes]
    assert homes[0]["y"] - size / 2 == 0 and partners[0]["y"] + size / 2 == 64
    assert all(u.get("capture_flag") == 0 for u in partners)
    protected = {
        i
        for t in snapshot["triggers"]
        for e in t["effects"]
        if e["type"] == "disable_unit_attackable"
        for i in attr_list(e["attributes"], "selected_object_ids")
    }
    assert {u["reference_id"] for u in homes + partners} <= protected


def test_trade_crowding_start_pads_send_only_their_mediums_traders_to_p1s_partner(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-crowding")
    triggers = triggers_by_name(snapshot)
    placed: set[int] = set()
    for medium, (building, _, trader) in CROWDING_MEDIA.items():
        [home] = units_of(snapshot, 1, building)
        partner = crowding_partner(snapshot, building)
        traders = units_of(snapshot, 1, trader)
        # A crowd waits near its own home until a start pad sends it across.
        assert len(traders) == 80
        assert all(abs(u["y"] - home["y"]) < 10 for u in traders)
        crowd = {u["reference_id"] for u in traders}
        placed |= crowd
        for size in ("stock", "small"):
            name = f"crowding.{medium}.{size}"
            start = triggers[name]
            assert not start["looping"]
            assert [c["type"] for c in start["conditions"]] == ["objects_in_area"]
            [task] = [e["attributes"] for e in start["effects"] if e["type"] == "task_object"]
            assert task["source_player"] == 1 and task["action_type"] == 0
            assert set(attr_list(task, "selected_object_ids")) == crowd
            assert task["location_object_reference"] == partner["reference_id"]
            # Each run is a fresh start: the pad switches the other start pads off.
            stopped = {
                attr_int(e["attributes"], "trigger_id")
                for e in start["effects"]
                if e["type"] == "deactivate_trigger"
            }
            assert stopped == {triggers[other]["id"] for other in CROWDING_STARTS if other != name}
    # Nothing else orders the placed traders, so the other medium stays put.
    for name, trigger in triggers.items():
        if name not in CROWDING_STARTS:
            for e in trigger["effects"]:
                assert not set(attr_list(e["attributes"], "selected_object_ids")) & placed


def test_trade_crowding_start_pads_have_separate_entrances_from_the_kings(
    probe_suite: ProbeSuite,
) -> None:
    from ancienttdde.map.geometry import cells, flood, neighbors

    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-crowding")
    triggers = triggers_by_name(snapshot)
    pads: list[set[tuple[int, int]]] = []
    for name in CROWDING_STARTS:
        [gate] = triggers[name]["conditions"]
        area = gate["attributes"]
        pads.append(
            cells(
                (
                    attr_int(area, "area_x1"),
                    attr_int(area, "area_y1"),
                    attr_int(area, "area_x2"),
                    attr_int(area, "area_y2"),
                )
            )
        )
    [south_edge] = {max(y for _, y in pad) for pad in pads}
    walls = {(int(u["x"]), int(u["y"])) for u in units_of(snapshot, 0, 857)}
    land = {(i % 64, i // 64) for i, tile in enumerate(tiles(snapshot)) if tile[0] not in (1, 22)}
    kings = {(int(u["x"]), int(u["y"])) for u in units_of(snapshot, 1, KING)}
    approach = flood(kings, land - walls - set().union(*pads))
    for pad in pads:
        borders = {n for cell in pad for n in neighbors(cell) if n not in pad}
        assert {n for n in borders if n[1] <= south_edge} <= walls
        assert {n for n in borders if n[1] > south_edge} <= approach


def test_trade_crowding_small_pads_set_size_and_clearance_to_one_hundredth_before_trade(
    probe_suite: ProbeSuite,
) -> None:
    import re

    from ancienttdde.scenario.objects import TRADER_ATTRIBUTES, TRADER_UNITS

    directory, _ = probe_suite
    triggers = triggers_by_name(probe_snapshot(directory, "trade-crowding"))
    size = re.compile(r"xsEffectAmount\(cSetAttribute, (\d+), (\d+), ([\d.]+), 1\);")
    for medium in CROWDING_MEDIA:
        small = triggers[f"crowding.{medium}.small"]
        kinds = [e["type"] for e in small["effects"]]
        assert kinds.index("script_call") < kinds.index("task_object")
        [message] = [
            attr_text(e["attributes"], "message")
            for e in small["effects"]
            if e["type"] == "script_call"
        ]
        calls = size.findall(message)
        assert sorted((int(u), int(a)) for u, a, _ in calls) == sorted(
            (unit, int(attribute)) for unit in TRADER_UNITS for attribute in TRADER_ATTRIBUTES
        )
        assert all(float(value) == pytest.approx(0.01) for _, _, value in calls)
        stock = triggers[f"crowding.{medium}.stock"]
        assert not any(
            size.search(attr_text(e["attributes"], "message"))
            for e in stock["effects"]
            if e["type"] == "script_call"
        )


def test_trade_crowding_more_traders_pad_sends_each_batch_from_its_pocket(
    probe_suite: ProbeSuite,
) -> None:
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-crowding")
    triggers = triggers_by_name(snapshot)
    names = variable_names(snapshot)
    more = triggers["crowding.more"]
    assert more["looping"]
    payment = next(c["attributes"] for c in more["conditions"] if c["type"] == "objects_in_area")
    assert payment["quantity"] == 1 and payment["object_list"] == KING
    # It waits for a start pad and for the last batch to be sent.
    assert variable_conditions(more, names) == {
        ("crowding.medium", LARGER): 0,
        ("crowding.more.wait", EQUAL): 0,
    }
    assert any(
        "ancientCrowdingMore(" in attr_text(e["attributes"], "message")
        for e in more["effects"]
        if e["type"] == "script_call"
    )
    assert any(
        e["type"] == "remove_object" and e["attributes"]["object_list_unit_id"] == KING
        for e in more["effects"]
    )
    # The batch is sent a second or more after the script creates it, by its medium's trigger.
    clock = triggers["crowding.more.clock"]
    assert variable_conditions(clock, names) == {("crowding.more.wait", LARGER): 1}
    assert variable_effects(clock, names) == {("crowding.more.wait", SUBTRACT): 1}
    assert variable_effects(more, names)[("crowding.more.wait", SET)] > 2
    for code, (medium, (building, _, trader)) in enumerate(CROWDING_MEDIA.items(), 1):
        send = triggers[f"crowding.more.{medium}"]
        assert variable_conditions(send, names) == {
            ("crowding.medium", EQUAL): code,
            ("crowding.more.wait", EQUAL): 1,
        }
        assert variable_effects(send, names) == {("crowding.more.wait", SET): 0}
        [task] = [e["attributes"] for e in send["effects"] if e["type"] == "task_object"]
        assert task["object_list_unit_id"] == trader
        assert (
            task["location_object_reference"]
            == crowding_partner(snapshot, building)["reference_id"]
        )
        # The pocket beside the home row, away from the placed crowd.
        assert attr_int(task, "area_y2") < 10


def flood_diagonal(
    start: tuple[int, int], open_tiles: set[tuple[int, int]]
) -> set[tuple[int, int]]:
    """Every open tile reachable from start, stepping diagonally as well as straight."""
    seen = {start} & open_tiles
    pending = list(seen)
    while pending:
        x, y = pending.pop()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                cell = (x + dx, y + dy)
                if cell in open_tiles and cell not in seen:
                    seen.add(cell)
                    pending.append(cell)
    return seen


@pytest.mark.parametrize(("medium", "marker"), [("land", 24), ("water", 22)])
def test_trade_crowding_diagonal_stretches_close_their_strip_at_corners_only(
    probe_suite: ProbeSuite, medium: str, marker: int
) -> None:
    """A trader can reach the marked tile beyond its strip's diagonal stretch only by passing
    between two corners of it: the walls case orders one there."""
    from ancienttdde.map.geometry import flood, footprint

    building, size, _ = CROWDING_MEDIA[medium]
    directory, _ = probe_suite
    snapshot = probe_snapshot(directory, "trade-crowding")
    terrain = {(i % 64, i // 64): tile[0] for i, tile in enumerate(tiles(snapshot))}
    # Hay Stacks fill their tile. Markets and docks fill their footprints.
    sizes = {857: 1} | {b: s for b, s, _ in CROWDING_MEDIA.values()}
    blocked = {
        cell
        for u in snapshot["units"]
        if u["unit_const"] in sizes
        for cell in footprint(u, sizes[u["unit_const"]])
    }
    water = {1, 22, 23}
    passable = {
        cell
        for cell, kind in terrain.items()
        if (kind in water) == (medium == "water") and cell not in blocked
    }
    [target] = [cell for cell, kind in terrain.items() if kind == marker]
    homes, _ = crowding_rows(snapshot, building)
    [home] = [u for u in homes if u["player_id"] == 1]
    face = (int(home["x"]), int(home["y"] + size / 2))
    assert face in passable
    assert target not in flood({face}, passable)
    assert target in flood_diagonal(face, passable)
