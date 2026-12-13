"""Diagnostics for NEC PBX: raw SMDR lines with numbers and names masked."""

from __future__ import annotations

import re
from typing import Any

from aionecpbx.smdr import redact_line
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import NecPbxConfigEntry
from .const import CONF_AMI_SECRET, CONF_ATTENDANT_TOKEN, CONF_ATTENDANT_URL

# Never in diagnostics: the FreePBX password, the AI attendant's token and address.
TO_REDACT = {CONF_AMI_SECRET, CONF_ATTENDANT_TOKEN, CONF_ATTENDANT_URL}

# Addresses in connection errors: ('192.0.2.1', 4001), bare IPs, URLs and "host x:port".
_ADDRESS = re.compile(
    r"\('[^']*'(?:, \d+)+\)|https?://\S+|wss?://\S+|\bhost \S+"
    r"|\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"
)


def _scrub(error: str | None) -> str | None:
    """An error message without the addresses in it."""
    return _ADDRESS.sub("**REDACTED**", error) if error else error


def _attendant(entry: NecPbxConfigEntry) -> dict[str, Any] | None:
    """The AI attendant's state, without the token, callers or their messages."""
    coordinator = entry.runtime_data.attendant
    if coordinator is None:
        return None
    data = coordinator.data
    status = data.status if data else {}
    return {
        **async_redact_data(
            {
                CONF_ATTENDANT_URL: entry.options.get(CONF_ATTENDANT_URL),
                CONF_ATTENDANT_TOKEN: entry.options.get(CONF_ATTENDANT_TOKEN, ""),
            },
            TO_REDACT,
        ),
        "last_update_success": coordinator.last_update_success,
        "last_error": _scrub(coordinator.last_error),
        "events_connected": coordinator.events_connected,
        "version": status.get("version"),
        "uptime_s": status.get("uptime_s"),
        "models": status.get("models"),
        "answering_outside": status.get("answering_outside"),
        "active_calls": status.get("active_calls"),
        "new_messages": len(data.messages) if data else None,
        "last_call_outcome": data.last_call.get("outcome") if data and data.last_call else None,
        "avg_first_words_ms": data.stats.get("avg_first_words_ms") if data else None,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: NecPbxConfigEntry
) -> dict[str, Any]:
    """Return diagnostics. Numbers are cut to their first 4 digits."""
    data = entry.runtime_data
    client = data.client
    return {
        "connection": {
            "port": client.port,
            "connected": client.connected,
            "lines_received": client.lines_received,
            "last_error": _scrub(client.last_error),
        },
        "extensions": {ext: "**REDACTED**" for ext in data.extensions},
        "phonebook_entries": len(data.phonebook),
        "unreadable_lines": data.unparsed_lines,
        "repeated_lines": data.replayed_lines,
        "remembered_lines": len(data.seen),
        "date_order": data.date_order,
        "unnamed_extensions": sorted(data.unnamed_stations),
        "last_raw_line": redact_line(data.last_raw),
        "freepbx": (
            {
                "port": data.ami.port,
                "connected": data.ami.connected,
                "auth_failed": data.ami.auth_failed,
                "last_error": _scrub(data.ami.last_error),
                "ringing": len(data.ami.ringing),
                "active": len(data.ami.active),
            }
            if data.ami
            else None
        ),
        "ai_attendant": _attendant(entry),
        "recent": [
            {
                **{
                    k: v
                    for k, v in r.as_dict().items()
                    if k not in ("raw", "number", "caller_name", "station_name")
                },
                "raw": redact_line(r.raw),
                "number": redact_line(r.number),
            }
            for r in data.recent
        ],
    }
