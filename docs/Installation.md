# Installation

## Marketplace (Home Assistant 2026.11 and later) or HACS

1. Open **Settings → Marketplace** (HACS on older versions).
2. Select **Add from link** and enter `olliemaller/ha-nec-pbx`. In HACS, open the menu (⋮), choose **Custom repositories**, and add `https://github.com/olliemaller/ha-nec-pbx` with the type **Integration**.
3. Find **NEC PBX**, install it, and restart Home Assistant.

Or use this button:

[![Open in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=olliemaller&repository=ha-nec-pbx&category=integration)

## Manual

1. Download the latest release, or the repository as a zip.
2. Copy `custom_components/nec_pbx` into your Home Assistant `config/custom_components/` folder, so you end up with `config/custom_components/nec_pbx/manifest.json`.
3. Restart Home Assistant.

## Removing it

1. **Settings → Devices & services → NEC PBX**, open the menu (⋮) on the phone system and choose **Delete**.
2. If you installed it through the Marketplace or HACS, remove it there too, and restart Home Assistant.
3. Nothing changes on the phone system. If you turned SMDR on just for this, you can turn Program 35-01-01 back off.

## Next

[Set it up](Setup.md).
