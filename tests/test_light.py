"""IntelliVibe light turn_on tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from pentair_cloud.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_EFFECT,
    ATTR_RGB_COLOR,
    ColorMode,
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
async def test_turn_on_writes_zone_fields(
    kwargs: dict[str, Any], expected: dict[str, str] | None
) -> None:
    light, coordinator = _light()

    await light.async_turn_on(**kwargs)

    assert len(coordinator.writes) == 1
    fields = coordinator.writes[0]
    assert fields["l1d8"] == "1"
    if expected is not None:
        assert fields == expected


async def test_turn_on_rgb_uses_app_hex_and_clears_show() -> None:
    light, coordinator = _light(zone=2)

    await light.async_turn_on(**{ATTR_RGB_COLOR: (255, 0, 0)})

    fields = coordinator.writes[0]
    assert fields["l2d2"].startswith("#ff0000")
    assert fields["l2d3"] == ""


@pytest.mark.parametrize("rgb", [(255, 0), "red", 5])
async def test_turn_on_bad_rgb_raises_home_assistant_error(rgb: Any) -> None:
    light, coordinator = _light()

    with pytest.raises(HomeAssistantError):
        await light.async_turn_on(**{ATTR_RGB_COLOR: rgb})

    assert coordinator.writes == []


async def test_turn_off_writes_zone_state() -> None:
    light, coordinator = _light(zone=3)

    await light.async_turn_off()

    assert coordinator.writes == [{"l3d8": "0"}]


async def test_color_mode_is_unknown_without_a_color_or_kelvin() -> None:
    """On with a blank color, e.g. after clearing a show, reports unknown."""
    light, coordinator = _light()
    coordinator.get_device_data = lambda: {
        "fields": {"l1d8": "1", "l1d2": "", "l1d3": "", "l1d4": "100"}
    }
    assert light.color_mode == ColorMode.UNKNOWN
    assert light.rgb_color is None

    coordinator.get_device_data = lambda: {
        "fields": {"l1d8": "1", "l1d2": "#0428ff00", "l1d3": "", "l1d4": "100"}
    }
    assert light.color_mode == ColorMode.RGB
    assert light.rgb_color == (4, 40, 255)

    coordinator.get_device_data = lambda: {
        "fields": {"l1d8": "1", "l1d2": "K4000", "l1d3": "", "l1d4": "100"}
    }
    assert light.color_mode == ColorMode.COLOR_TEMP
    assert light.color_temp_kelvin == 4000
