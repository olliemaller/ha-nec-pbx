<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/olliemaller/ha-nec-pbx/main/images/banner-dark.png">
    <img src="https://raw.githubusercontent.com/olliemaller/ha-nec-pbx/main/images/banner.png" alt="NEC PBX for Home Assistant" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img src="https://img.shields.io/badge/Marketplace-Custom-FFFFFF?style=for-the-badge&logo=homeassistant&logoColor=white&labelColor=000000" alt="Home Assistant Marketplace"></a>
  <a href="https://github.com/olliemaller/ha-nec-pbx/releases"><img src="https://img.shields.io/github/v/release/olliemaller/ha-nec-pbx?style=for-the-badge&color=FFFFFF&labelColor=000000&include_prereleases" alt="Release"></a>
  <a href="https://github.com/olliemaller/ha-nec-pbx/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/olliemaller/ha-nec-pbx/validate.yml?branch=main&style=for-the-badge&label=checks&labelColor=000000" alt="Checks"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.2.3%2B-FFFFFF?style=for-the-badge&logo=homeassistant&logoColor=white&labelColor=000000" alt="Home Assistant 2026.2.3+">
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/LICENSE"><img src="https://img.shields.io/github/license/olliemaller/ha-nec-pbx?style=for-the-badge&label=licence&color=FFFFFF&labelColor=000000" alt="Licence"></a>
  <a href="https://maller.com.au/projects/nec-pbx/"><img src="https://img.shields.io/badge/Read-the%20write--up-FFFFFF?style=for-the-badge&labelColor=000000" alt="Read the write-up"></a>
  <a href="https://maller.com.au/"><img src="https://img.shields.io/badge/Site-maller.com.au-FFFFFF?style=for-the-badge&labelColor=000000" alt="maller.com.au"></a>
</p>

<p align="center">
  <b>Who called, which room answered and what was missed, from your NEC SL2100 or SV9100.</b><br>
  Reads the phone system's built-in call log over your network, so <b>no CTI licence, cloud or extra software is needed.</b>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=olliemaller&repository=ha-nec-pbx&category=integration"><img src="https://my.home-assistant.io/badges/hacs_repository.svg" alt="Open in the Marketplace"></a>
  &nbsp;
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=nec_pbx"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add integration"></a>
</p>

<p align="center">
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Installation.md">Install</a> ·
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Setup.md">Set up</a> ·
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Features.md">Features</a> ·
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Automations.md">Automations</a> ·
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/AI-attendant.md">AI attendant</a> ·
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Troubleshooting.md">Troubleshooting</a> ·
  <a href="https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/README.md">All docs</a>
</p>

---

> [!IMPORTANT]
> **Unofficial.** Not affiliated with or endorsed by NEC. "NEC", "SL2100" and "SV9100" are trademarks of their owner, used here only to describe compatibility.

> [!NOTE]
> The phone system writes a call record **when a call ends**. This integration tells you about finished and missed calls, not "the phone is ringing now". Live ringing needs NEC's paid CTI licence.

## What you get

| | |
|---|---|
| **Last call** | When it was, in or out, the number, the caller's name, the room, how long it lasted and whether it was answered. |
| **Missed calls** | A "Last missed call" sensor, and a [ready-made blueprint](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Automations.md#missed-call-blueprint) that notifies your phone. |
| **Call event** | One **Call** event per finished call, typed incoming, missed, outgoing or internal, ready to pick in the automation editor. |
| **Every room and line** | Each extension and outside line you name gets its own device with its last call, calls today, talk time and a Call event. |
| **Totals** | Calls, missed calls and talk time for today, this week and this month, the longest call today and unknown callers today. Calls, missed calls and talk time today for each extension. |
| **Missed-call list** | Optional: each missed call goes on a Home Assistant to-do list as "Call back ...", and is ticked off when you call that number back. |
| **Call history** | Every call on a calendar, kept across restarts. |
| **Live from FreePBX** | Optional: ringing, on a call, who's calling, do-not-disturb switches, and a blueprint that announces callers on your speakers. Only real calls ring: a FreePBX phone dialling out doesn't. The connection is checked with a `Ping` every minute and reconnects by itself, and can use TLS. [Setup](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Setup.md). |
| **Daily counts** | Calls today, missed calls today and talk time today, reset at midnight. Calls the phone system prints again after a reconnect or restart are never counted twice. |
| **Logbook** | A readable line for every call, like *missed call from Sam to Family, rang 21 s*. |
| **Repairs** | A warning if the call log has been unreachable for 10 minutes, cleared by itself when it's back. |
| **Recent calls** | The last 20 calls as a list, ready for a dashboard card. |
| **Names, not numbers** | A phonebook in the options, or a Home Assistant to-do list you edit from your phone, puts names on callers. `nec_pbx.save_caller` adds the last caller. |
| **[Automations](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Automations.md)** | `nec_pbx_call` and `nec_pbx_missed_call` events with everything about the call. |
| **Fast and local** | Pushed from the phone system the moment a call ends. Notices a dead connection within about 90 seconds and reconnects by itself. No cloud. |
| **Both NEC layouts** | Reads the `IC/OG` layout and the SV9100-style `PIN/POT/PTRS/IVIN` layout, with day/month or month/day dates (automatic, or set it under **Configure**). |
| **Private by default** | Callers' numbers and names stay out of the recorder database, and diagnostics and debug logs mask them, so you can share them safely. One recorder exclude keeps **Current caller** and the call events out too: see [Privacy](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Troubleshooting.md#privacy). |
| **AI attendant** | Optional, off by default: see below. |

## Quick start

1. **Check the phone system** is sending its call log over the network. On SL2100 these are the defaults: Program 35-01-01 *Output port* = LAN, and Program 10-20 *SMDR Output* port (4001 on Australian systems). [Details](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Setup.md).
2. **Install** from the Marketplace (Home Assistant 2026.11+) or HACS with the button above. [Other ways](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Installation.md).
3. **Add the integration** with the phone system's IP address and the SMDR port.
4. **Name your rooms** under **Configure**, one per line, like `103: Alex`, and add a phonebook, like `0491 570 006: Mum`.

Needs an NEC SL2100 or SV9100 on your network, and Home Assistant 2026.2.3 or newer (the oldest version the checks run against). The missed-call and caller announcement blueprints need Home Assistant 2026.7.0 or newer. Tested on an SL2100 (Australian, software 5.21); the SV9100 layout is read from sample lines. Please [tell us how it went](https://github.com/olliemaller/ha-nec-pbx/issues/new) on yours.

## AI attendant (optional)

If you run [nec-ai-attendant](https://github.com/olliemaller/nec-ai-attendant), a separate voice assistant that answers your calls, puts callers through and takes messages, enter its address and API token under **Configure**. An **AI attendant** device then shows:

- an **Answer outside calls** switch,
- **New messages**, with the latest messages as an attribute,
- **Last call**, with the caller and how it ended,
- **Call in progress** and **Average response time**,

plus the `nec_pbx.attendant_mark_message_done` and `nec_pbx.attendant_set_answering` actions, and blueprints that announce calls it puts through on each extension's speakers and notify your phone of new messages. It updates live over the engine's event websocket and checks every 30 seconds as well. The engine fires its own `nec_ai_attendant_call` event, so this integration doesn't repeat it.

If the engine's token changes, Home Assistant asks for the new one in a reauthentication notification. Nothing changes until you turn it on, and the phone system keeps working if the engine is off. [How to set it up](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/AI-attendant.md). See also the [dashboard](https://github.com/olliemaller/nec-ai-attendant-dashboard), the [write-up](https://github.com/olliemaller/nec-ai-attendant-writeup) of how it was built, and the [AI phone attendant page](https://maller.com.au/projects/ai-phone-attendant/) on maller.com.au.

## Help and contributing

- Something not working? See [Troubleshooting](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Troubleshooting.md), then [open an issue](https://github.com/olliemaller/ha-nec-pbx/issues/new) with your diagnostics attached.
- A call read wrongly? The diagnostics include the raw call-log line with numbers masked. That line is all that's needed to add your system's layout.
- Want to help? See [Contributing](https://github.com/olliemaller/ha-nec-pbx/blob/main/CONTRIBUTING.md) and [Development](https://github.com/olliemaller/ha-nec-pbx/blob/main/docs/Development.md).
- Found a security problem? See the [security policy](https://github.com/olliemaller/ha-nec-pbx/blob/main/SECURITY.md).

## Credits

Built on [aionecpbx](https://github.com/olliemaller/aionecpbx).

## Licence

[MIT](https://github.com/olliemaller/ha-nec-pbx/blob/main/LICENSE). See also [NOTICE](https://github.com/olliemaller/ha-nec-pbx/blob/main/NOTICE).
