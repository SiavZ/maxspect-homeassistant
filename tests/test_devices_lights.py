"""Schedule points of the lights."""

from datetime import time

import pytest

from homeassistant.exceptions import ServiceValidationError

from custom_components.maxspect.devices.lights import level_at, parse_points, show_points


def test_parse_sorts_and_shows_the_same_form() -> None:
    points = parse_points(
        [{"time": time(20, 30), "level": 40}, {"time": "08:05", "values": [1, 100]}], 2
    )
    assert points == [(485, [1, 100]), (1230, [40, 40])]
    assert show_points(points) == [
        {"time": "08:05", "values": [1, 100]}, {"time": "20:30", "values": [40, 40]},
    ]
    assert parse_points(show_points(points), 2) == points


@pytest.mark.parametrize(
    "raw",
    [
        [],
        [{"time": f"{hour:02d}:00", "level": 1} for hour in range(13)],
        [{"time": "08:00", "level": 1}, {"time": "08:00", "level": 2}],
        [{"time": "24:00", "level": 1}],
        [{"time": "noon", "level": 1}],
        [{"level": 1}],
        [{"time": "08:00"}],
        [{"time": "08:00", "level": 101}],
        [{"time": "08:00", "values": [-1, 0]}],
        [{"time": "08:00", "values": [1]}],
        [{"time": "08:00", "values": [1, 2, 3]}],
        [{"time": "08:00", "values": [1, 2], "level": 1}],
    ],
)
def test_parse_refuses(raw) -> None:
    with pytest.raises(ServiceValidationError):
        parse_points(raw, 2)


def test_level_at() -> None:
    points = [(480, [0, 100]), (600, [100, 0]), (1320, [0, 0])]
    assert level_at(points, 480) == [0, 100]
    assert level_at(points, 481) == [0, 99]
    assert level_at(points, 540) == [50, 50]
    assert level_at(points, 1320) == [0, 0]
    # 22:00 to 08:00 is 600 minutes; midnight is 120 minutes in.
    assert level_at(points, 0) == [0, 20]
    assert level_at([(480, [30])], 100) == [30]
    assert level_at([(480, [30])], 480) == [30]
    assert level_at([], 0) is None
