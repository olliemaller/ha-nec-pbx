"""Config flow for NEC PBX."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aionecpbx.ami import DEFAULT_AMI_PORT, AmiAuthError, async_test_login
from aionecpbx.client import async_probe
from aionecpbx.smdr import DATE_AUTO, DATE_ORDERS, parse_mapping
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.ssl import get_default_context

try:  # Home Assistant 2026.10 moved its schemas to probatio.
    import probatio as vol
except ImportError:  # pragma: no cover - older Home Assistant
    import voluptuous as vol  # type: ignore[no-redef]

from .attendant import AttendantApi, AttendantAuthError, AttendantError, normalise_url, valid_url
from .const import (
    CONF_AMI_HOST,
    CONF_AMI_PORT,
    CONF_AMI_SECRET,
    CONF_AMI_TLS,
    CONF_AMI_USER,
    CONF_ATTENDANT_TOKEN,
    CONF_ATTENDANT_URL,
    CONF_DATE_ORDER,
    CONF_DND_EXTENSIONS,
    CONF_EXTENSIONS,
    CONF_LINES,
    CONF_MISSED_TODO,
    CONF_PHONEBOOK,
    CONF_PHONEBOOK_TODO,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DOMAIN,
    REAUTH_ATTENDANT,
)

_TEXTAREA = selector.TextSelector(selector.TextSelectorConfig(multiline=True))
_PASSWORD = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
_URL = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.URL))
_DATE_ORDER = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=list(DATE_ORDERS),
        translation_key=CONF_DATE_ORDER,
        mode=selector.SelectSelectorMode.DROPDOWN,
    )
)


def _ami_ssl(options: Mapping[str, Any]) -> Any:
    """Home Assistant's verifying TLS context when the manager uses TLS."""
    return get_default_context() if options.get(CONF_AMI_TLS) else None


def _user_schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Optional(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME)): str,
        }
    )


class NecPbxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle setup of an NEC PBX."""

    VERSION = 1

    async def _test(self, user_input: dict[str, Any]) -> str | None:
        """Probe the SMDR port. The phone system has only one SMDR slot, so this
        is never done against a port a running entry already holds."""
        try:
            await async_probe(user_input[CONF_HOST], user_input[CONF_PORT])
        except (OSError, TimeoutError):
            return "cannot_connect"
        return None

    def _save_and_abort(self, entry: ConfigEntry, reason: str, **changes: Any) -> ConfigFlowResult:
        """Save the changes with one reload. The entry's update listener reloads it on
        a change; reload here only when nothing changed or it isn't running."""
        changed = self.hass.config_entries.async_update_entry(entry, **changes)
        if not changed or not entry.update_listeners:
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason=reason)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the PBX address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            await self.async_set_unique_id(f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}")
            self._abort_if_unique_id_configured()
            if (error := await self._test(user_input)) is None:
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME) or DEFAULT_NAME,
                    data={CONF_HOST: user_input[CONF_HOST], CONF_PORT: user_input[CONF_PORT]},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user", data_schema=_user_schema(user_input or {}), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or port."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = {**user_input, CONF_HOST: user_input[CONF_HOST].strip()}
            host, port = user_input[CONF_HOST], user_input[CONF_PORT]
            unique_id = f"{host}:{port}"
            other = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
            if other is not None and other.entry_id != entry.entry_id:
                return self.async_abort(reason="already_configured")
            # Unchanged: the running entry holds the port, so a probe would only
            # fail or take the phone system's single SMDR slot from it.
            unchanged = (host, port) == (entry.data[CONF_HOST].strip(), entry.data[CONF_PORT])
            if unchanged or (error := await self._test(user_input)) is None:
                return self._save_and_abort(
                    entry,
                    "reconfigure_successful",
                    unique_id=unique_id,
                    data={CONF_HOST: host, CONF_PORT: port},
                )
            errors["base"] = error
        defaults = user_input or {**entry.data, CONF_NAME: entry.title}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=defaults[CONF_HOST]): str,
                    vol.Required(CONF_PORT, default=defaults[CONF_PORT]): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=65535)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """FreePBX rejected the manager login, or the AI attendant its token."""
        if entry_data.get(REAUTH_ATTENDANT):
            return await self.async_step_reauth_attendant()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_attendant(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the AI attendant's API token again."""
        entry = self._get_reauth_entry()
        options = entry.options
        if not (url := options.get(CONF_ATTENDANT_URL)):
            return self.async_abort(reason="attendant_not_configured")
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_ATTENDANT_TOKEN]
            api = AttendantApi(async_get_clientsession(self.hass), url, token)
            try:
                await api.status()
            except AttendantAuthError:
                errors["base"] = "attendant_auth"
            except AttendantError:
                errors["base"] = "attendant_cannot_connect"
            else:
                return self._save_and_abort(
                    entry, "reauth_successful", options={**options, CONF_ATTENDANT_TOKEN: token}
                )
        return self.async_show_form(
            step_id="reauth_attendant",
            data_schema=vol.Schema({vol.Required(CONF_ATTENDANT_TOKEN): _PASSWORD}),
            description_placeholders={"url": url},
            errors=errors,
        )

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the FreePBX manager user and password again."""
        entry = self._get_reauth_entry()
        options = entry.options
        if not options.get(CONF_AMI_HOST):  # FreePBX was turned off meanwhile
            return self.async_abort(reason="ami_not_configured")
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await async_test_login(
                    options[CONF_AMI_HOST].strip(),
                    int(options.get(CONF_AMI_PORT) or DEFAULT_AMI_PORT),
                    user_input[CONF_AMI_USER],
                    user_input[CONF_AMI_SECRET],
                    ssl=_ami_ssl(options),
                )
            except AmiAuthError:
                errors["base"] = "ami_auth"
            except (OSError, TimeoutError, ConnectionError):
                errors["base"] = "ami_cannot_connect"
            else:
                return self._save_and_abort(
                    entry, "reauth_successful", options={**options, **user_input}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_AMI_USER, default=options.get(CONF_AMI_USER, "")): str,
                    vol.Required(CONF_AMI_SECRET): _PASSWORD,
                }
            ),
            description_placeholders={"host": options.get(CONF_AMI_HOST, "")},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return NecPbxOptionsFlow()


class NecPbxOptionsFlow(OptionsFlow):
    """Room names, the phonebook, FreePBX and the AI attendant."""

    async def _check_attendant(self, user_input: dict[str, Any], errors: dict[str, str]) -> None:
        """Ask the engine for its status when its address or token changed."""
        saved = self.config_entry.options
        url = user_input[CONF_ATTENDANT_URL]
        if not valid_url(url):
            errors[CONF_ATTENDANT_URL] = "attendant_bad_url"
            return
        token = user_input.get(CONF_ATTENDANT_TOKEN, "")
        if url == saved.get(CONF_ATTENDANT_URL) and token == saved.get(CONF_ATTENDANT_TOKEN, ""):
            return  # the running entry already talks to it like this
        api = AttendantApi(async_get_clientsession(self.hass), url, token)
        try:
            await api.status()
        except AttendantAuthError:
            errors[CONF_ATTENDANT_TOKEN] = "attendant_auth"
        except AttendantError:
            errors[CONF_ATTENDANT_URL] = "attendant_cannot_connect"

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        saved = self.config_entry.options
        if user_input is not None:
            if CONF_AMI_HOST in user_input:
                user_input = {**user_input, CONF_AMI_HOST: user_input[CONF_AMI_HOST].strip()}
            # The password is never sent to the browser; left blank, the saved one stays.
            if not user_input.get(CONF_AMI_SECRET) and saved.get(CONF_AMI_SECRET):
                user_input = {**user_input, CONF_AMI_SECRET: saved[CONF_AMI_SECRET]}
            # The AI attendant is off without an address; its token goes with it.
            if url := normalise_url(user_input.get(CONF_ATTENDANT_URL) or ""):
                user_input = {**user_input, CONF_ATTENDANT_URL: url}
                if not user_input.get(CONF_ATTENDANT_TOKEN) and saved.get(CONF_ATTENDANT_TOKEN):
                    user_input[CONF_ATTENDANT_TOKEN] = saved[CONF_ATTENDANT_TOKEN]
            else:
                user_input = {
                    k: v
                    for k, v in user_input.items()
                    if k not in (CONF_ATTENDANT_URL, CONF_ATTENDANT_TOKEN)
                }
            for key in (CONF_EXTENSIONS, CONF_PHONEBOOK, CONF_LINES):
                text = user_input.get(key, "")
                lines = [line for line in text.splitlines() if line.strip()]
                if len(parse_mapping(text)) != len(lines):
                    errors[key] = "bad_mapping"
            # The running entry is already logged in with unchanged settings: no need to test.
            ami_keys = (CONF_AMI_HOST, CONF_AMI_PORT, CONF_AMI_USER, CONF_AMI_SECRET)
            unchanged = all(user_input.get(key) == saved.get(key) for key in ami_keys) and bool(
                user_input.get(CONF_AMI_TLS)
            ) == bool(saved.get(CONF_AMI_TLS))
            if not errors and not unchanged and (host := user_input.get(CONF_AMI_HOST)):
                try:
                    await async_test_login(
                        host,
                        int(user_input.get(CONF_AMI_PORT) or DEFAULT_AMI_PORT),
                        user_input.get(CONF_AMI_USER, ""),
                        user_input.get(CONF_AMI_SECRET, ""),
                        ssl=_ami_ssl(user_input),
                    )
                except AmiAuthError:
                    errors[CONF_AMI_USER] = "ami_auth"
                except (OSError, TimeoutError, ConnectionError):
                    errors[CONF_AMI_HOST] = "ami_cannot_connect"
            if not errors and user_input.get(CONF_ATTENDANT_URL):
                await self._check_attendant(user_input, errors)
            if not errors:
                return self.async_create_entry(data=user_input)
        current = user_input or saved
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_EXTENSIONS,
                        description={"suggested_value": current.get(CONF_EXTENSIONS, "")},
                    ): _TEXTAREA,
                    vol.Optional(
                        CONF_PHONEBOOK,
                        description={"suggested_value": current.get(CONF_PHONEBOOK, "")},
                    ): _TEXTAREA,
                    vol.Optional(
                        CONF_PHONEBOOK_TODO,
                        description={"suggested_value": current.get(CONF_PHONEBOOK_TODO)},
                    ): selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
                    vol.Optional(
                        CONF_MISSED_TODO,
                        description={"suggested_value": current.get(CONF_MISSED_TODO)},
                    ): selector.EntitySelector(selector.EntitySelectorConfig(domain="todo")),
                    vol.Optional(
                        CONF_LINES,
                        description={"suggested_value": current.get(CONF_LINES, "")},
                    ): _TEXTAREA,
                    vol.Required(
                        CONF_DATE_ORDER, default=current.get(CONF_DATE_ORDER, DATE_AUTO)
                    ): _DATE_ORDER,
                    vol.Optional(
                        CONF_AMI_HOST,
                        description={"suggested_value": current.get(CONF_AMI_HOST, "")},
                    ): str,
                    vol.Optional(
                        CONF_AMI_PORT, default=current.get(CONF_AMI_PORT, DEFAULT_AMI_PORT)
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                    vol.Optional(
                        CONF_AMI_USER,
                        description={"suggested_value": current.get(CONF_AMI_USER, "")},
                    ): str,
                    vol.Optional(CONF_AMI_SECRET): _PASSWORD,
                    vol.Optional(CONF_AMI_TLS, default=current.get(CONF_AMI_TLS, False)): bool,
                    vol.Optional(
                        CONF_DND_EXTENSIONS,
                        description={"suggested_value": current.get(CONF_DND_EXTENSIONS, "")},
                    ): str,
                    vol.Optional(
                        CONF_ATTENDANT_URL,
                        description={"suggested_value": current.get(CONF_ATTENDANT_URL, "")},
                    ): _URL,
                    vol.Optional(CONF_ATTENDANT_TOKEN): _PASSWORD,
                }
            ),
            errors=errors,
        )
