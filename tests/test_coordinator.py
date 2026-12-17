"""Device coordinator write tests. No device ids, accounts, or coordinates."""

from __future__ import annotations

import asyncio
from typing import Any

from botocore.exceptions import ClientError
from pentair_cloud import coordinator as coordinator_module
from pentair_cloud.coordinator import (
    WRITE_HOLD,
    WRITE_REFRESH_DELAY,
    PentairDeviceDataUpdateCoordinator,
)
from pypentair import PentairApiException, PentairAuthenticationError
import pytest
import requests

from homeassistant.exceptions import HomeAssistantError


class _Hass:
    async def async_add_executor_job(self, target: Any, *args: Any) -> Any:
        return target(*args)


class _Api:
    """Records update_device calls, optionally raising an error."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.error: Exception | None = None

    def update_device(self, device_id: str, fields: dict[str, str]) -> Any:
        self.calls.append((device_id, fields))
        if self.error is not None:
            raise self.error
        return {"data": {"code": "set_device_success"}}


class _ConfigEntry:
    def __init__(self) -> None:
        self.reauth_started = 0

    def async_start_reauth(self, hass: Any) -> None:
        self.reauth_started += 1


def _coordinator(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[PentairDeviceDataUpdateCoordinator, list[Any], list[str]]:
    scheduled: list[Any] = []
    calls: list[str] = []

    def call_later(hass: Any, delay: float, action: Any) -> Any:
        entry = {"delay": delay, "action": action, "cancelled": False}
        scheduled.append(entry)

        def cancel() -> None:
            entry["cancelled"] = True

        return cancel

    monkeypatch.setattr(coordinator_module, "async_call_later", call_later)

    coordinator = PentairDeviceDataUpdateCoordinator.__new__(
        PentairDeviceDataUpdateCoordinator
    )
    coordinator.hass = _Hass()
    coordinator.api = _Api()
    coordinator.config_entry = _ConfigEntry()
    coordinator.device_id = "example"
    coordinator._unsub_write_refresh = None
    coordinator._held_fields = {}
    coordinator.data = {"data": {"fields": {"l1d8": {"value": "0"}}}}

    def set_updated_data(data: dict[str, Any]) -> None:
        coordinator.data = data
        calls.append("set")

    async def request_refresh() -> None:
        calls.append("refresh")

    coordinator.async_set_updated_data = set_updated_data
    coordinator.async_request_refresh = request_refresh
    return coordinator, scheduled, calls


def test_write_keeps_local_value_and_delays_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, scheduled, calls = _coordinator(monkeypatch)

    asyncio.run(coordinator.async_set_fields({"l1d8": "1"}))

    assert coordinator.api.calls == [("example", {"l1d8": "1"})]
    assert coordinator.data["data"]["fields"]["l1d8"]["value"] == "1"
    assert calls == ["set"]
    assert [entry["delay"] for entry in scheduled] == [WRITE_REFRESH_DELAY]

    asyncio.run(scheduled[0]["action"](None))

    assert calls == ["set", "refresh"]
    assert coordinator._unsub_write_refresh is None


def test_new_write_replaces_pending_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    coordinator, scheduled, _calls = _coordinator(monkeypatch)

    asyncio.run(coordinator.async_set_fields({"l1d8": "1"}))
    asyncio.run(coordinator.async_set_fields({"l1d8": "0"}))

    assert [entry["cancelled"] for entry in scheduled] == [True, False]
    assert coordinator.data["data"]["fields"]["l1d8"]["value"] == "0"


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


def _polled(value: str) -> dict[str, Any]:
    return {"data": {"fields": {"l1d3": {"value": value}, "l1d8": {"value": "1"}}}}


def _held_value(device: dict[str, Any]) -> str:
    return device["data"]["fields"]["l1d3"]["value"]


def test_stale_poll_keeps_written_value_until_hold_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, _scheduled, _calls = _coordinator(monkeypatch)
    clock = _Clock()
    monkeypatch.setattr(coordinator_module, "time", clock)

    asyncio.run(coordinator.async_set_fields({"l1d3": "3"}))

    clock.now += WRITE_HOLD - 1
    device = coordinator._apply_held_fields(_polled("4"))
    assert _held_value(device) == "3"
    assert device["data"]["fields"]["l1d8"]["value"] == "1"

    clock.now += 1
    assert _held_value(coordinator._apply_held_fields(_polled("4"))) == "4"
    assert coordinator._held_fields == {}


def test_confirmed_poll_ends_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    coordinator, _scheduled, _calls = _coordinator(monkeypatch)
    monkeypatch.setattr(coordinator_module, "time", _Clock())

    asyncio.run(coordinator.async_set_fields({"l1d3": "3"}))

    assert _held_value(coordinator._apply_held_fields(_polled("3"))) == "3"
    assert coordinator._held_fields == {}
    assert _held_value(coordinator._apply_held_fields(_polled("5"))) == "5"


def test_reserved_fields_are_rejected_before_writing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, scheduled, calls = _coordinator(monkeypatch)

    with pytest.raises(ValueError, match="Refusing to write"):
        asyncio.run(coordinator.async_set_fields({"rsv3": "1"}))

    assert coordinator.api.calls == []
    assert calls == []
    assert scheduled == []


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "nope"}}, "InitiateAuth")


@pytest.mark.parametrize(
    "error",
    [
        PentairAuthenticationError("rejected"),
        _client_error("NotAuthorizedException"),
    ],
)
def test_rejected_credentials_start_reauth(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    coordinator, scheduled, calls = _coordinator(monkeypatch)
    coordinator.api.error = error

    with pytest.raises(HomeAssistantError):
        asyncio.run(coordinator.async_set_fields({"l1d8": "1"}))

    assert coordinator.config_entry.reauth_started == 1
    assert coordinator.data["data"]["fields"]["l1d8"]["value"] == "0"
    assert coordinator._held_fields == {}
    assert calls == []
    assert scheduled == []


@pytest.mark.parametrize(
    "error",
    [
        PentairApiException("Unexpected response: not JSON"),
        requests.HTTPError("500 Server Error"),
        requests.Timeout("timed out"),
    ],
)
def test_unconfirmed_write_keeps_old_value_and_refreshes(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """The request may have been applied, so the device is read back."""
    coordinator, scheduled, calls = _coordinator(monkeypatch)
    coordinator.api.error = error

    with pytest.raises(HomeAssistantError):
        asyncio.run(coordinator.async_set_fields({"l1d8": "1"}))

    assert coordinator.config_entry.reauth_started == 0
    assert coordinator.data["data"]["fields"]["l1d8"]["value"] == "0"
    assert coordinator._held_fields == {}
    assert calls == []
    assert [entry["delay"] for entry in scheduled] == [WRITE_REFRESH_DELAY]


def test_temporary_cognito_error_is_not_reauth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, scheduled, calls = _coordinator(monkeypatch)
    coordinator.api.error = _client_error("TooManyRequestsException")

    with pytest.raises(HomeAssistantError):
        asyncio.run(coordinator.async_set_fields({"l1d8": "1"}))

    assert coordinator.config_entry.reauth_started == 0
    assert coordinator.data["data"]["fields"]["l1d8"]["value"] == "0"
    assert calls == []
    assert scheduled == []
