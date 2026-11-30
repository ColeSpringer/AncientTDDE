"""Exercise serialized crowding reports with live trader positions and attributes."""

import re
import subprocess

import pytest
from conftest import ProbeSuite, attr_text, compile_harness, probe_snapshot, triggers_by_name


@pytest.fixture(scope="module")
def crowding_reports(
    tmp_path_factory: pytest.TempPathFactory, probe_suite: ProbeSuite
) -> list[str]:
    suite, _ = probe_suite
    crowding = triggers_by_name(probe_snapshot(suite, "trade-crowding"))["XS SCRIPT"]
    script = "\n".join(attr_text(e["attributes"], "message") for e in crowding["effects"])
    script = re.sub(
        r"for \((\w+) = ([^;]+); ([<]=?) (.+)\) \{",
        r"for (int \1 = \2; \1 \3 \4; ++\1) {",
        script,
    )
    script = re.sub(
        r"rule ancientCrowdingWatch\s+active\s+minInterval 1", "void ancientCrowdingWatch()", script
    )
    executable = compile_harness(
        tmp_path_factory.mktemp("crowding-xs"),
        "crowding_xs_harness.cpp",
        {"// EMBEDDED_XS": script},
    )
    result = subprocess.run(
        [str(executable)], capture_output=True, text=True, check=True, timeout=5
    )
    return [
        line for line in result.stdout.splitlines() if line.startswith("Crowding land small at ")
    ]


def test_crowding_reports_ranges_for_both_size_and_clearance_axes(
    crowding_reports: list[str],
) -> None:
    assert crowding_reports
    assert all(
        "Size X 0.01, Y 0.01-0.25. Clearance X 0.30, Y 0.01-0.50." in line
        for line in crowding_reports
    )


def test_crowding_reports_resolved_and_ongoing_stalls_by_interval(
    crowding_reports: list[str],
) -> None:
    assert len(crowding_reports) == 3
    for line, count in zip(crowding_reports, (2, 1, 0), strict=True):
        assert f", {count} stalls of 20 s or more" in line
