"""LocalRoborock - Native local Home Assistant Custom Component for Roborock S6."""

import asyncio
import logging
from pathlib import Path
from typing import Any

from .client import RoborockLocalClient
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
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    FRONTEND_STATIC_URL,
)
from .coordinator import LocalRoborockRuntime, create_ha_coordinator
from .http import LocalRoborockMapView, LocalRoborockStateView
from .map_editor import MapRestrictionEditor
from .map_fetcher import XiaomiCloudSession
from .models import ZoneCoordinates
from .preset_store import CleaningPreset

_LOGGER = logging.getLogger(__name__)

__version__ = "0.3.0"

PLATFORMS: list[str] = [
    "vacuum",
    "sensor",
    "binary_sensor",
    "select",
    "switch",
    "number",
    "button",
    "image",
]


async def _async_update_listener(hass: Any, entry: Any) -> None:
    """Reload integration config entry when Options Flow settings are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup_entry(hass: Any, entry: Any) -> bool:
    """Set up Local Roborock S6 from a Home Assistant config entry."""
    cfg = {**entry.data, **(getattr(entry, "options", None) or {})}
    host = str(cfg[CONF_HOST]).strip()
    token = str(cfg[CONF_TOKEN]).strip()
    scan_interval = int(cfg.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    enable_tile_hook = bool(cfg.get(CONF_ENABLE_TILE_HOOK, DEFAULT_ENABLE_TILE_HOOK))

    user_id = str(cfg.get(CONF_XIAOMI_USER_ID, "")).strip()
    service_token = str(cfg.get(CONF_XIAOMI_SERVICE_TOKEN, "")).strip()
    ssecurity = str(cfg.get(CONF_XIAOMI_SSECURITY, "")).strip()
    country = str(cfg.get(CONF_XIAOMI_COUNTRY, "de")).strip() or "de"

    cloud_session = (
        XiaomiCloudSession(
            user_id=user_id,
            service_token=service_token,
            ssecurity=ssecurity,
            country=country,
        )
        if (user_id and service_token and ssecurity)
        else None
    )

    client = RoborockLocalClient(ip=host, token=token)
    storage_dir = Path(hass.config.path(".storage")) / DOMAIN
    runtime = LocalRoborockRuntime(
        client=client,
        storage_dir=storage_dir,
        cloud_session=cloud_session,
        enable_tile_hook=enable_tile_hook,
    )
    await runtime.async_initialize()

    coordinator = create_ha_coordinator(hass, runtime, scan_interval_sec=scan_interval)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await _async_cleanup_legacy_room_button_entities(hass, entry.entry_id)
    if hasattr(hass, "async_add_executor_job") and hasattr(hass, "config"):
        await hass.async_add_executor_job(
            _cleanup_legacy_www_files,
            Path(hass.config.path("www")),
        )
    await _async_register_http_and_frontend(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if hasattr(entry, "async_on_unload") and hasattr(entry, "add_update_listener"):
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    _register_domain_services(hass)
    return True


def _cleanup_legacy_www_files(www_dir: Path) -> None:
    """Remove legacy unauthenticated files from `/config/www` if present."""
    for filename in ("local_roborock_map.html", "local_roborock_hook.js"):
        try:
            (www_dir / filename).unlink(missing_ok=True)
        except OSError as err:
            _LOGGER.debug("Could not remove legacy %s/%s: %s", www_dir, filename, err)


async def _async_register_http_and_frontend(hass: Any) -> None:
    """Register authenticated map view, package static assets, and scoped frontend hook."""
    flag_key = f"{DOMAIN}_frontend_registered"
    if hass.data.get(flag_key):
        return

    frontend_dir = Path(__file__).parent / "frontend"
    http = getattr(hass, "http", None)
    if http is not None:
        http.register_view(LocalRoborockMapView())
        http.register_view(LocalRoborockStateView())
        if hasattr(http, "async_register_static_paths"):
            try:
                from homeassistant.components.http import StaticPathConfig

                await http.async_register_static_paths(
                    [
                        StaticPathConfig(
                            url_path=FRONTEND_STATIC_URL,
                            path=str(frontend_dir),
                            cache_headers=False,
                        )
                    ]
                )
            except ImportError:
                if hasattr(http, "register_static_path"):
                    http.register_static_path(FRONTEND_STATIC_URL, str(frontend_dir), False)
        elif hasattr(http, "register_static_path"):
            http.register_static_path(FRONTEND_STATIC_URL, str(frontend_dir), False)

    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, f"{FRONTEND_STATIC_URL}/local_roborock_hook.js?v={__version__}")
        add_extra_js_url(hass, f"{FRONTEND_STATIC_URL}/local_roborock_map_card.js?v={__version__}")
    except Exception:
        pass

    hass.data[flag_key] = True


async def _async_cleanup_legacy_room_button_entities(hass: Any, entry_id: str) -> None:
    """Remove legacy per-room button entities from Home Assistant's entity registry."""
    try:
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        entries = er.async_entries_for_config_entry(ent_reg, entry_id)
        for reg_entry in list(entries):
            if "_button_clean_f" in (reg_entry.unique_id or ""):
                ent_reg.async_remove(reg_entry.entity_id)
    except Exception:
        pass


async def async_unload_entry(hass: Any, entry: Any) -> bool:
    """Unload a Local Roborock S6 config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return bool(unload_ok)


def _as_str_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        clean = raw.strip()
        return [clean] if clean else []
    if isinstance(raw, (list, tuple, set)):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def _resolve_coordinators_for_call(hass: Any, call: Any) -> list[Any]:
    """Resolve target coordinators from `entity_id`, `device_id`, or `entry_id`."""
    entries = hass.data.get(DOMAIN, {})
    if not isinstance(entries, dict) or not entries:
        raise ValueError("No active local_roborock coordinator configured")

    data = getattr(call, "data", {}) or {}
    entry_ids = _as_str_list(data.get("entry_id"))
    entity_ids = _as_str_list(data.get("entity_id"))
    device_ids = _as_str_list(data.get("device_id"))

    if not entry_ids and not entity_ids and not device_ids:
        return [next(iter(entries.values()))]

    matched_ids: list[str] = []
    for eid in entry_ids:
        if eid in entries and eid not in matched_ids:
            matched_ids.append(eid)

    if entity_ids:
        ent_reg: Any = None
        try:
            from homeassistant.helpers import entity_registry as er

            ent_reg = er.async_get(hass)
        except Exception:
            ent_reg = None

        if ent_reg is not None:
            for ent_id in entity_ids:
                reg_entry = ent_reg.async_get(ent_id)
                if (
                    reg_entry is not None
                    and reg_entry.platform == DOMAIN
                    and reg_entry.config_entry_id in entries
                    and reg_entry.config_entry_id not in matched_ids
                ):
                    matched_ids.append(reg_entry.config_entry_id)
        else:
            entity_map = hass.data.get(f"{DOMAIN}_entity_to_entry")
            if isinstance(entity_map, dict):
                for ent_id in entity_ids:
                    mapped_eid = entity_map.get(ent_id)
                    if mapped_eid in entries and mapped_eid not in matched_ids:
                        matched_ids.append(mapped_eid)
            elif len(entries) == 1 and not matched_ids:
                only_id = next(iter(entries))
                matched_ids.append(only_id)

    if device_ids:
        dev_reg: Any = None
        try:
            from homeassistant.helpers import device_registry as dr

            dev_reg = dr.async_get(hass)
        except Exception:
            dev_reg = None

        if dev_reg is not None:
            for dev_id in device_ids:
                dev_entry = dev_reg.async_get(dev_id)
                if dev_entry is None:
                    continue
                for ce_id in dev_entry.config_entries:
                    if ce_id in entries and ce_id not in matched_ids:
                        matched_ids.append(ce_id)

    if not matched_ids:
        raise ValueError("Service target did not match any active local_roborock coordinator")

    return [entries[eid] for eid in matched_ids]


def _register_domain_services(hass: Any) -> None:
    """Register custom services for cleaning, map editing, timers, presets, and remote control."""
    if hass.services.has_service(DOMAIN, "clean_segments"):
        return

    async def _handle_clean_segments(call: Any) -> None:
        raw_segments = call.data.get("segments", [])
        repeat = int(call.data.get("repeat", 1))
        if isinstance(raw_segments, (str, int)):
            raw_segments = [raw_segments]
        for coord in _resolve_coordinators_for_call(hass, call):
            active_slot = coord.data.status.active_map_slot
            seg_ids = coord.runtime.room_store.resolve_segments(active_slot, list(raw_segments))
            await coord.client.segment_clean(seg_ids, repeat=repeat)
            await coord.async_request_refresh()

    async def _handle_clean_zone(call: Any) -> None:
        zone = ZoneCoordinates(
            x1=int(call.data["x1"]),
            y1=int(call.data["y1"]),
            x2=int(call.data["x2"]),
            y2=int(call.data["y2"]),
            iterations=int(call.data.get("repeat", 1)),
        )
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.zoned_clean([zone])
            await coord.async_request_refresh()

    async def _handle_goto(call: Any) -> None:
        x, y = int(call.data["x"]), int(call.data["y"])
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.goto_target(x, y)
            await coord.async_request_refresh()

    async def _handle_refresh_map(call: Any) -> None:
        slot = call.data.get("floor")
        target_slot = int(slot) if slot is not None else None
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.runtime.async_refresh_map(slot=target_slot)
            await coord.async_request_refresh()

    async def _handle_merge_rooms(call: Any) -> None:
        seg_a = int(call.data["segment_a"])
        seg_b = int(call.data["segment_b"])
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.merge_segments(seg_a, seg_b)
            if coord.runtime.cloud_session is not None:
                try:
                    await asyncio.sleep(1.5)
                    await coord.runtime.async_refresh_map()
                except Exception:
                    pass
            await coord.async_request_refresh()

    async def _handle_split_room(call: Any) -> None:
        segment_id = int(call.data["segment_id"])
        x1, y1 = int(call.data["x1"]), int(call.data["y1"])
        x2, y2 = int(call.data["x2"]), int(call.data["y2"])
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.split_segment(
                segment_id=segment_id,
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
            )
            if coord.runtime.cloud_session is not None:
                try:
                    await asyncio.sleep(1.5)
                    await coord.runtime.async_refresh_map()
                except Exception:
                    pass
            await coord.async_request_refresh()

    async def _handle_add_restriction(call: Any) -> None:
        rtype = str(call.data["restriction_type"]).strip().lower()
        x1, y1 = int(call.data["x1"]), int(call.data["y1"])
        x2, y2 = int(call.data["x2"]), int(call.data["y2"])
        for coord in _resolve_coordinators_for_call(hass, call):
            pm = coord.data.parsed_map
            if pm is None:
                raise ValueError("Cannot edit map restrictions without a cached floor map")
            editor = MapRestrictionEditor.from_parsed_map(pm)
            await hass.async_add_executor_job(
                editor.save_backup,
                coord.runtime.map_cache_dir,
                coord.data.status.active_map_slot,
            )
            if rtype == "virtual_wall":
                editor.add_virtual_wall(x1, y1, x2, y2)
            elif rtype == "no_go_zone":
                editor.add_forbidden_zone_rect(x1, y1, x2, y2)
            elif rtype == "no_mop_zone":
                editor.add_no_mop_zone_rect(x1, y1, x2, y2)
            else:
                raise ValueError(f"Unsupported restriction_type: {rtype}")
            await coord.client.save_map_restrictions(
                virtual_walls=editor.virtual_walls,
                forbidden_zones=editor.forbidden_zones,
                no_mop_zones=editor.no_mop_zones,
            )
            await coord.runtime.async_apply_restrictions_to_active_map(
                virtual_walls=editor.virtual_walls,
                forbidden_zones=editor.forbidden_zones,
                no_mop_zones=editor.no_mop_zones,
            )
            await coord.async_request_refresh()

    async def _handle_set_map_restrictions(call: Any) -> None:
        """Save a complete updated set of virtual walls, No-Go zones, and No-Mop zones."""
        raw_walls = call.data.get("virtual_walls", [])
        raw_nogo = call.data.get("forbidden_zones", [])
        raw_nomop = call.data.get("no_mop_zones", [])

        walls: list[tuple[int, int, int, int]] = [
            (int(w[0]), int(w[1]), int(w[2]), int(w[3]))
            for w in raw_walls
            if isinstance(w, list) and len(w) == 4
        ]

        def _normalize_zone_list(
            items: Any,
        ) -> list[tuple[int, int, int, int, int, int, int, int]]:
            from .map_editor import rect_to_quad

            out: list[tuple[int, int, int, int, int, int, int, int]] = []
            for z in items:
                if isinstance(z, list) and len(z) == 8:
                    out.append(
                        (
                            int(z[0]),
                            int(z[1]),
                            int(z[2]),
                            int(z[3]),
                            int(z[4]),
                            int(z[5]),
                            int(z[6]),
                            int(z[7]),
                        )
                    )
                elif isinstance(z, list) and len(z) == 4:
                    out.append(rect_to_quad(int(z[0]), int(z[1]), int(z[2]), int(z[3])))
            return out

        nogo = _normalize_zone_list(raw_nogo)
        nomop = _normalize_zone_list(raw_nomop)

        for coord in _resolve_coordinators_for_call(hass, call):
            pm = coord.data.parsed_map
            if pm is not None:
                old_editor = MapRestrictionEditor.from_parsed_map(pm)
                await hass.async_add_executor_job(
                    old_editor.save_backup,
                    coord.runtime.map_cache_dir,
                    coord.data.status.active_map_slot,
                )

            await coord.client.save_map_restrictions(
                virtual_walls=walls,
                forbidden_zones=nogo,
                no_mop_zones=nomop,
            )
            await coord.runtime.async_apply_restrictions_to_active_map(
                virtual_walls=walls,
                forbidden_zones=nogo,
                no_mop_zones=nomop,
            )
            await coord.async_request_refresh()

    async def _handle_delete_floor_map(call: Any) -> None:
        """Delete a stored multi-floor map slot (0..3) and invalidate local cache."""
        slot = int(call.data["floor"])
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.delete_floor_map(slot)
            coord.runtime._map_by_slot.pop(slot, None)
            coord.runtime.invalidate_interactive_html()
            await coord.async_request_refresh()

    async def _handle_reset_active_map(call: Any) -> None:
        """Reset the currently loaded map so the vacuum creates a fresh map on next clean."""
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.reset_active_map()
            await coord.async_request_refresh()

    async def _handle_start_new_mapping(call: Any) -> None:
        """Ensure multi-map saving is enabled and start a full-floor mapping/cleaning run."""
        for coord in _resolve_coordinators_for_call(hass, call):
            if coord.data.status.lab_status == 0:
                await coord.client.set_lab_status(True)
            await coord.client.start_cleaning()
            await coord.async_request_refresh()

    async def _handle_rename_room(call: Any) -> None:
        """Rename a room segment on the specified or active floor and persist `rooms.json`."""
        segment_id = int(call.data["segment_id"])
        new_name = str(call.data["name"]).strip()
        if not new_name:
            raise ValueError("Room name must not be empty")
        floor = call.data.get("floor")
        for coord in _resolve_coordinators_for_call(hass, call):
            slot = int(floor) if floor is not None else coord.data.status.active_map_slot
            coord.runtime.room_store.rename_room(slot, segment_id, new_name)
            await hass.async_add_executor_job(coord.runtime.room_store.save)
            coord.runtime.invalidate_interactive_html()
            await coord.async_request_refresh()

    async def _handle_rename_floor(call: Any) -> None:
        """Rename a stored floor slot in `rooms.json`."""
        new_name = str(call.data["name"]).strip()
        if not new_name:
            raise ValueError("Floor name must not be empty")
        floor = call.data.get("floor")
        for coord in _resolve_coordinators_for_call(hass, call):
            slot = int(floor) if floor is not None else coord.data.status.active_map_slot
            coord.runtime.room_store.rename_floor(slot, new_name)
            await hass.async_add_executor_job(coord.runtime.room_store.save)
            coord.runtime.invalidate_interactive_html()
            await coord.async_request_refresh()

    async def _handle_reset_consumable(call: Any) -> None:
        """Reset a consumable maintenance counter on the vacuum."""
        consumable = str(call.data["consumable"]).strip()
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.reset_consumable(consumable)
            await coord.async_request_refresh()

    async def _handle_add_timer(call: Any) -> None:
        """Create or update a hardware cleaning timer stored inside the vacuum."""
        cron = str(call.data["cron"]).strip()
        raw_fan = call.data.get("fan_power")
        fan_power = int(raw_fan) if raw_fan is not None and str(raw_fan).strip() else None
        raw_segments = call.data.get("segments")
        repeat = int(call.data.get("repeat", 1))
        for coord in _resolve_coordinators_for_call(hass, call):
            seg_ids: list[int] | None = None
            if raw_segments:
                seg_list = (
                    [raw_segments]
                    if isinstance(raw_segments, (str, int))
                    else list(raw_segments)
                )
                if seg_list:
                    seg_ids = coord.runtime.room_store.resolve_segments(
                        coord.data.status.active_map_slot, seg_list
                    )
            await coord.client.set_timer(
                cron,
                fan_power=fan_power,
                segments=seg_ids,
                repeat=repeat,
            )
            await coord.runtime.async_refresh_timers()
            await coord.async_request_refresh()

    async def _handle_toggle_timer(call: Any) -> None:
        """Enable or disable a hardware cleaning timer."""
        timer_id = str(call.data["timer_id"]).strip()
        enabled = bool(call.data["enabled"])
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.update_timer_status(timer_id, enabled)
            await coord.runtime.async_refresh_timers()
            await coord.async_request_refresh()

    async def _handle_delete_timer(call: Any) -> None:
        """Delete a hardware cleaning timer from the vacuum."""
        timer_id = str(call.data["timer_id"]).strip()
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.delete_timer(timer_id)
            await coord.runtime.async_refresh_timers()
            await coord.async_request_refresh()

    async def _handle_save_preset(call: Any) -> None:
        """Create or update a saved cleaning preset routine in `presets.json`."""
        preset_id = str(call.data.get("preset_id", "")).strip()
        name = str(call.data["name"]).strip()
        floor = call.data.get("floor")
        mode = str(call.data.get("mode", "full")).strip().lower()
        raw_segments = call.data.get("segments") or []
        if isinstance(raw_segments, (str, int)):
            raw_segments = [raw_segments]
        raw_zone = call.data.get("zone")
        zone = (
            [int(c) for c in raw_zone[:4]]
            if isinstance(raw_zone, list) and len(raw_zone) >= 4
            else None
        )
        raw_fan = call.data.get("fan_power")
        fan_power = int(raw_fan) if raw_fan is not None and str(raw_fan).strip() else None
        repeat = int(call.data.get("repeat", 1))

        for coord in _resolve_coordinators_for_call(hass, call):
            slot = int(floor) if floor is not None else coord.data.status.active_map_slot
            seg_ids = (
                coord.runtime.room_store.resolve_segments(slot, list(raw_segments))
                if raw_segments
                else []
            )
            preset = CleaningPreset(
                preset_id=preset_id,
                name=name,
                floor_slot=slot,
                mode=mode,
                segments=seg_ids,
                zone=zone,
                fan_power=fan_power,
                repeat=repeat,
            )
            coord.runtime.preset_store.upsert(preset)
            await hass.async_add_executor_job(coord.runtime.preset_store.save)
            await coord.async_request_refresh()

    async def _handle_delete_preset(call: Any) -> None:
        """Delete a saved cleaning preset routine from `presets.json`."""
        preset_id = str(call.data["preset_id"]).strip()
        for coord in _resolve_coordinators_for_call(hass, call):
            if coord.runtime.preset_store.delete(preset_id):
                await hass.async_add_executor_job(coord.runtime.preset_store.save)
            await coord.async_request_refresh()

    async def _handle_run_preset(call: Any) -> None:
        """Execute a saved cleaning preset (loads floor and sets fan speed if configured)."""
        preset_id = str(call.data["preset_id"]).strip()
        for coord in _resolve_coordinators_for_call(hass, call):
            preset = coord.runtime.preset_store.get(preset_id)
            if preset is None:
                raise ValueError(f"Unknown preset_id: {preset_id}")
            if coord.data.status.active_map_slot != preset.floor_slot:
                await coord.client.load_multi_map(preset.floor_slot)
                await asyncio.sleep(1.0)
            if preset.fan_power is not None:
                await coord.client.set_fan_power(preset.fan_power)
            if preset.mode == "rooms" and preset.segments:
                await coord.client.segment_clean(preset.segments, repeat=preset.repeat)
            elif preset.mode == "zone" and preset.zone and len(preset.zone) >= 4:
                await coord.client.zoned_clean(
                    [
                        ZoneCoordinates(
                            preset.zone[0],
                            preset.zone[1],
                            preset.zone[2],
                            preset.zone[3],
                            iterations=preset.repeat,
                        )
                    ]
                )
            else:
                await coord.client.start_cleaning()
            await coord.async_request_refresh()

    async def _handle_rc_start(call: Any) -> None:
        """Start manual remote-control session (`app_rc_start`)."""
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.remote_control_start()

    async def _handle_rc_move(call: Any) -> None:
        """Send manual joystick/D-pad velocity & angular velocity (`app_rc_move`)."""
        velocity = float(call.data.get("velocity", 0.0))
        omega = float(call.data.get("omega", 0.0))
        duration_ms = int(call.data.get("duration_ms", 1200))
        seqnum = int(call.data.get("seqnum", 1))
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.remote_control_move(
                velocity=velocity,
                omega=omega,
                duration_ms=duration_ms,
                seqnum=seqnum,
            )

    async def _handle_rc_end(call: Any) -> None:
        """End manual remote-control session (`app_rc_end`)."""
        for coord in _resolve_coordinators_for_call(hass, call):
            await coord.client.remote_control_end()

    hass.services.async_register(DOMAIN, "clean_segments", _handle_clean_segments)
    hass.services.async_register(DOMAIN, "clean_zone", _handle_clean_zone)
    hass.services.async_register(DOMAIN, "goto", _handle_goto)
    hass.services.async_register(DOMAIN, "refresh_map", _handle_refresh_map)
    hass.services.async_register(DOMAIN, "merge_rooms", _handle_merge_rooms)
    hass.services.async_register(DOMAIN, "split_room", _handle_split_room)
    hass.services.async_register(DOMAIN, "add_map_restriction", _handle_add_restriction)
    hass.services.async_register(DOMAIN, "set_map_restrictions", _handle_set_map_restrictions)
    hass.services.async_register(DOMAIN, "delete_floor_map", _handle_delete_floor_map)
    hass.services.async_register(DOMAIN, "reset_active_map", _handle_reset_active_map)
    hass.services.async_register(DOMAIN, "start_new_floor_mapping", _handle_start_new_mapping)
    hass.services.async_register(DOMAIN, "rename_room", _handle_rename_room)
    hass.services.async_register(DOMAIN, "rename_floor", _handle_rename_floor)
    hass.services.async_register(DOMAIN, "reset_consumable", _handle_reset_consumable)
    hass.services.async_register(DOMAIN, "add_timer", _handle_add_timer)
    hass.services.async_register(DOMAIN, "toggle_timer", _handle_toggle_timer)
    hass.services.async_register(DOMAIN, "delete_timer", _handle_delete_timer)
    hass.services.async_register(DOMAIN, "save_preset", _handle_save_preset)
    hass.services.async_register(DOMAIN, "delete_preset", _handle_delete_preset)
    hass.services.async_register(DOMAIN, "run_preset", _handle_run_preset)
    hass.services.async_register(DOMAIN, "remote_control_start", _handle_rc_start)
    hass.services.async_register(DOMAIN, "remote_control_move", _handle_rc_move)
    hass.services.async_register(DOMAIN, "remote_control_end", _handle_rc_end)
