"""Import the new platforms against the Home Assistant stubs."""

from __future__ import annotations


async def test_new_modules_import() -> None:
    from pentair_cloud import light, sensor

    assert callable(light.async_setup_entry)
    assert callable(sensor.async_setup_entry)


async def test_platforms_include_light() -> None:
    from pentair_cloud import PLATFORMS

    assert "light" in PLATFORMS


async def test_intellivibe_current_draw_is_diagnostic() -> None:
    from pentair_cloud import sensor

    current, temperature = sensor._intellivibe_sensors()
    assert current.translation_key == "current_draw"
    assert current.entity_category == "diagnostic"
    assert temperature.translation_key == "controller_temperature"
    assert getattr(temperature, "entity_category", None) is None


async def test_intellivibe_location_is_redacted() -> None:
    from pentair_cloud.const import TO_REDACT

    assert {"rsv11", "rsv12"} <= TO_REDACT
