"""IntelliVibe light turn_on tests."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from pentair_cloud.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    PentairIntelliVibeLight,
)
import pytest

from homeassistant.exceptions import HomeAssistantError


class _Coordinator:
    def __init__(self) -> None:
        self.writes: list[dict[str, str]] = []

    async def async_set_fields(self, fields: dict[str, str]) -> None:
        self.writes.append(fields)


def _light(zone: int = 1) -> tuple[PentairIntelliVibeLight, _Coordinator]:
    coordinator = _Coordinator()
    light = PentairIntelliVibeLight.__new__(PentairIntelliVibeLight)
    light.coordinator = coordinator  # type: ignore[assignment]
    light.entity_description = SimpleNamespace(key=f"zone_{zone}", zone=zone)
    return light, coordinator


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, {"l1d8": "1"}),
        ({ATTR_BRIGHTNESS: 128}, None),
        ({ATTR_RGB_COLOR: (255, 0, 0)}, None),
        ({ATTR_COLOR_TEMP_KELVIN: 4000}, {"l1d8": "1", "l1d2": "K4000", "l1d3": ""}),
        ({ATTR_EFFECT: "Romance"}, {"l1d8": "1", "l1d2": "", "l1d3": "3"}),
        ({ATTR_EFFECT: "off"}, {"l1d8": "1", "l1d3": ""}),
    ],
)
def test_turn_on_writes_zone_fields(
    kwargs: dict[str, Any], expected: dict[str, str] | None
) -> None:
    light, coordinator = _light()

    asyncio.run(light.async_turn_on(**kwargs))

    assert len(coordinator.writes) == 1
    fields = coordinator.writes[0]
    assert fields["l1d8"] == "1"
    if expected is not None:
        assert fields == expected


def test_turn_on_rgb_uses_app_hex_and_clears_show() -> None:
    light, coordinator = _light(zone=2)

    asyncio.run(light.async_turn_on(**{ATTR_RGB_COLOR: (255, 0, 0)}))

    fields = coordinator.writes[0]
    assert fields["l2d2"].startswith("#ff0000")
    assert fields["l2d3"] == ""


@pytest.mark.parametrize("rgb", [(255, 0), "red", 5])
def test_turn_on_bad_rgb_raises_home_assistant_error(rgb: Any) -> None:
    light, coordinator = _light()

    with pytest.raises(HomeAssistantError):
        asyncio.run(light.async_turn_on(**{ATTR_RGB_COLOR: rgb}))

    assert coordinator.writes == []


def test_turn_off_writes_zone_state() -> None:
    light, coordinator = _light(zone=3)

    asyncio.run(light.async_turn_off())

    assert coordinator.writes == [{"l3d8": "0"}]
