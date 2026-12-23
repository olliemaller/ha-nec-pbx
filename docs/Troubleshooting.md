# Troubleshooting

## "Could not connect" when adding it

- Check the IP address: Program 10-12 on the phone system.
- Check the port: Program 10-20, type 5 *SMDR Output*. A changed port needs a system reset before it works.
- Check Program 35-01-01 is **LAN**.
- Only one program can hold the SMDR port. Close any other call logger, or PC software that reads SMDR.

## Connected, but no calls appear

- Make a call and hang up: a record is only written when the call ends.
- Turn on **Print incoming calls** (Program 35-02-08).
- Check SMDR printout is on for the extensions (15-01-03) and the line (14-01-06).
- Look at the **Last call log line** sensor. If it changes when a call ends, the phone system is sending; see the next section.

## Calls appear, but no events or notifications

Only calls that ended in the last 15 minutes send events, so stored calls aren't announced again after a reconnect. If the phone system's clock is wrong, every call looks old. A **Repairs** warning says so; set the clock and daylight saving on the phone system, or the date order in the options.

## Calls are read wrongly

SMDR layouts change with the 35-01 and 35-02 settings. The parser reads the line in pieces rather than fixed columns, so most layouts work, but not every one has been seen.

Download the diagnostics (**Settings → Devices & services → NEC PBX → ⋮ → Download diagnostics**). Numbers are masked to their first four digits. Then [open an issue](https://github.com/olliemaller/ha-nec-pbx/issues/new) with the file, or with the `last_raw_line` from it.

## The connection keeps dropping

The integration reconnects by itself, waiting a little longer each time (5 seconds up to 5 minutes). The **Call log connection** sensor's `last_error` attribute says why it dropped.

## Known limitations

- Calls appear when they **end**. SMDR only writes a record then, so ringing and answered-but-ongoing calls are only seen live with FreePBX (Setup, step 4).
- Only one program can hold the SMDR port, so this can't run alongside other call-logging software.
- Calls made while Home Assistant was offline are only read if the phone system buffered them. SL2100s do, for a while; older lines may be lost.
- The phone system can't be controlled through SMDR. Do-not-disturb switches need FreePBX.
- Tested on an SL2100 (Australian, software 5.21) with the General Overseas SMDR format. The SV9100's `PIN` / `POT` layout is read from sample lines but hasn't been tested on a real SV9100. Other NEC systems and formats may parse differently.
- With FreePBX, a call whose hang-up FreePBX never reported stops showing as ringing after 10 minutes.

## FreePBX: live calls don't work

- **"FreePBX rejected that manager user or password"**: check the manager name and secret under **Settings > Asterisk Manager Users** in FreePBX, and that you pressed **Apply Config** after saving. After a rejected login the integration tries once more a minute later (FreePBX may have been reloading), then stops trying, so it can't get the user locked out, and shows a **Reauthenticate** notification. Enter the right details there.
- **"Couldn't reach the FreePBX manager"**: the manager user's **Permit** must include Home Assistant's address, for example `192.168.1.50/255.255.255.255`, and **Deny** must not cover it. Also check port 5038 isn't blocked by the FreePBX firewall (**Connectivity > Firewall**: add Home Assistant as a trusted host).
- **Logged in, but nothing rings**: the manager user needs **Read** access to `call` and `system`. Do-not-disturb switches also need **Write** access to `system`. **Write** access to `call` is optional: with it, turning do-not-disturb on or off from Home Assistant also updates the lamps on the phones.
- **Calls made from a FreePBX phone** don't show as ringing: a phone's own channel (PJSIP, SIP or IAX2) in FreePBX's `from-internal` context is a phone dialling, not a call coming in. A transfer or ring group ringing a phone still shows as ringing.
- **The FreePBX connection drops after a minute or two**: the integration sends a `Ping` every 60 seconds and reconnects when FreePBX doesn't answer within 10 seconds. Meanwhile the live-call entities are unavailable.
- **TLS**: turn on **Use TLS** in the options and set the port to Asterisk's TLS manager port (usually 5039, enabled in FreePBX's Advanced Settings). Home Assistant must trust the certificate.
- The **FreePBX connection** sensor's `last_error` attribute says why it last failed.

## AI attendant

See [AI attendant: troubleshooting](AI-attendant.md#troubleshooting).

## Debug logging

The quickest way: **Settings > Devices & services > NEC PBX > ⋮ > Enable debug logging**. Reproduce the problem, then choose **Disable debug logging**, and your browser downloads the log.

Or in `configuration.yaml`, which also covers the library that talks to the phone system and FreePBX:

```yaml
logger:
  logs:
    custom_components.nec_pbx: debug
    aionecpbx: debug
```

Every line from the phone system is then written to the Home Assistant log, masked: digits after the first four become `x` and names become asterisks, with the spacing kept. FreePBX errors and other messages can still hold addresses, so read the log before you share it.

## Privacy

- Callers' numbers and names aren't written to the recorder database as attributes: the *last call* sensors, the event entities, the **Call history** calendar, **Ringing**, **Current caller** and the recent-calls list all leave them out.
- The **Current caller** sensor's state is the caller's name or number, so it is recorded. The bus events `nec_pbx_call`, `nec_pbx_missed_call`, `nec_pbx_ringing` and `nec_pbx_live_call` carry the number and name too (but not the raw line). To keep all of them out of the database:

  ```yaml
  recorder:
    exclude:
      entity_globs:
        - sensor.*_current_caller
      event_types:
        - nec_pbx_call
        - nec_pbx_missed_call
        - nec_pbx_ringing
        - nec_pbx_live_call
  ```

- The **Last call log line** sensor (off by default) holds the raw line, numbers and names included.
- Diagnostics mask numbers and names in the call-log lines, and leave out the FreePBX password, the AI attendant's token and address, and addresses in error messages.
- The last 500 calls are kept in Home Assistant's `.storage` folder for the call history. Deleting the integration deletes them.

## First setup and the stored call log

When you add the integration, it checks the SMDR port by connecting and closing straight away. If the phone system sends its stored calls to every new connection, the ones sent during that check aren't kept. Only the first setup does this; reconnecting and reconfiguring with the same address don't.
