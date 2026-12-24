"""NEC PBX: call records from an NEC SL2100 / SV9100 phone system."""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import re
from typing import Any

from aionecpbx.ami import DEFAULT_AMI_PORT, AmiClient, LiveCall
from aionecpbx.client import SmdrClient
from aionecpbx.smdr import (
    DATE_AUTO,
    DIRECTION_INCOMING,
    DIRECTION_OUTGOING,
    SmdrRecord,
    lookup_name,
    normalise_number,
    parse_line,
    parse_mapping,
    redact_line,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import (
    CALLBACK_TYPE,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util
from homeassistant.util.ssl import get_default_context

try:  # Home Assistant 2026.10 moved its schemas to probatio.
    import probatio as vol
except ImportError:  # pragma: no cover - older Home Assistant
    import voluptuous as vol  # type: ignore[no-redef]

from .attendant import AttendantApi, AttendantCoordinator, unencrypted_off_lan
from .const import (
    CLOCK_CHECK_AFTER,
    CONF_AMI_HOST,
    CONF_AMI_PORT,
    CONF_AMI_SECRET,
    CONF_AMI_TLS,
    CONF_AMI_USER,
    CONF_ATTENDANT_TOKEN,
    CONF_ATTENDANT_URL,
    CONF_DATE_ORDER,
    CONF_EXTENSIONS,
    CONF_LINES,
    CONF_MISSED_TODO,
    CONF_PHONEBOOK,
    CONF_PHONEBOOK_TODO,
    DOMAIN,
    EVENT_CALL,
    EVENT_LIVE,
    EVENT_MISSED_CALL,
    EVENT_RINGING,
    HISTORY_CALLS,
    ISSUE_CLOCK,
    ISSUE_UNREACHABLE,
    LIVE_WINDOW,
    OUTAGE_ISSUE_AFTER,
    OUTAGE_OVER_AFTER,
    RECENT_CALLS,
    RINGING_WAIT,
    SEEN_LINES,
    SERVICE_ATTENDANT_MARK_DONE,
    SERVICE_ATTENDANT_SET_ANSWERING,
    SERVICE_SAVE_CALLER,
    SIGNAL_CALL,
    SIGNAL_DND,
    SIGNAL_LIVE,
    SIGNAL_NEW_RECORD,
    SIGNAL_UPDATE,
    STORAGE_VERSION,
)
from .entity import attendant_identifier, pbx_device_info

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CALENDAR,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass
class NecPbxData:
    """Runtime state for one PBX."""

    client: SmdrClient
    extensions: dict[str, str]
    phonebook: dict[str, str]
    recent: deque[SmdrRecord] = field(default_factory=lambda: deque(maxlen=RECENT_CALLS))
    last_call: SmdrRecord | None = None
    last_missed: SmdrRecord | None = None
    last_by_station: dict[str, SmdrRecord] = field(default_factory=dict)
    last_raw: str | None = None
    unparsed_lines: int = 0
    date_order: str = DATE_AUTO
    # Lines already counted (normalised), oldest first; saved across restarts.
    seen: OrderedDict[str, None] = field(default_factory=OrderedDict)
    replayed_lines: int = 0
    # Extensions that made or took calls but have no name in the options.
    unnamed_stations: set[str] = field(default_factory=set)
    lines: dict[str, str] = field(default_factory=dict)  # trunk number -> name
    # Every new call (not replays), oldest first, for the call history calendar.
    history: list[dict[str, Any]] = field(default_factory=list)
    ami: AmiClient | None = None
    last_live: LiveCall | None = None
    manual_phonebook: dict[str, str] = field(default_factory=dict)
    todo_phonebook: dict[str, str] = field(default_factory=dict)
    # Device registry id of the phone system, the parent of extensions and lines.
    pbx_device_id: str | None = None
    # The options this setup was loaded with, to tell what a later change touched.
    options: dict[str, Any] = field(default_factory=dict)
    # FreePBX has pushed a do-not-disturb change, so the switches can poll less.
    dnd_pushed: bool = False
    # The optional AI attendant engine, when its address is set in the options.
    attendant: AttendantCoordinator | None = None


type NecPbxConfigEntry = ConfigEntry[NecPbxData]


def line_key(line: str) -> str:
    """The same call printed twice (live, then replayed) gives the same key."""
    return " ".join(line.split()).upper()


def _newer(record: SmdrRecord, current: SmdrRecord | None) -> bool:
    if current is None or current.start is None or record.start is None:
        return True
    return record.start >= current.start


def parse_phonebook(text: str) -> dict[str, str]:
    """The typed phonebook, with numbers written the way every other list has them
    ("+61 400 000 000" as "0400000000"), so one number can't have two names."""
    return {normalise_number(number): name for number, name in parse_mapping(text).items()}


_RE_PHONE = re.compile(r"\+?\d[\d ()-]{5,}\d")

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


def parse_todo_items(items: list[dict[str, Any]]) -> dict[str, str]:
    """Phonebook entries from to-do items: "Alex" with "0491 570 156" in the
    description, or "Alex 0491 570 156" / "Alex: 0491 570 156" as the item itself."""
    book: dict[str, str] = {}
    for item in items:
        summary = str(item.get("summary") or "").strip()
        description = str(item.get("description") or "").strip()
        name = summary
        match = _RE_PHONE.search(description)
        if match is None:
            match = _RE_PHONE.search(summary)
            if match is None:
                continue
            name = summary.replace(match.group(0), "")
        name = name.strip(" :-,\t")
        if name:
            book[normalise_number(match.group(0))] = name
    return book


_RE_CALL_BACK = re.compile(r"Call back (\+?\d+)")


def missed_todo_text(record: SmdrRecord) -> str:
    """ "Call back 0491570156 (Alex) missed 3:42 pm at Reception"."""
    text = f"Call back {record.number}"
    if record.caller_name:
        text += f" ({record.caller_name})"
    if record.start is not None:
        t = dt_util.as_local(record.start)
        text += f" missed {t.hour % 12 or 12}:{t:%M} {'am' if t.hour < 12 else 'pm'}"
    if record.station:
        text += f" at {record.station_name or 'extension ' + record.station}"
    return text


async def _update_missed_todo(hass: HomeAssistant, todo: str, record: SmdrRecord) -> None:
    """Add a missed call to the list; tick it off when that number is called back."""
    number = record.number
    if not number or number.upper().endswith("X"):
        return  # hidden or no number: nothing to call back
    try:
        if record.missed:
            await hass.services.async_call(
                "todo",
                "add_item",
                {"entity_id": todo, "item": missed_todo_text(record)},
                blocking=True,
            )
            return
        if record.direction != DIRECTION_OUTGOING:
            return
        response = await hass.services.async_call(
            "todo",
            "get_items",
            {"entity_id": todo, "status": ["needs_action"]},
            blocking=True,
            return_response=True,
        )
        result = (response or {}).get(todo)
        raw = result.get("items") if isinstance(result, dict) else None
        items = [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []
        key = normalise_number(number)
        for item in items:
            summary = str(item.get("summary") or "")
            match = _RE_CALL_BACK.match(summary)
            if match and normalise_number(match.group(1)) == key:
                await hass.services.async_call(
                    "todo",
                    "update_item",
                    {"entity_id": todo, "item": item.get("uid") or summary, "status": "completed"},
                    blocking=True,
                )
    except (HomeAssistantError, vol.Invalid) as err:
        _LOGGER.warning("Couldn't update the missed-call list %s: %s", todo, err)


def _merge_phonebook(data: NecPbxData) -> None:
    """The options' phonebook wins over the to-do list for the same number."""
    data.phonebook = {**data.todo_phonebook, **data.manual_phonebook}


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the save-caller action."""

    async def save_caller(call: ServiceCall) -> ServiceResponse:
        entries = list(hass.config_entries.async_loaded_entries(DOMAIN))
        if entry_id := call.data.get("config_entry_id"):
            entries = [e for e in entries if e.entry_id == entry_id]
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_set_up")
        if len(entries) > 1:  # don't guess which phone system's phonebook to write
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="config_entry_required"
            )
        entry: NecPbxConfigEntry = entries[0]
        data = entry.runtime_data
        number: str | None = call.data.get("number")
        if not number:
            last = next(
                (r for r in data.recent if r.direction == DIRECTION_INCOMING and r.number), None
            )
            if last is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="no_caller_yet"
                )
            number = str(last.number)
        if number.upper().endswith("X"):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="number_hidden",
                translation_placeholders={"number": number},
            )
        name = call.data["name"].strip()
        key = normalise_number(number)
        todo = entry.options.get(CONF_PHONEBOOK_TODO)
        if todo:
            await hass.services.async_call(
                "todo",
                "add_item",
                {"entity_id": todo, "item": name, "description": number},
                blocking=True,
            )
        else:
            # Replace the number's old line: the options refuse a number listed twice.
            lines = [
                line
                for line in entry.options.get(CONF_PHONEBOOK, "").splitlines()
                if parse_phonebook(line).keys() != {key}
            ]
            text = "\n".join([*lines, f"{key}: {name}"])
            hass.config_entries.async_update_entry(
                entry, options={**entry.options, CONF_PHONEBOOK: text.strip()}
            )
        if todo:
            data.todo_phonebook[key] = name  # the list's own update refreshes it too
        else:
            data.manual_phonebook[key] = name  # saved in the options too; no reload needed
        _merge_phonebook(data)
        return {"name": name, "number": number}

    hass.services.async_register(
        DOMAIN,
        SERVICE_SAVE_CALLER,
        save_caller,
        schema=vol.Schema(
            {
                vol.Required("name"): cv.string,
                vol.Optional("number"): cv.string,
                vol.Optional("config_entry_id"): cv.string,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )

    def _attendant(call: ServiceCall) -> AttendantCoordinator:
        entries: list[NecPbxConfigEntry] = list(hass.config_entries.async_loaded_entries(DOMAIN))
        if entry_id := call.data.get("config_entry_id"):
            entries = [e for e in entries if e.entry_id == entry_id]
        for entry in entries:
            if entry.runtime_data.attendant is not None:
                return entry.runtime_data.attendant
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="attendant_not_set_up"
        )

    async def mark_message_done(call: ServiceCall) -> None:
        await _attendant(call).async_mark_message(str(call.data["message_id"]), "done")

    async def set_answering(call: ServiceCall) -> None:
        await _attendant(call).async_set_answering(call.data["enabled"])

    hass.services.async_register(
        DOMAIN,
        SERVICE_ATTENDANT_MARK_DONE,
        mark_message_done,
        schema=vol.Schema(
            {
                vol.Required("message_id"): cv.string,
                vol.Optional("config_entry_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ATTENDANT_SET_ANSWERING,
        set_answering,
        schema=vol.Schema(
            {
                vol.Required("enabled"): cv.boolean,
                vol.Optional("config_entry_id"): cv.string,
            }
        ),
    )
    return True


def _options(entry: ConfigEntry) -> tuple[dict[str, str], dict[str, str]]:
    extensions = parse_mapping(entry.options.get(CONF_EXTENSIONS, ""))
    phonebook = parse_phonebook(entry.options.get(CONF_PHONEBOOK, ""))
    return extensions, phonebook


def _store(hass: HomeAssistant, entry: NecPbxConfigEntry) -> Store[dict[str, Any]]:
    """The saved calls: lines already counted, and the call history."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.seen")


async def async_setup_entry(hass: HomeAssistant, entry: NecPbxConfigEntry) -> bool:
    """Set up the PBX from a config entry."""
    extensions, phonebook = _options(entry)
    signal = SIGNAL_UPDATE.format(entry.entry_id)
    issue_id = ISSUE_UNREACHABLE.format(entry.entry_id)
    clock_issue_id = ISSUE_CLOCK.format(entry.entry_id)
    connected_at = hass.loop.time()
    outage_timer: CALLBACK_TYPE | None = None  # until the issue is raised or cleared
    down_since: float | None = None
    store = _store(hass, entry)
    stored = await store.async_load() or {}
    seen: OrderedDict[str, None] = OrderedDict.fromkeys(stored.get("lines", [])[-SEEN_LINES:])
    history: list[dict[str, Any]] = list(stored.get("history", []))[-HISTORY_CALLS:]

    @callback
    def _seen_data() -> dict[str, Any]:
        data = entry.runtime_data
        return {"lines": list(data.seen), "history": data.history[-HISTORY_CALLS:]}

    @callback
    def _raise_outage_issue(_now: object) -> None:
        nonlocal outage_timer
        outage_timer = None
        client = entry.runtime_data.client
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="call_log_unreachable",
            translation_placeholders={
                "name": entry.title,
                "address": f"{client.host}:{client.port}",
                "error": client.last_error or "no answer",
            },
        )

    @callback
    def _outage_over(_now: object) -> None:
        nonlocal down_since, outage_timer
        down_since = outage_timer = None
        ir.async_delete_issue(hass, DOMAIN, issue_id)

    @callback
    def _watch_outage(connected: bool) -> None:
        """Repairs issue after a long outage. A connection that keeps dropping is still
        an outage: it only ends once the call log has stayed connected for a while."""
        nonlocal down_since, outage_timer
        if outage_timer:
            outage_timer()
        if connected:
            outage_timer = async_call_later(hass, OUTAGE_OVER_AFTER, _outage_over)
            return
        now = hass.loop.time()
        down_since = down_since or now
        left = OUTAGE_ISSUE_AFTER.total_seconds() - (now - down_since)
        outage_timer = async_call_later(hass, max(left, 0), _raise_outage_issue)

    @callback
    def _stop_watching() -> None:
        nonlocal outage_timer
        if outage_timer:
            outage_timer()
            outage_timer = None
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        ir.async_delete_issue(hass, DOMAIN, clock_issue_id)

    @callback
    def _check_clock(ended: datetime) -> None:
        """A call is printed as it ends. After the stored calls sent on connecting, one
        that ended long before or after now means a wrong clock (or date order), and
        calls it makes look old send no events."""
        if hass.loop.time() - connected_at < CLOCK_CHECK_AFTER.total_seconds():
            return
        now = dt_util.now()
        if now.utcoffset() != (now - timedelta(days=1)).utcoffset():
            return  # daylight saving just changed: the call or the clock may span it
        if abs(now - ended) <= LIVE_WINDOW:
            ir.async_delete_issue(hass, DOMAIN, clock_issue_id)
            return
        ir.async_create_issue(
            hass,
            DOMAIN,
            clock_issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="clock_wrong",
            translation_placeholders={
                "name": entry.title,
                "logged": f"{ended:%Y-%m-%d %H:%M}",
                "received": f"{now:%Y-%m-%d %H:%M}",
            },
        )

    @callback
    def _on_state(connected: bool) -> None:
        nonlocal connected_at
        if connected:
            connected_at = hass.loop.time()
        _watch_outage(connected)
        async_dispatcher_send(hass, signal)

    @callback
    def _on_line(line: str) -> None:
        data = entry.runtime_data
        data.last_raw = line
        record = parse_line(
            line,
            extensions=data.extensions,
            phonebook=data.phonebook,
            now=dt_util.now(),
            date_order=data.date_order,
        )
        if record is None:
            _LOGGER.debug("Ignored SMDR line (header or summary): %r", redact_line(line))
            async_dispatcher_send(hass, signal)
            return
        if record.number is None and record.station is None and record.duration is None:
            data.unparsed_lines += 1
            # The raw line holds numbers and names: logged and diagnosed masked only.
            _LOGGER.warning(
                "Could not read an SMDR line; please report it with your diagnostics, which "
                "include it with the numbers masked"
            )
            _LOGGER.debug("Unreadable SMDR line: %r", redact_line(line))
            async_dispatcher_send(hass, signal)
            return
        key = line_key(line)
        first_time = key not in data.seen
        if first_time and record.ended is not None:
            _check_clock(record.ended)
        if record.start is None:
            record.start = dt_util.now()
        if first_time:
            data.seen[key] = None
            while len(data.seen) > SEEN_LINES:
                data.seen.popitem(last=False)
            store.async_delay_save(_seen_data, 10)
        else:
            data.replayed_lines += 1
        if not any(line_key(r.raw) == key for r in data.recent):
            data.recent.appendleft(record)
            data.recent = deque(
                sorted(data.recent, key=lambda r: r.start or dt_util.now(), reverse=True),
                maxlen=RECENT_CALLS,
            )
        if _newer(record, data.last_call):
            data.last_call = record
        if record.station:
            if _newer(record, data.last_by_station.get(record.station)):
                data.last_by_station[record.station] = record
            if record.station not in data.extensions:
                data.unnamed_stations.add(record.station)
        if record.missed and _newer(record, data.last_missed):
            data.last_missed = record
        if first_time:
            data.history.append(record.as_dict())
            del data.history[:-HISTORY_CALLS]
            async_dispatcher_send(hass, SIGNAL_NEW_RECORD.format(entry.entry_id), record)
        if first_time and record.is_live(dt_util.now(), LIVE_WINDOW):
            # Not the raw line: it would put names and numbers in every event.
            details = {k: v for k, v in record.as_dict().items() if k != "raw"}
            event_data = {"entry_id": entry.entry_id, **details}
            hass.bus.async_fire(EVENT_CALL, event_data)
            if record.missed:
                hass.bus.async_fire(EVENT_MISSED_CALL, event_data)
            async_dispatcher_send(hass, SIGNAL_CALL.format(entry.entry_id), record)
            if missed_todo := entry.options.get(CONF_MISSED_TODO):
                entry.async_create_background_task(
                    hass, _update_missed_todo(hass, missed_todo, record), "nec_pbx missed call"
                )
        else:
            _LOGGER.debug("Stored or repeated call, no event: %r", redact_line(line))
        async_dispatcher_send(hass, signal)

    client = SmdrClient(entry.data[CONF_HOST], entry.data[CONF_PORT], _on_line, _on_state)
    entry.runtime_data = NecPbxData(
        client=client,
        extensions=extensions,
        phonebook=phonebook,
        date_order=entry.options.get(CONF_DATE_ORDER, DATE_AUTO),
        seen=seen,
        lines=parse_mapping(entry.options.get(CONF_LINES, "")),
        history=history,
        manual_phonebook=dict(phonebook),
        options=dict(entry.options),
    )
    # Register the phone system first, so extensions and lines can name it
    # as their parent by device id (Home Assistant 2026.10 and later).
    info = pbx_device_info(entry)
    # Home Assistant 2026.12 made DeviceInfo a dataclass; unpacking it is deprecated.
    fields = getattr(info, "as_dict", lambda: info)()
    entry.runtime_data.pbx_device_id = (
        dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, **fields).id
    )

    if todo_entity := entry.options.get(CONF_PHONEBOOK_TODO):

        async def _load_todo(_event: object = None) -> None:
            if hass.states.get(todo_entity) is None:
                return  # the list isn't loaded yet; its first state change brings us back
            try:
                response = await hass.services.async_call(
                    "todo",
                    "get_items",
                    {"entity_id": todo_entity, "status": ["needs_action", "completed"]},
                    blocking=True,
                    return_response=True,
                )
            except (HomeAssistantError, vol.Invalid) as err:
                _LOGGER.warning("Couldn't read the phonebook list %s: %s", todo_entity, err)
                return
            result = (response or {}).get(todo_entity)
            raw = result.get("items") if isinstance(result, dict) else None
            items = [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []
            data = entry.runtime_data
            data.todo_phonebook = parse_todo_items(items)
            _merge_phonebook(data)
            _LOGGER.debug("Phonebook: %d entries from %s", len(data.todo_phonebook), todo_entity)
            async_dispatcher_send(hass, signal)

        # The list's state is its number of open items: an edited name or number doesn't
        # change it, only reports it again.
        entry.async_on_unload(async_track_state_change_event(hass, [todo_entity], _load_todo))
        entry.async_on_unload(async_track_state_report_event(hass, [todo_entity], _load_todo))
        entry.async_create_background_task(hass, _load_todo(), "nec_pbx phonebook")

    # Older versions saved the address with any spaces typed around it.
    if ami_host := entry.options.get(CONF_AMI_HOST, "").strip():
        # Per call: the extensions its ringing events named, and while the first event
        # waits, how to cancel that and the extension the call came in on.
        rang: dict[str, set[str | None]] = {}
        waits: dict[str, tuple[CALLBACK_TYPE, str | None]] = {}

        @callback
        def _on_live(call: LiveCall, change: str) -> None:
            """One ringing event per extension. FreePBX first says a call came in, then
            which phones it rings: the first event waits a moment for the first phone."""
            entry.runtime_data.last_live = call
            uid = call.uniqueid
            if change != "ringing":
                if uid in waits:
                    _ring(call)
                _fire_live(call, change)
                if change == "ended":
                    rang.pop(uid, None)
            elif uid not in rang:

                @callback
                def _waited(_now: datetime) -> None:
                    _ring(call)

                rang[uid] = set()
                waits[uid] = (async_call_later(hass, RINGING_WAIT, _waited), call.extension)
            elif uid not in waits or call.extension != waits[uid][1]:
                _ring(call)
            async_dispatcher_send(hass, signal)

        @callback
        def _ring(call: LiveCall) -> None:
            """Send a ringing event, unless the call already sent one for this extension."""
            if wait := waits.pop(call.uniqueid, None):
                wait[0]()
            seen = rang[call.uniqueid]
            if seen and (call.extension is None or call.extension in seen):
                return
            first = not seen
            seen.add(call.extension)
            _fire_live(call, "ringing", first=first)

        @callback
        def _fire_live(call: LiveCall, change: str, *, first: bool = True) -> None:
            data = entry.runtime_data
            name = call.caller_name or lookup_name(call.caller_number or "", data.phonebook)
            book_name = lookup_name(call.caller_number or "", data.phonebook)
            event_data: dict[str, Any] = {
                "entry_id": entry.entry_id,
                "change": change,
                "number": call.caller_number,
                "caller_name": book_name or name,
                "extension": call.extension,
                "station_name": data.extensions.get(call.extension or ""),
            }
            if change == "ringing":
                event_data["first"] = first
                hass.bus.async_fire(EVENT_RINGING, event_data)
            hass.bus.async_fire(EVENT_LIVE, event_data)
            if first:  # the Live call entity has one ringing event per call
                async_dispatcher_send(hass, SIGNAL_LIVE.format(entry.entry_id), event_data)

        @callback
        def _on_ami_state(_connected: bool) -> None:
            async_dispatcher_send(hass, signal)

        @callback
        def _on_dnd(extension: str, on: bool) -> None:
            entry.runtime_data.dnd_pushed = True
            async_dispatcher_send(hass, SIGNAL_DND.format(entry.entry_id), extension, on)

        @callback
        def _on_ami_auth_failed(_message: str) -> None:
            # Ask for the FreePBX login again; the call log carries on meanwhile.
            entry.async_start_reauth(hass)
            async_dispatcher_send(hass, signal)

        ami = AmiClient(
            ami_host,
            int(entry.options.get(CONF_AMI_PORT) or DEFAULT_AMI_PORT),
            entry.options.get(CONF_AMI_USER, ""),
            entry.options.get(CONF_AMI_SECRET, ""),
            _on_live,
            _on_ami_state,
            _on_ami_auth_failed,
            _on_dnd,
            ssl=get_default_context() if entry.options.get(CONF_AMI_TLS) else None,
        )
        entry.runtime_data.ami = ami

    if attendant_url := entry.options.get(CONF_ATTENDANT_URL):
        # Optional and separately run: if the engine is down, the phone system still
        # sets up, and the AI attendant entities are unavailable until it answers.
        token = entry.options.get(CONF_ATTENDANT_TOKEN, "")
        if token and unencrypted_off_lan(attendant_url):
            _LOGGER.warning(
                "The AI attendant address uses http:// and isn't on the local network, "
                "so its API token is sent unencrypted; use https:// instead"
            )
        api = AttendantApi(async_get_clientsession(hass), attendant_url, token)
        attendant = AttendantCoordinator(hass, entry, api)
        await attendant.async_refresh()
        entry.runtime_data.attendant = attendant
        entry.async_on_unload(attendant.delete_issue)
        entry.async_create_background_task(
            hass, attendant.async_listen(), "nec_pbx AI attendant events"
        )

    async def _save_now() -> None:
        await store.async_save(_seen_data())

    entry.async_on_unload(_save_now)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    client.start()
    if entry.runtime_data.ami:
        entry.runtime_data.ami.start()
    _watch_outage(False)  # starts the clock until the first connection
    entry.async_on_unload(_stop_watching)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: NecPbxConfigEntry) -> None:
    """Reload so new extensions get their own sensors. A phonebook change on its
    own (such as the save_caller action) is applied in place, without a reload."""
    data = entry.runtime_data
    changed = {
        key
        for key in entry.options.keys() | data.options.keys()
        if entry.options.get(key) != data.options.get(key)
    }
    if changed == {CONF_PHONEBOOK}:
        data.options = dict(entry.options)
        data.manual_phonebook = parse_phonebook(entry.options.get(CONF_PHONEBOOK, ""))
        _merge_phonebook(data)
        async_dispatcher_send(hass, SIGNAL_UPDATE.format(entry.entry_id))
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: NecPbxConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.stop()
        if entry.runtime_data.ami:
            await entry.runtime_data.ami.stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: NecPbxConfigEntry) -> None:
    """Delete the saved calls, which hold callers' numbers, with the entry."""
    await _store(hass, entry).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: NecPbxConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Let an extension or line that's no longer in the options be deleted."""
    data = entry.runtime_data
    current = {(DOMAIN, entry.entry_id)}
    current |= {(DOMAIN, f"{entry.entry_id}_extension_{ext}") for ext in data.extensions}
    current |= {(DOMAIN, f"{entry.entry_id}_line_{trunk}") for trunk in data.lines}
    if data.attendant is not None:
        current.add(attendant_identifier(entry))
    return not device.identifiers & current


__all__ = ["DOMAIN", "NecPbxConfigEntry", "NecPbxData"]
