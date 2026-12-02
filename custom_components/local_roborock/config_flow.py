"""Config flow for Local Roborock S6 integration."""

from typing import Any

try:
    import voluptuous as vol
except ImportError:

    class _VolMarker:
        def __init__(self, schema_key: Any, default: Any = None) -> None:
            self.schema = schema_key
            self.default = default

    class _VolStub:
        @staticmethod
        def Required(key: Any, default: Any = None) -> _VolMarker:
            return _VolMarker(key, default)

        @staticmethod
        def Optional(key: Any, default: Any = None) -> _VolMarker:
            return _VolMarker(key, default)

        @staticmethod
        def Schema(mapping: dict[Any, Any]) -> dict[Any, Any]:
            return mapping

        @staticmethod
        def All(*validators: Any) -> Any:
            return validators[0] if validators else str

        @staticmethod
        def Coerce(typ: Any) -> Any:
            return typ

        @staticmethod
        def Range(min: Any = None, max: Any = None) -> Any:
            return lambda v: v

    vol = _VolStub()  # type: ignore[assignment]

from .client import RoborockCommandError, RoborockCommunicationError, RoborockLocalClient
from .const import (
    CONF_ENABLE_TILE_HOOK,
    CONF_HOST,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_XIAOMI_COUNTRY,
    CONF_XIAOMI_SERVICE_TOKEN,
    CONF_XIAOMI_SSECURITY,
    CONF_XIAOMI_USER_ID,
    DEFAULT_ENABLE_TILE_HOOK,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .protocol import MiioProtocolError, validate_token

try:
    from homeassistant import config_entries
    from homeassistant.data_entry_flow import FlowResult
except ImportError:

    class _StubConfigEntries:
        class ConfigFlow:
            def __init_subclass__(cls, **kwargs: Any) -> None:
                super().__init_subclass__()

        class OptionsFlow:
            def __init_subclass__(cls, **kwargs: Any) -> None:
                super().__init_subclass__()

    config_entries = _StubConfigEntries()  # type: ignore[assignment]
    FlowResult = dict[str, Any]  # type: ignore[misc]


async def async_validate_connection(host: str, token: str) -> dict[str, str]:
    """Validate local UDP connection to Roborock S6 and return metadata."""
    validate_token(token)
    client = RoborockLocalClient(ip=host.strip(), token=token.strip(), timeout=5.0, retries=2)
    hello = await client.handshake()
    info = await client.get_device_info()
    return {
        "title": f"{DEFAULT_NAME} ({host.strip()})",
        "unique_id": f"{hello.device_id}",
        "model": info.model,
        "fw_ver": info.fw_ver,
    }


class LocalRoborockConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Local Roborock S6."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial setup step in Home Assistant UI."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = str(user_input.get(CONF_HOST, "")).strip()
            token = str(user_input.get(CONF_TOKEN, "")).strip()
            try:
                meta = await async_validate_connection(host, token)
            except ValueError:
                errors["base"] = "invalid_token"
            except (RoborockCommunicationError, MiioProtocolError, RoborockCommandError):
                errors["base"] = "cannot_connect"
            except Exception:
                errors["base"] = "unknown"
            else:
                if hasattr(self, "async_set_unique_id"):
                    await self.async_set_unique_id(meta["unique_id"])
                    self._abort_if_unique_id_configured()
                return self.async_create_entry(title=meta["title"], data=user_input)

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default="192.168.1.110"): str,
                vol.Required(CONF_TOKEN): str,
                vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): int,
                vol.Optional(CONF_XIAOMI_COUNTRY, default="de"): str,
                vol.Optional(CONF_XIAOMI_USER_ID, default=""): str,
                vol.Optional(CONF_XIAOMI_SERVICE_TOKEN, default=""): str,
                vol.Optional(CONF_XIAOMI_SSECURITY, default=""): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    def async_get_options_flow(config_entry: Any) -> "LocalRoborockOptionsFlow":
        """Return the Options Flow handler for editing integration settings."""
        return LocalRoborockOptionsFlow(config_entry)


class LocalRoborockOptionsFlow(config_entries.OptionsFlow):
    """Handle Options Flow for Local Roborock S6."""

    def __init__(self, config_entry: Any) -> None:
        self._entry = config_entry

    @property
    def _effective_entry(self) -> Any:
        if getattr(self, "hass", None) is not None:
            try:
                return self.config_entry
            except Exception:
                pass
        return self._entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage polling interval, tile hook toggle, and Xiaomi Cloud FDS keys."""
        entry = self._effective_entry
        merged = {
            **(getattr(entry, "data", {}) or {}),
            **(getattr(entry, "options", {}) or {}),
        }

        if user_input is not None:
            cleaned = {
                CONF_SCAN_INTERVAL: max(
                    5, min(300, int(user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)))
                ),
                CONF_ENABLE_TILE_HOOK: bool(
                    user_input.get(CONF_ENABLE_TILE_HOOK, DEFAULT_ENABLE_TILE_HOOK)
                ),
                CONF_XIAOMI_COUNTRY: (
                    str(user_input.get(CONF_XIAOMI_COUNTRY, "de")).strip() or "de"
                ),
                CONF_XIAOMI_USER_ID: str(user_input.get(CONF_XIAOMI_USER_ID, "")).strip(),
                CONF_XIAOMI_SERVICE_TOKEN: str(
                    user_input.get(CONF_XIAOMI_SERVICE_TOKEN, "")
                ).strip(),
                CONF_XIAOMI_SSECURITY: str(user_input.get(CONF_XIAOMI_SSECURITY, "")).strip(),
            }
            return self.async_create_entry(title="", data=cleaned)

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=int(merged.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=300)),
                vol.Optional(
                    CONF_ENABLE_TILE_HOOK,
                    default=bool(merged.get(CONF_ENABLE_TILE_HOOK, DEFAULT_ENABLE_TILE_HOOK)),
                ): bool,
                vol.Optional(
                    CONF_XIAOMI_COUNTRY,
                    default=str(merged.get(CONF_XIAOMI_COUNTRY, "de") or "de"),
                ): str,
                vol.Optional(
                    CONF_XIAOMI_USER_ID,
                    default=str(merged.get(CONF_XIAOMI_USER_ID, "")),
                ): str,
                vol.Optional(
                    CONF_XIAOMI_SERVICE_TOKEN,
                    default=str(merged.get(CONF_XIAOMI_SERVICE_TOKEN, "")),
                ): str,
                vol.Optional(
                    CONF_XIAOMI_SSECURITY,
                    default=str(merged.get(CONF_XIAOMI_SSECURITY, "")),
                ): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
