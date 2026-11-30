"""Stock identities the game and the probes share, against the original's own data."""

from dataclasses import dataclass
from pathlib import Path

import pytest
from conftest import ROOT

from ancienttdde.common.data import object_value, read_object, rows


@dataclass(frozen=True)
class TraderDimensions:
    size: tuple[float, float]
    clearance: tuple[float, float]


def read_axes(value: object, label: str) -> tuple[float, float]:
    axes = object_value(value, label)
    x, y = axes.get("x"), axes.get("y")
    if (type(x) is not int and type(x) is not float) or (
        type(y) is not int and type(y) is not float
    ):
        raise ValueError(f"{label} must have numeric x and y dimensions")
    return float(x), float(y)


def read_trader_dimensions(path: Path, traders: tuple[int, ...]) -> dict[int, TraderDimensions]:
    units = rows(read_object(path).get("Units"), f"{path.name} Units")
    dimensions: dict[int, TraderDimensions] = {}
    for trader in traders:
        unit = units[trader]
        label = f"{path.name} unit {trader}"
        dimensions[trader] = TraderDimensions(
            size=read_axes(unit.get("Size"), f"{label} Size"),
            clearance=read_axes(unit.get("ClearanceSize"), f"{label} ClearanceSize"),
        )
    return dimensions


def test_traders_are_the_carts_and_the_cog_sized_by_their_size_and_clearance() -> None:
    from ancienttdde.scenario.objects import TRADER_ATTRIBUTES, TRADER_UNITS

    # Empty and loaded trade carts, and the trade cog.
    assert TRADER_UNITS == (128, 204, 17)
    # Unit size X and Y, then clearance size X and Y.
    assert TRADER_ATTRIBUTES == (3, 4, 200, 201)


def test_original_dat_gives_traders_the_same_size_and_clearance_in_every_civilization() -> None:
    from ancienttdde.scenario.objects import TRADER_UNITS

    if not (ROOT / "legacy/reference/dat-verified/manifest.json").is_file():
        pytest.skip("Ignored original package and verified DAT export are required")
    civilizations = sorted((ROOT / "legacy/reference/dat-verified/civilizations").glob("*.json"))
    assert len(civilizations) == 40
    expected = pytest.approx((0.05, 0.05))
    for path in civilizations:
        for trader, dimensions in read_trader_dimensions(path, TRADER_UNITS).items():
            assert dimensions.size == expected, (path.name, trader, "Size")
            assert dimensions.clearance == expected, (path.name, trader, "ClearanceSize")
