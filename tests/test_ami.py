"""Live calls from FreePBX over the Asterisk manager interface (a fake AMI server)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import contextlib
import importlib.util

from aionecpbx import parse_message
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.nec_pbx.const import (
    CONF_AMI_HOST,
    CONF_AMI_PORT,
    CONF_AMI_SECRET,
    CONF_AMI_USER,
    CONF_DND_EXTENSIONS,
    CONF_EXTENSIONS,
    CONF_PHONEBOOK,
    DOMAIN,
    EVENT_RINGING,
)

from .test_init import FakePbx, _wait


class FakeAmi:
    """Enough of Asterisk's manager to log in, send call events and keep DND."""

    def __init__(self, secret: str = "s3cret") -> None:
        self.secret = secret
        self.writers: list[asyncio.StreamWriter] = []
        self.logged_in = asyncio.Event()
        self.db: dict[str, str] = {}
        self.server: asyncio.Server | None = None
        self.port = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"Asterisk Call Manager/9.0.0\r\n")
        await writer.drain()
        buffer: list[str] = []
        try:
            while raw := await reader.readline():
                line = raw.decode().rstrip("\r\n")
                if line:
                    buffer.append(line)
                    continue
                if buffer:
                    await self._action(parse_message("\n".join(buffer)), writer)
                    buffer = []
        except (ConnectionError, asyncio.CancelledError):
            pass

    async def _action(self, msg: dict[str, str], writer: asyncio.StreamWriter) -> None:
        aid = msg.get("ActionID", "")
        action = msg.get("Action", "").lower()
        if action == "login":
            ok = msg.get("Secret") == self.secret
            reply = "Success" if ok else "Error"
            text = "Authentication accepted" if ok else "Authentication failed"
            writer.write(
                f"Response: {reply}\r\nActionID: {aid}\r\nMessage: {text}\r\n\r\n".encode()
            )
            if ok:
                self.writers.append(writer)
                self.logged_in.set()
        elif action == "dbput":
            self.db[f"{msg['Family']}/{msg['Key']}"] = msg["Val"]
            writer.write(
                f"Response: Success\r\nActionID: {aid}\r\nMessage: Updated database successfully\r\n\r\n".encode()
            )
        elif action == "dbdel":
            self.db.pop(f"{msg['Family']}/{msg['Key']}", None)
            writer.write(
                f"Response: Success\r\nActionID: {aid}\r\nMessage: Key deleted successfully\r\n\r\n".encode()
            )
        elif action == "dbget":
            key = f"{msg['Family']}/{msg['Key']}"
            if key in self.db:
                writer.write(
                    f"Response: Success\r\nActionID: {aid}\r\nEventList: start\r\nMessage: Result will follow\r\n\r\n".encode()
                )
                writer.write(
                    f"Event: DBGetResponse\r\nFamily: {msg['Family']}\r\nKey: {msg['Key']}\r\nVal: {self.db[key]}\r\nActionID: {aid}\r\n\r\n".encode()
                )
            else:
                writer.write(
                    f"Response: Error\r\nActionID: {aid}\r\nMessage: Database entry not found\r\n\r\n".encode()
                )
        else:
            writer.write(f"Response: Success\r\nActionID: {aid}\r\n\r\n".encode())
        await writer.drain()

    async def event(self, **fields: str) -> None:
        text = "".join(f"{k}: {v}\r\n" for k, v in fields.items()) + "\r\n"
        for writer in self.writers:
            writer.write(text.encode())
            await writer.drain()

    async def stop(self) -> None:
        for writer in self.writers:
            writer.close()
        if self.server:
            self.server.close()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.server.wait_closed(), 1)


@pytest.fixture
async def ami(hass: HomeAssistant, socket_enabled) -> AsyncIterator[tuple[FakePbx, FakeAmi]]:
    pbx, fake = FakePbx(), FakeAmi()
    await pbx.start()
    await fake.start()
    yield pbx, fake
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)
    await fake.stop()
    await pbx.stop()


async def _setup(
    hass: HomeAssistant, pbx: FakePbx, fake: FakeAmi, secret: str = "s3cret"
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home phones",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: pbx.port},
        options={
            CONF_EXTENSIONS: "901: NEC Line 2",
            CONF_PHONEBOOK: "0491570156: Alex",
            CONF_AMI_HOST: "127.0.0.1",
            CONF_AMI_PORT: fake.port,
            CONF_AMI_USER: "homeassistant",
            CONF_AMI_SECRET: secret,
            CONF_DND_EXTENSIONS: "901, 902",
        },
        unique_id=f"127.0.0.1:{pbx.port}",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_ringing_answered_ended(hass: HomeAssistant, ami) -> None:
    pbx, fake = ami
    ringing = async_capture_events(hass, EVENT_RINGING)
    entry = await _setup(hass, pbx, fake)
    async with asyncio.timeout(3):
        await fake.logged_in.wait()
    await _wait(
        hass, lambda: hass.states.get("binary_sensor.home_phones_freepbx_connection").state == "on"
    )

    await fake.event(
        Event="Newchannel",
        Uniqueid="1.1",
        Linkedid="1.1",
        ChannelStateDesc="Ring",
        CallerIDNum="0491570156",
        CallerIDName="<unknown>",
        Exten="901",
    )
    await fake.event(
        Event="DialBegin",
        Uniqueid="1.1",
        Linkedid="1.1",
        CallerIDNum="0491570156",
        DestCallerIDNum="901",
    )
    await _wait(hass, lambda: hass.states.get("binary_sensor.home_phones_ringing").state == "on")
    await _wait(hass, lambda: len(ringing) == 1)  # up to a second later
    assert ringing[0].data["caller_name"] == "Alex"
    assert ringing[0].data["station_name"] == "NEC Line 2"
    assert hass.states.get("sensor.home_phones_current_caller").state == "Alex"
    assert hass.states.get("event.home_phones_live_call").attributes["event_type"] == "ringing"
    from custom_components.nec_pbx.diagnostics import async_get_config_entry_diagnostics

    freepbx = (await async_get_config_entry_diagnostics(hass, entry))["freepbx"]
    assert freepbx["connected"] is True
    assert freepbx["ringing"] == 1
    assert freepbx["auth_failed"] is False

    await fake.event(
        Event="DialEnd", Uniqueid="1.1", Linkedid="1.1", DialStatus="ANSWER", DestCallerIDNum="901"
    )
    await _wait(hass, lambda: hass.states.get("binary_sensor.home_phones_on_a_call").state == "on")
    assert hass.states.get("binary_sensor.home_phones_ringing").state == "off"

    await fake.event(Event="Hangup", Uniqueid="1.1", Linkedid="1.1")
    await _wait(hass, lambda: hass.states.get("binary_sensor.home_phones_on_a_call").state == "off")
    assert hass.states.get("event.home_phones_live_call").attributes["event_type"] == "ended"
    assert (
        hass.states.get("sensor.home_phones_current_caller").state == "unknown"
    )  # nobody is ringing
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_do_not_disturb_switch(hass: HomeAssistant, ami) -> None:
    pbx, fake = ami
    entry = await _setup(hass, pbx, fake)
    async with asyncio.timeout(3):
        await fake.logged_in.wait()
    switch = "switch.nec_line_2_do_not_disturb"
    await _wait(hass, lambda: hass.states.get(switch).state != "unavailable")
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    assert fake.db["DND/901"] == "YES"
    assert hass.states.get(switch).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    assert "DND/901" not in fake.db
    # Set from a phone (*76): the next check picks it up.
    fake.db["DND/901"] = "YES"
    from homeassistant.helpers.entity_component import async_update_entity

    await async_update_entity(hass, switch)
    assert hass.states.get(switch).state == "on"

    # The switch is on the extension's own device.
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    device = dr.async_get(hass).async_get(er.async_get(hass).async_get(switch).device_id)
    assert device.name == "NEC Line 2"

    # FreePBX pushes the change (*76 on a phone): no need to wait for a check.
    await fake.event(Event="DeviceStateChange", Device="Custom:DND901", State="NOT_INUSE")
    await _wait(hass, lambda: hass.states.get(switch).state == "off")
    await fake.event(Event="DeviceStateChange", Device="Custom:DND902", State="BUSY")
    await fake.event(Event="DeviceStateChange", Device="Custom:DND901", State="BUSY")
    await _wait(hass, lambda: hass.states.get(switch).state == "on")
    assert entry.runtime_data.dnd_pushed
    # 902 isn't a named extension, so its switch stays on the phone system's device.
    assert hass.states.get("switch.home_phones_do_not_disturb_902").state == "on"

    # After a push, the regular check is skipped until DND_FALLBACK_POLL has passed.
    from datetime import timedelta
    from unittest.mock import AsyncMock, patch

    get_dnd = AsyncMock(return_value=False)
    with patch.object(entry.runtime_data.ami, "get_dnd", get_dnd):
        await async_update_entity(hass, switch)
        get_dnd.assert_not_awaited()
        with patch("custom_components.nec_pbx.switch.DND_FALLBACK_POLL", timedelta(0)):
            await async_update_entity(hass, switch)
        get_dnd.assert_awaited_once()
    assert hass.states.get(switch).state == "off"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_wrong_ami_password_stops_trying(hass: HomeAssistant, ami) -> None:
    pbx, fake = ami
    entry = await _setup(hass, pbx, fake, secret="wrong")
    client = entry.runtime_data.ami
    await _wait(hass, lambda: client.auth_failed)  # after one retry
    assert client.last_error.startswith("login")
    assert hass.states.get("binary_sensor.home_phones_freepbx_connection").state == "off"

    # Home Assistant asks for the login again.
    await hass.async_block_till_done()
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["context"]["source"] == "reauth"
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_AMI_USER: "homeassistant", CONF_AMI_SECRET: "still wrong"}
    )
    assert result["errors"] == {"base": "ami_auth"}
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_AMI_USER: "homeassistant", CONF_AMI_SECRET: "s3cret"}
    )
    assert result["reason"] == "reauth_successful"
    assert entry.options[CONF_AMI_SECRET] == "s3cret"
    await hass.async_block_till_done()
    client = entry.runtime_data.ami
    await _wait(hass, lambda: client.connected)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_reauth_freepbx_unreachable(hass: HomeAssistant, ami) -> None:
    pbx, fake = ami
    await _setup(hass, pbx, fake, secret="wrong")
    await _wait(hass, lambda: bool(hass.config_entries.flow.async_progress_by_handler(DOMAIN)))
    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    from unittest.mock import patch

    with patch(
        "custom_components.nec_pbx.config_flow.async_test_login", side_effect=OSError("down")
    ):
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {CONF_AMI_USER: "homeassistant", CONF_AMI_SECRET: "s3cret"}
        )
    assert result["errors"] == {"base": "ami_cannot_connect"}
    for e in hass.config_entries.async_entries(DOMAIN):
        if e.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(e.entry_id)


async def test_reauth_aborts_once_freepbx_is_turned_off(hass: HomeAssistant, ami) -> None:
    pbx, fake = ami
    entry = await _setup(hass, pbx, fake)
    options = {k: v for k, v in entry.options.items() if k != CONF_AMI_HOST}
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done()
    result = await entry.start_reauth_flow(hass)
    assert result["reason"] == "ami_not_configured"


async def test_tls_option_connects_with_tls(hass: HomeAssistant, ami) -> None:
    import ssl
    from unittest.mock import patch

    from custom_components.nec_pbx.const import CONF_AMI_TLS

    pbx, fake = ami
    entry = await _setup(hass, pbx, fake)
    assert entry.runtime_data.ami._ssl is None
    # The fake speaks plain text, so the reloaded client isn't started.
    with (
        patch("custom_components.nec_pbx.config_flow.async_test_login") as login,
        patch("custom_components.nec_pbx.AmiClient.start"),
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {**entry.options, CONF_AMI_TLS: True}
        )
        await hass.async_block_till_done()
    assert result["type"] == "create_entry"
    assert isinstance(login.await_args.kwargs["ssl"], ssl.SSLContext)
    assert isinstance(entry.runtime_data.ami._ssl, ssl.SSLContext)


@pytest.mark.skipif(
    importlib.util.find_spec("homeassistant.components.event.trigger") is None,
    reason="the event.received trigger needs Home Assistant 2026.7 or newer",
)
async def test_announcement_blueprint(hass: HomeAssistant, ami) -> None:
    from pathlib import Path
    import shutil

    from homeassistant.core import ServiceCall
    from homeassistant.setup import async_setup_component
    from homeassistant.util import dt as dt_util

    pbx, fake = ami
    await _setup(hass, pbx, fake)
    async with asyncio.timeout(3):
        await fake.logged_in.wait()
    name = "caller_announcement.yaml"
    source = Path(__file__).parent.parent / "blueprints/automation/nec_pbx" / name
    target = Path(hass.config.path("blueprints/automation/nec_pbx"))
    await hass.async_add_executor_job(lambda: target.mkdir(parents=True, exist_ok=True))
    await hass.async_add_executor_job(shutil.copy, source, target / name)
    spoken: list[dict] = []

    async def speak(call: ServiceCall) -> None:
        spoken.append(dict(call.data))

    hass.services.async_register("tts", "speak", speak)
    # Quiet hours that never cover now.
    now = dt_util.now()
    quiet_from = (now + __import__("datetime").timedelta(hours=2)).strftime("%H:%M:00")
    quiet_until = (now + __import__("datetime").timedelta(hours=3)).strftime("%H:%M:00")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "id": "announce",
                "use_blueprint": {
                    "path": f"nec_pbx/{name}",
                    "input": {
                        "live_call": "event.home_phones_live_call",
                        "tts_engine": "tts.piper",
                        "speakers": ["media_player.kitchen"],
                        "quiet_from": quiet_from,
                        "quiet_until": quiet_until,
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    await fake.event(
        Event="Newchannel",
        Uniqueid="2.1",
        Linkedid="2.1",
        ChannelStateDesc="Ring",
        CallerIDNum="0491570156",
        CallerIDName="",
        Exten="901",
    )
    for _ in range(100):
        await asyncio.sleep(0.02)
        if spoken:
            break
    assert spoken[0]["message"] == "Phone call from Alex"
    assert spoken[0]["media_player_entity_id"] == ["media_player.kitchen"]
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "automation.automation_0"}, blocking=True
    )


async def test_spaces_around_the_freepbx_host_are_removed(hass: HomeAssistant, ami) -> None:
    pbx, fake = ami
    entry = await _setup(hass, pbx, fake)
    # Saved with spaces by an earlier version.
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_AMI_HOST: " 127.0.0.1 "}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.ami.host == "127.0.0.1"
    await _wait(hass, lambda: entry.runtime_data.ami.connected)
    # Typed with spaces in the options now.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {**entry.options})
    assert result["data"][CONF_AMI_HOST] == "127.0.0.1"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("flow", "changes"),
    [
        ("reconfigure", {}),
        ("reconfigure", {CONF_HOST: "localhost"}),
        ("reauth", {CONF_AMI_USER: "homeassistant", CONF_AMI_SECRET: "s3cret"}),
        ("reauth", {CONF_AMI_USER: "ha2", CONF_AMI_SECRET: "s3cret"}),
        ("options", {CONF_EXTENSIONS: "901: Sam"}),
    ],
)
async def test_a_change_reloads_once(
    hass: HomeAssistant, ami, flow: str, changes: dict[str, str]
) -> None:
    """Also when nothing changed: a rejected login is only tried again after a reload."""
    from unittest.mock import AsyncMock, patch

    pbx, fake = ami
    entry = await _setup(hass, pbx, fake)
    with (
        patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload,
        patch("custom_components.nec_pbx.config_flow.async_probe"),
        patch("custom_components.nec_pbx.config_flow.async_test_login"),
    ):
        if flow == "options":
            result = await hass.config_entries.options.async_init(entry.entry_id)
            result = await hass.config_entries.options.async_configure(
                result["flow_id"], {**entry.options, **changes}
            )
        else:
            start = entry.start_reauth_flow if flow == "reauth" else entry.start_reconfigure_flow
            data = changes if flow == "reauth" else {**entry.data, **changes}
            result = await start(hass)
            result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
            assert result["reason"] == f"{flow}_successful"
        await hass.async_block_till_done()
    reload.assert_awaited_once_with(entry.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def _ringing_setup(hass: HomeAssistant, ami) -> tuple[MockConfigEntry, list, list, list]:
    """Set up, and capture the ringing, live call and Live call entity events."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_state_change_event

    from custom_components.nec_pbx.const import EVENT_LIVE

    pbx, fake = ami
    ringing = async_capture_events(hass, EVENT_RINGING)
    live = async_capture_events(hass, EVENT_LIVE)
    entry = await _setup(hass, pbx, fake)
    async with asyncio.timeout(3):
        await fake.logged_in.wait()
    entity: list[tuple[str, str | None]] = []

    @callback
    def _changed(event) -> None:
        attributes = event.data["new_state"].attributes
        if attributes.get("event_type"):
            entity.append((attributes["event_type"], attributes["extension"]))

    async_track_state_change_event(hass, ["event.home_phones_live_call"], _changed)
    return entry, ringing, live, entity


async def test_one_ringing_event_per_extension(hass: HomeAssistant, ami) -> None:
    fake = ami[1]
    entry, ringing, live, entity = await _ringing_setup(hass, ami)

    # One phone: the call comes in on an outside number, its leg to the phone starts,
    # then the phone rings.
    leg = {"Uniqueid": "1.1", "Linkedid": "1.1", "CallerIDNum": "0400000000"}
    await fake.event(Event="Newchannel", ChannelStateDesc="Ring", Exten="0400000001", **leg)
    await fake.event(
        Event="Newchannel", ChannelStateDesc="Down", Exten="s", Uniqueid="1.2", Linkedid="1.1"
    )
    await fake.event(Event="DialBegin", DestCallerIDNum="901", **leg)
    await _wait(hass, lambda: len(ringing) == 1)
    await asyncio.sleep(1.2)  # nothing more comes after the wait
    assert [(e.data["extension"], e.data["first"]) for e in ringing] == [("901", True)]

    # It rings a second phone too, is answered there and put through to a third.
    await fake.event(Event="DialBegin", DestCallerIDNum="902", **leg)
    await fake.event(Event="DialEnd", DialStatus="ANSWER", DestCallerIDNum="902", **leg)
    await fake.event(Event="DialBegin", DestCallerIDNum="903", **leg)
    await fake.event(Event="DialBegin", DestCallerIDNum="901", **leg)  # already rung
    await fake.event(Event="Hangup", **leg)
    await _wait(hass, lambda: len(entity) == 3)
    rang = [("901", True), ("902", False), ("903", False)]
    assert [(e.data["extension"], e.data["first"]) for e in ringing] == rang
    assert [
        (e.data["extension"], e.data["first"]) for e in live if e.data["change"] == "ringing"
    ] == rang
    assert [change for change, _extension in entity] == ["ringing", "answered", "ended"]

    # A short call that never rings a phone still sends its event.
    leg |= {"Uniqueid": "2.1", "Linkedid": "2.1"}
    await fake.event(Event="Newchannel", ChannelStateDesc="Ring", Exten="s", **leg)
    await fake.event(Event="Hangup", **leg)
    await _wait(hass, lambda: len(entity) == 5)
    assert (ringing[-1].data["extension"], ringing[-1].data["first"]) == (None, True)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_phone_that_rings_after_the_wait_sends_its_event(hass: HomeAssistant, ami) -> None:
    """A menu or attendant takes the call first; the phone rings later."""
    fake = ami[1]
    entry, ringing, _live, entity = await _ringing_setup(hass, ami)
    leg = {"Uniqueid": "1.1", "Linkedid": "1.1", "CallerIDNum": "0400000000"}
    await fake.event(Event="Newchannel", ChannelStateDesc="Ring", Exten="990", **leg)
    await _wait(hass, lambda: len(ringing) == 1)  # the wait is over
    await fake.event(Event="DialBegin", DestCallerIDNum="901", **leg)
    await _wait(hass, lambda: len(ringing) == 2)
    assert [(e.data["extension"], e.data["first"]) for e in ringing] == [
        ("990", True),
        ("901", False),
    ]
    assert ringing[1].data["station_name"] == "NEC Line 2"
    assert entity == [("ringing", "990")]
    assert await hass.config_entries.async_unload(entry.entry_id)
