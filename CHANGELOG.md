# Changelog

## 0.12.0

Released 24 December 2026.

Needs aionecpbx 0.3.1. With 0.3.0, a call just after midnight can raise the new clock warning when the phone system's clock is a few minutes ahead, and a do-not-disturb state that FreePBX refuses to give shows as off.

- Fixed: spaces typed around the phone system's or FreePBX's address were kept, so the connection could fail. They are now removed, and a FreePBX address already saved with spaces works.
- Fixed: **Reconfigure** and **Reauthenticate** reloaded the integration twice, so the phone system's only call log connection was opened, dropped and opened again. Newer Home Assistant versions also logged a warning about it.
- Privacy: the **Call history** calendar's `message` attribute (the last caller's name and number) was written to the recorder database. It no longer is. What's already recorded goes when the recorder purges it, or straight away with the `recorder.purge_entities` action on the calendar.
- Privacy: the stored calls (numbers and names included) stayed in Home Assistant's `.storage` folder after the integration was deleted. They are now deleted with it. Files left by phone systems you deleted earlier are named `nec_pbx.<id>.seen` and can be deleted by hand.
- Fixed: a call log connection that kept dropping never raised the **call log not connected** repair, or made it come and go. Time spent flapping now counts as an outage, and the repair clears once the connection has stayed up for a minute.
- Fixed: when the phone system's clock was wrong, calls looked old and sent no events or notifications, with nothing to say why. A **Repairs** warning now shows the time in the call log next to the real one. Calls in the day after a daylight saving change aren't checked.
- Fixed: one FreePBX call to one phone sent two ringing events, one when it came in and one when the phone rang, so automations could run twice. The first event now waits up to a second for the phone, and a call sends one `nec_pbx_ringing` and one ringing `nec_pbx_live_call` for each different extension it rings. Both have a new `first` field, `true` only on the call's first ringing event. The **Live call** entity has one ringing event per call, so callers are announced once. The **Ringing** sensor doesn't wait. If a phone rings within that second, no event carries the number the call came in on: an automation that filters `extension` on that number should use the phone's extension.
- Fixed: changing a name or number on the phonebook's to-do list wasn't picked up until an item was added, removed or ticked off, or the integration reloaded.
- Fixed: a call over midnight was missing from every total: it ended after the reset, but was dropped because it started before it. It now counts in the day, week and month it ended in. Its date in the call history is still the day it started.
- Fixed: `save_caller` for a number already in the typed phonebook. The old name stayed when the number was written as `+61 …`, and otherwise the number was listed twice, so the options could no longer be saved ("Every line needs a colon"). It now replaces the old line. If your phonebook lists a number twice, delete one of the lines.

## 0.11.1

Released 14 December 2026.

- Fixed: Home Assistant 2026.12 warned that the integration unpacks a `DeviceInfo`, which stops working in 2027.12. It now uses `as_dict()` where it exists.

## 0.11.0

Needs aionecpbx 0.3.0. Bug, privacy and security fixes from a code audit.

- Fixed: a call whose caller or extension name holds a column title, such as "PETROL STATION", was skipped as a header, with no event, count or history (aionecpbx 0.3.0).
- Fixed: a partly hidden number ("0412XXXXXX") took the name of the first phonebook entry with that prefix. It now only gets a name when the visible digits lead to exactly one.
- Fixed: a start time printed with seconds was read as the call's duration; a name such as "LOST DOGS HOME" marked an answered call as missed; a phonebook name with a comma ("Smith, Sam") was cut short.
- FreePBX: the connection is checked with a `Ping` every minute, so a FreePBX that disappears without closing the connection is noticed. The live-call entities go unavailable until it reconnects.
- FreePBX: calls made from FreePBX's own phones no longer show as ringing.
- FreePBX: the do-not-disturb switch also sets FreePBX's do-not-disturb hint, so phone lamps follow (needs write access to `call`). Turning it off now reports an error when FreePBX refuses.
- FreePBX: a rejected login is tried once more after a minute before asking you to log in again.
- FreePBX: new **Use TLS** option for Asterisk's manager over TLS.
- Privacy: callers' numbers and names are no longer written to the recorder database by the *last call* sensors, the call event entities and **Current caller**. The bus events no longer carry the raw call-log line. Debug logs mask numbers and names. See [Privacy](docs/Troubleshooting.md#privacy) for a recorder exclude that covers the rest.
- Privacy: diagnostics also mask names in call-log lines, and leave out the AI attendant address and addresses in error messages.
- **Current caller** has no value (unknown) when nobody is ringing, instead of the text `none`.
- A rejected AI attendant token now opens a reauthentication flow for the token instead of a Repairs issue. Home Assistant logs a warning when the attendant address uses `http://` and isn't on the local network.
- `save_caller` needs `config_entry_id` when more than one phone system is set up.
- Reauthentication stops cleanly if FreePBX was taken out of the options meanwhile.
- The integration is a hub, since it adds devices for extensions, lines and the attendant.
- Release workflow: read-only token by default and write only for the release job, no automatic deletion of releases, actions pinned to commits, Dependabot for actions and pip.

## 0.10.3

Released 7 December 2026. Needs aionecpbx 0.2.5. Security and reliability fixes.

- The FreePBX connection refuses values with line breaks in them, so a value can't add extra manager commands (aionecpbx 0.2.5).
- The message id is encoded in the AI attendant address when a message is marked done.
- Diagnostics no longer include extension names or the station names on call records.
- The AI attendant event listener logs an unexpected error and reconnects instead of stopping, and the refresh after each event runs as a tracked task.
- The seen call lines are saved before the integration finishes unloading.
- Docs and tests use made-up names and example addresses.

## 0.10.2

Released 30 November 2026.

- Fixed: **Answer outside calls** could flip back for a moment when it was switched while the attendant's status was being refreshed (a refresh that started before the switch carried the old value).

## 0.10.1

Released 30 November 2026.

- Examples in the setup screens and docs now use a made-up name (`103: Alex`) and a generic address (192.168.1.10).
- New logo and Home Assistant brand images. No behaviour changes.

## 0.10.0

Needs aionecpbx 0.2.3.

**New**

- **AI attendant add-on (optional, off by default).** If you run the separate [nec-ai-attendant](https://github.com/olliemaller/nec-ai-attendant) engine, enter its address and API token under **Configure**; the options check the engine answers (`GET /api/status`) before saving. An **AI attendant** device then has an **Answer outside calls** switch, **New messages** (with the latest messages as an attribute), **Last call** (caller, outcome and time), **Call in progress** and **Average response time** (over the last 7 days).
- It checks the engine every 30 seconds, and keeps the engine's event websocket open so a call starting or ending, or a new message, shows straight away. While the websocket is connected the check slows to every 5 minutes; if it drops, it reconnects after 5 seconds, then waits longer each time, up to 5 minutes.
- Actions `nec_pbx.attendant_mark_message_done` and `nec_pbx.attendant_set_answering`.
- Two blueprints: announce calls the attendant puts through on the speakers for each extension, and send a phone notification for each message it takes. Both use the `nec_ai_attendant_call` event, which the engine fires on the event bus itself; this integration doesn't fire it again.
- A Repairs issue if the engine rejects the API token, cleared by itself once it's fixed.
- The phone system and its call log carry on as normal if the engine is off; only the AI attendant entities are unavailable.

**Privacy**

- Diagnostics include the AI attendant's state with the API token redacted, and no callers or messages.
- The new messages and the attendant's last caller aren't written to the recorder database.

**Docs**

- A new [AI attendant](docs/AI-attendant.md) page, linking the engine, its [dashboard](https://github.com/olliemaller/nec-ai-attendant-dashboard) and the [write-up](https://github.com/olliemaller/nec-ai-attendant-writeup).

## 0.9.0

Needs aionecpbx 0.2.3.

**New**

- **Missed-call list.** Choose a to-do list under **Missed-call list** in the options, and each missed call adds an item such as "Call back 0491570156 (Alex) missed 3:42 pm at Reception". When someone calls that number back, the item is ticked off by itself. Calls with a hidden number are left off.
- **Missed calls today on each extension.** Each named extension's device has a "Missed calls today" sensor, reset at midnight like the other daily totals.
- **Do-not-disturb straight from FreePBX.** The switches now change the moment do-not-disturb is set anywhere else, such as \*76 on a phone, from FreePBX's `Custom:DND<extension>` hint (aionecpbx 0.2.3). Once FreePBX has sent one of these, the switches only check every 5 minutes as a fallback; until then they keep checking every 30 seconds, so a FreePBX with its do-not-disturb hints turned off still works.
- A do-not-disturb switch for an extension you've also named under **Extensions** is now on that extension's device, named "Do not disturb". Its entity ID doesn't change.

## 0.8.2

Released 24 November 2026. Needs aionecpbx 0.2.2.

**Fixed**

- Calls could be counted twice after the phone system replayed more than 400 stored calls. The integration now remembers 600 lines, more than the 500 the call history keeps.
- Reconfigure no longer opens a test connection when the address and port haven't changed, so it can't take the phone system's only SMDR connection from the running integration. It also updates the entry's unique ID to the new address, and stops if another entry already uses it.
- The FreePBX options no longer test the login again when nothing about FreePBX changed.
- Saving a caller, or changing only the phonebook, no longer reloads the whole integration.
- Live calls from FreePBX can no longer stay "ringing" for ever if FreePBX's hang-up was missed: they end after 10 minutes. The FreePBX connection also recovers from very long lines and failing callbacks instead of stopping (aionecpbx 0.2.2).
- A phone system that accepts the connection and drops it straight away is no longer reconnected to every 5 seconds (aionecpbx 0.2.2).

**Privacy**

- Unreadable call log lines are no longer written to the log at warning level with callers' numbers. The line is logged at debug level only, and is in the diagnostics with numbers masked.
- Diagnostics now also mask numbers written with spaces or hyphens, such as "0491 570 156".
- The "Last call log line" sensor is disabled by default.
- The options form no longer sends the FreePBX password back to the browser. Leave it empty to keep the saved one.
- The ringing and on-a-call sensors' `number` and `caller_name` attributes are no longer written to the recorder database.

**Improved**

- Logbook lines for missed calls, ringing and live call changes.
- Diagnostics include the FreePBX connection state.
- The announcement blueprint uses the event entity trigger for `ringing`, like the missed-call blueprint. Both blueprints need Home Assistant 2026.7.0 or newer.
- HACS installs the release zip, and the minimum Home Assistant version is now 2026.2.3, the oldest the checks run against.
- Documentation: FreePBX troubleshooting, the `aionecpbx` logger and the debug logging button, every call attribute, the outside lines and date order options, the `save_caller` fields, and contributing, security and code of conduct pages.

## 0.8.1

**Fixed**

- An answered call was reported as missed when a name on the call record contained a missed-call word, such as the caller ID name "BLOSTON" (LOST). Those words now only count as whole words (aionecpbx 0.2.1).

## 0.8.0

**New**

- If FreePBX stops accepting the manager login (a changed secret, say), Home Assistant now asks you to sign in again from a notification, instead of only logging it. Enter the new user and secret and the live call and do-not-disturb entities come back without a reload.

**Fixed**

- A do-not-disturb switch could raise an unexpected error if FreePBX was removed from the options while it was being changed; it now shows the normal "couldn't change do-not-disturb" message.

**Improved**

- Fully typed (mypy strict, checked in CI) and tested to at least 95% in every module, with CI failing below that.
- Ready for Home Assistant's probatio schemas while still working on older versions.
- Needs aionecpbx 0.2.0.

## 0.7.0

**Changed**

- The phone system and FreePBX clients moved into their own library, [aionecpbx](https://github.com/olliemaller/aionecpbx) on PyPI, so other projects can use them. Home Assistant installs it for you; nothing changes in how the integration works.

## 0.6.1

**Fixed**

- Extension and line devices now name the phone system as their parent by device id. Home Assistant 2026.10 deprecated the old way, which logged a warning and stops working in 2027.8.

**Improved**

- An extension or line taken out of the options can now be deleted from its device page.
- Error messages from actions are translatable, and entity icons come from `icons.json`.
- Manifest category (`messaging_notifications.email_sms_calls`), brand images trimmed to Home Assistant's rules, and a `quality_scale.yaml` self-assessment.
- Docs: removing the integration, and known limitations.
- Tests run on the latest Home Assistant as well.

## 0.6.0

**New**

- **Phonebook from a Home Assistant to-do list.** Pick a to-do list under **Configure** and its items become phonebook entries: a name with the number in the description, or "Alex 0491 570 156" as the item. Add or change contacts from the Home Assistant app's To-do lists and calls pick up the names straight away. The phonebook in the options still works and wins for the same number.
- **New action `nec_pbx.save_caller`:** saves a name and number to the phonebook list (or the options' phonebook). Leave the number empty to save the last incoming caller, for example from a notification button.

## 0.5.0

**New**

- **A device for every extension and line.** Each extension you name (like `103: Alex`) is now its own device under the phone system, with **Last call**, **Calls today**, **Talk time today** and its own **Call** event entity. Name your outside lines in the options too (`001: Main line`) and each gets **Last call** and **Calls today**. Existing entity IDs don't change.
- **Weekly and monthly totals:** calls, missed calls and talk time this week (from Monday) and this month, plus **Longest call today** and **Unknown callers today** (incoming numbers not in the phonebook).
- **Call history calendar:** every call on a calendar, the last 500 kept across restarts.
- **Live calls from FreePBX (optional):** with FreePBX's manager interface set up in the options, you get **Ringing**, **On a call**, **Current caller** and a **Live call** event (ringing, answered, ended) while calls happen, not just when they end. Also the `nec_pbx_ringing` and `nec_pbx_live_call` events, and **Do not disturb** switches for the FreePBX extensions you list. The options check the login before saving, and a wrong password stops retries so FreePBX doesn't block Home Assistant.
- **New blueprint: announce who's calling** on your speakers while the phone rings, with quiet hours.

## 0.4.0

**Fixed**

- **Calls were counted twice after a reconnect or restart.** The phone system prints its stored calls again whenever Home Assistant connects, and those were added to *Calls today*, *Missed calls today* and *Talk time today* a second time. They could also move *Last call* back to an older call and repeat calls in the recent list. Calls are now remembered (and the list is saved across restarts), so a call is only ever counted and announced once.
- **SV9100-style call types weren't recognised.** In the `PIN` / `POT` layout, incoming calls (`PIN`, `IVIN`) were read as outgoing, so missed-call alerts couldn't fire. `PIN`, `IVIN`, `PTRS` (transferred, marked `transferred`), `POT` and `POTA` are now read correctly.
- **Month/day dates were read as day/month.** A call on 5 November printed as `11/05` was read as 11 May, so it looked old and fired no event. Dates are now read in whichever order gives a date that isn't in the future, or in the order you pick under **Configure** (*Date order in the call log*).
- **A dead connection wasn't noticed.** If the phone system rebooted or the network dropped without closing the connection, the integration could stay "connected" and log nothing. TCP keepalive now notices within about 90 seconds and reconnects.

**New**

- The *Last call log line* diagnostic sensor lists **extensions seen in calls that have no name yet**, and how many repeated lines were skipped. Both are in the diagnostics too.

## 0.3.1

- The phonebook example in the options, the docs and the tests now use fictional numbers from the range set aside for that (0491 570 xxx) and made-up names.

## 0.3.0

- New **Talk time today** sensor: minutes spent on answered calls since midnight, with long-term statistics.
- Every call now gets a readable **logbook** line under the phone system's name, like *missed call from Sam (0491570157) to Family, rang 21 s*.
- A **Repairs** warning appears if the call log has been unreachable for 10 minutes, with the last error. It clears itself when the connection comes back.
- Less database churn: the recent-calls list and the connection counters change with every call, so they're no longer written to the recorder.
- Releases are published automatically when the version changes, and 0.1.0 and 0.1.1 now have releases too.

## 0.2.0

- New **Call** event entity. Every finished call fires one event, typed `incoming`, `missed`, `outgoing`, `internal` or `other`, so you can pick them in the automation editor instead of typing event names. Each event carries the number, caller name, room, duration, ring time and line.
- New blueprint: **missed call notification** to a phone with the Home Assistant app.
- The phone system replays calls it stored while Home Assistant was offline. Those now fill in the history and last-call sensors without firing events or notifications again, and only calls from today count towards "calls today". Found on a real SL2100.
- Releases are now built by GitHub when a version is tagged, with `nec_pbx.zip` attached.
- Issue forms for bugs, calls read wrongly and feature requests, and a pull request template.
- Setup guide lists the exact phone system settings of a tested SL2100.

## 0.1.1

- New black-and-white icon and logo, shown in Home Assistant's integration list (Home Assistant 2026.3 and later read them from the integration's `brand` folder).
- New README and full documentation in `docs/`: installation, setup on the phone system, every entity, automation examples and troubleshooting.
- Checks updated to the current GitHub actions.

## 0.1.0

First release.

- Connects to the SMDR (call log) port of an NEC SL2100 / SV9100 and reconnects by itself.
- Sensors: last call, last missed call, calls today, missed calls today, recent calls, a last-call sensor per extension, connection status and the last raw call-log line.
- Events: `nec_pbx_call` for every call and `nec_pbx_missed_call` for unanswered incoming calls.
- Names on calls from a phonebook you enter in the options.
- Diagnostics with phone numbers masked.
