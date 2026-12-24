"""Edge cases: flow errors, logbook wording, diagnostics masking and DND failures."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from aionecpbx import AmiAuthError
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import Event, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import async_update_entity
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nec_pbx.const import (
    CONF_AMI_HOST,
    CONF_AMI_PORT,
    CONF_AMI_SECRET,
    CONF_AMI_USER,
    CONF_EXTENSIONS,
    CONF_PHONEBOOK,
    DOMAIN,
    EVENT_CALL,
)
from custom_components.nec_pbx.diagnostics import _scrub
from custom_components.nec_pbx.logbook import async_describe_events, describe_call

from .test_ami import _setup as _setup_ami, ami  # noqa: F401
from .test_init import FakePbx, _setup as _setup_smdr, _wait, pbx  # noqa: F401

PROBE = "custom_components.nec_pbx.config_flow.async_probe"
LOGIN = "custom_components.nec_pbx.config_flow.async_test_login"
SETUP = "custom_components.nec_pbx.async_setup_entry"


async def test_reconfigure_cannot_connect(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: "192.168.1.10", CONF_PORT: 4001},
        unique_id="192.168.1.10:4001",
    )
    entry.add_to_hass(hass)
    with patch(SETUP, AsyncMock(return_value=True)):
        result = await entry.start_reconfigure_flow(hass)
        with patch(PROBE, AsyncMock(side_effect=OSError)):
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_HOST: "192.0.2.11", CONF_PORT: 4001}
            )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data[CONF_HOST] == "192.168.1.10"


@pytest.mark.parametrize(
    ("side_effect", "errors"),
    [
        (AmiAuthError("nope"), {CONF_AMI_USER: "ami_auth"}),
        (OSError("down"), {CONF_AMI_HOST: "ami_cannot_connect"}),
        (None, None),
    ],
)
async def test_options_check_freepbx_login(
    hass: HomeAssistant, side_effect: Exception | None, errors: dict[str, str] | None
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "192.168.1.10", CONF_PORT: 4001})
    entry.add_to_hass(hass)
    login = AsyncMock(side_effect=side_effect)
    with patch(SETUP, AsyncMock(return_value=True)), patch(LOGIN, login):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_EXTENSIONS: "",
                CONF_PHONEBOOK: "",
                CONF_AMI_HOST: " 192.0.2.20 ",
                CONF_AMI_PORT: 5038,
                CONF_AMI_USER: "homeassistant",
                CONF_AMI_SECRET: "s3cret",
            },
        )
    login.assert_awaited_once_with("192.0.2.20", 5038, "homeassistant", "s3cret", ssl=None)
    if errors is None:
        assert result["type"] is FlowResultType.CREATE_ENTRY
    else:
        assert result["errors"] == errors


async def test_options_never_send_the_secret_and_keep_it_when_blank(hass: HomeAssistant) -> None:
    saved = {
        CONF_AMI_HOST: "192.0.2.20",
        CONF_AMI_PORT: 5038,
        CONF_AMI_USER: "homeassistant",
        CONF_AMI_SECRET: "s3cret",
    }
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_HOST: "192.168.1.10", CONF_PORT: 4001}, options=saved
    )
    entry.add_to_hass(hass)
    login = AsyncMock()
    with patch(SETUP, AsyncMock(return_value=True)), patch(LOGIN, login):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        for key in result["data_schema"].schema:
            if key == CONF_AMI_SECRET:
                assert not (key.description or {}).get("suggested_value")
        # Unchanged FreePBX settings: the running entry is logged in, no test login.
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {CONF_EXTENSIONS: "", CONF_PHONEBOOK: "", **saved, CONF_AMI_SECRET: ""},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        login.assert_not_awaited()
        assert entry.options[CONF_AMI_SECRET] == "s3cret"
        # A new user is tested with the saved secret.
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {**saved, CONF_AMI_USER: "ha2", CONF_AMI_SECRET: ""}
        )
    login.assert_awaited_once_with("192.0.2.20", 5038, "ha2", "s3cret", ssl=None)
    assert entry.options[CONF_AMI_SECRET] == "s3cret"


async def test_saving_a_caller_does_not_reload(hass: HomeAssistant, pbx: FakePbx) -> None:  # noqa: F811
    entry = await _setup_smdr(hass, pbx)
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
        await hass.services.async_call(
            DOMAIN, "save_caller", {"name": "Plumber", "number": "0491570123"}, blocking=True
        )
        await hass.async_block_till_done()
        reload.assert_not_awaited()
        assert entry.options[CONF_PHONEBOOK].endswith("0491570123: Plumber")
        assert entry.runtime_data.phonebook["0491570123"] == "Plumber"
        # A phonebook edit in the options is applied in place too.
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_PHONEBOOK: "0491570199: Jordan"}
        )
        await hass.async_block_till_done()
        reload.assert_not_awaited()
        assert entry.runtime_data.phonebook == {"0491570199": "Jordan"}
        # Anything else still reloads, so new extensions get their devices.
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_EXTENSIONS: "103: Alex"}
        )
        await hass.async_block_till_done()
        reload.assert_awaited_once_with(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_ringing_caller_is_not_recorded() -> None:
    from custom_components.nec_pbx.binary_sensor import NecPbxRinging

    assert {"number", "caller_name"} <= NecPbxRinging._unrecorded_attributes


def test_callers_are_not_recorded() -> None:
    """Numbers and names stay out of the recorder, as on the Ringing sensor."""
    from custom_components.nec_pbx.event import NecPbxCallEvent, NecPbxLiveCallEvent
    from custom_components.nec_pbx.sensor import (
        CurrentCallerSensor,
        LastCallSensor,
        LineLastCallSensor,
        StationLastCallSensor,
    )

    for cls in (LastCallSensor, StationLastCallSensor, LineLastCallSensor):
        assert {"number", "caller_name"} <= cls._unrecorded_attributes, cls
    for cls in (NecPbxCallEvent, NecPbxLiveCallEvent):
        assert {"number", "caller_name"} <= cls._unrecorded_attributes, cls
    assert "number" in CurrentCallerSensor._unrecorded_attributes


def test_mask_keeps_short_numbers_and_none() -> None:
    from aionecpbx.smdr import redact_line

    assert redact_line(None) is None
    assert redact_line("ext 103") == "*** 103"
    assert redact_line("0491570156") == "0491xxxxxx"
    assert (
        redact_line("IC 0001  10:00  001   00:01:00  103") == "IC 0001  10:00  001   00:01:00  103"
    )


def test_errors_lose_their_addresses() -> None:
    assert _scrub(None) is None
    assert (
        _scrub("connect: [Errno 61] Connect call failed ('192.0.2.10', 4001)")
        == "connect: [Errno 61] Connect call failed **REDACTED**"
    )
    assert _scrub("Cannot connect to host pbx.example.com:8099 ssl:default") == (
        "Cannot connect to **REDACTED** ssl:default"
    )
    assert _scrub("GET http://192.0.2.20:8099/api/status failed") == "GET **REDACTED** failed"
    assert _scrub("login: Authentication failed") == "login: Authentication failed"


@pytest.mark.parametrize(
    ("data", "text"),
    [
        (
            {"missed": False, "direction": "parked", "number": "0491570156", "station": "103"},
            "call with 0491570156 on 103",
        ),
        ({"missed": False}, "call"),
        ({"missed": False, "direction": "incoming"}, "call"),
    ],
)
def test_logbook_other_directions(data: dict, text: str) -> None:
    assert describe_call(data) == text


async def test_logbook_names_the_phone_system(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Home phones", data={})
    entry.add_to_hass(hass)
    described: dict[str, object] = {}

    def _register(domain: str, event_type: str, describe) -> None:
        assert domain == DOMAIN
        described[event_type] = describe

    async_describe_events(hass, _register)
    assert set(described) == {
        EVENT_CALL,
        "nec_pbx_missed_call",
        "nec_pbx_ringing",
        "nec_pbx_live_call",
    }
    live = described["nec_pbx_live_call"](
        Event(
            "nec_pbx_live_call",
            {
                "entry_id": entry.entry_id,
                "change": "answered",
                "number": "0491570156",
                "caller_name": "Alex",
                "station_name": "Family",
            },
        )
    )
    assert live == {
        "name": "Home phones",
        "message": "call from Alex (0491570156) to Family, answered",
    }
    assert described["nec_pbx_ringing"](Event("nec_pbx_ringing", {}))["message"] == "call, ringing"
    describe = described[EVENT_CALL]
    known = describe(Event(EVENT_CALL, {"entry_id": entry.entry_id, "missed": True}))
    assert known["name"] == "Home phones"
    assert known["message"] == "missed call"
    unknown = describe(Event(EVENT_CALL, {"missed": True}))
    assert unknown["name"] == "Phone system"


async def test_do_not_disturb_failures(hass: HomeAssistant, ami) -> None:  # noqa: F811
    smdr, fake = ami
    entry = await _setup_ami(hass, smdr, fake)
    async with asyncio.timeout(3):
        await fake.logged_in.wait()
    switch = "switch.nec_line_2_do_not_disturb"
    await _wait(hass, lambda: hass.states.get(switch).state != "unavailable")
    client = entry.runtime_data.ami

    with (
        patch.object(client, "set_dnd", AsyncMock(side_effect=TimeoutError("slow"))),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    before = hass.states.get(switch).state

    # A failed check keeps the last known state rather than going unknown.
    with patch.object(client, "get_dnd", AsyncMock(side_effect=ConnectionError)):
        await async_update_entity(hass, switch)
    assert hass.states.get(switch).state == before

    # While FreePBX is unreachable the switch is unavailable and skips its check.
    get_dnd = AsyncMock()
    with (
        patch.object(client, "connected", False),
        patch.object(client, "get_dnd", get_dnd),
    ):
        await async_update_entity(hass, switch)
    get_dnd.assert_not_awaited()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_save_caller_needs_an_entry_with_two_phone_systems(
    hass: HomeAssistant,
    pbx: FakePbx,  # noqa: F811
) -> None:
    from homeassistant.exceptions import ServiceValidationError

    entry = await _setup_smdr(hass, pbx)
    other = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "127.0.0.1", CONF_PORT: 1})
    other.add_to_hass(hass)
    with patch("custom_components.nec_pbx.SmdrClient.start"):
        assert await hass.config_entries.async_setup(other.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, "save_caller", {"name": "Plumber", "number": "0400000000"}, blocking=True
        )
    assert err.value.translation_key == "config_entry_required"
    await hass.services.async_call(
        DOMAIN,
        "save_caller",
        {"name": "Plumber", "number": "0400000000", "config_entry_id": entry.entry_id},
        blocking=True,
    )
    assert "0400000000: Plumber" in entry.options[CONF_PHONEBOOK]
    for e in (entry, other):
        assert await hass.config_entries.async_unload(e.entry_id)


async def test_save_caller_refuses_what_it_cannot_save(hass: HomeAssistant, pbx: FakePbx) -> None:  # noqa: F811
    from homeassistant.exceptions import ServiceValidationError

    entry = await _setup_smdr(hass, pbx)

    async def _save(data: dict) -> None:
        await hass.services.async_call(
            DOMAIN, "save_caller", data, blocking=True, return_response=True
        )

    with pytest.raises(ServiceValidationError) as err:
        await _save({"name": "Plumber"})
    assert err.value.translation_key == "no_caller_yet"
    with pytest.raises(ServiceValidationError) as err:
        await _save({"name": "Plumber", "number": "0491570XXX"})
    assert err.value.translation_key == "number_hidden"
    with pytest.raises(ServiceValidationError) as err:
        await _save({"name": "Plumber", "number": "0491570123", "config_entry_id": "nope"})
    assert err.value.translation_key == "not_set_up"

    # Without a to-do list the number goes into the typed phonebook.
    await _save({"name": " Plumber ", "number": "0491 570 123"})
    await hass.async_block_till_done()
    assert "0491570123: Plumber" in entry.options[CONF_PHONEBOOK]
    for e in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(e.entry_id)


async def test_saving_a_known_number_replaces_its_name(hass: HomeAssistant, pbx: FakePbx) -> None:  # noqa: F811
    entry = await _setup_smdr(hass, pbx)
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.options, CONF_PHONEBOOK: "+61 400 000 000: Sam\n0491570199: Jordan"},
    )
    await hass.async_block_till_done()
    for name in ("Plumber", "Alex"):
        await hass.services.async_call(
            DOMAIN, "save_caller", {"name": name, "number": "0400 000 000"}, blocking=True
        )
        await hass.async_block_till_done()
        assert entry.runtime_data.phonebook == {"0491570199": "Jordan", "0400000000": name}
    assert entry.options[CONF_PHONEBOOK] == "0491570199: Jordan\n0400000000: Alex"
    # The options still accept the phonebook.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], dict(entry.options)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
