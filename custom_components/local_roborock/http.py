"""Authenticated Home Assistant HTTP views for Local Roborock S6."""

from __future__ import annotations

import json
from typing import Any

from .const import API_MAP_URL, API_STATE_URL, DOMAIN

try:
    from aiohttp import web
    from homeassistant.components.http import HomeAssistantView
except ImportError:

    class _FallbackResponse:
        """Minimal HTTP response stub when running unit tests outside Home Assistant."""

        def __init__(
            self,
            text: str = "",
            status: int = 200,
            content_type: str = "text/html",
            charset: str = "utf-8",
            headers: dict[str, str] | None = None,
        ) -> None:
            self.text = text
            self.status = status
            self.content_type = content_type
            self.charset = charset
            self.headers = headers or {}

    class _FallbackWeb:
        Response = _FallbackResponse

    web = _FallbackWeb()  # type: ignore[assignment]

    class HomeAssistantView:  # type: ignore[no-redef]
        """Fallback HomeAssistantView base class when running outside Home Assistant."""


def _resolve_coordinator_and_entities(
    hass: Any,
    *,
    entry_id: str | None = None,
    entity_id: str | None = None,
) -> tuple[str, Any, str, str] | None:
    """Resolve config entry coordinator and associated vacuum/floor select entity IDs."""
    coordinators = hass.data.get(DOMAIN, {})
    if not isinstance(coordinators, dict) or not coordinators:
        return None

    ent_reg: Any = None
    er_mod: Any = None
    try:
        from homeassistant.helpers import entity_registry as er

        ent_reg = er.async_get(hass)
        er_mod = er
    except Exception:
        ent_reg = None
        er_mod = None

    resolved_entry_id: str | None = None
    coordinator: Any = None

    if entry_id:
        coordinator = coordinators.get(entry_id)
        if coordinator is None:
            return None
        resolved_entry_id = entry_id
    elif entity_id:
        if ent_reg is not None:
            reg_entry = ent_reg.async_get(entity_id)
            if (
                reg_entry is None
                or reg_entry.platform != DOMAIN
                or reg_entry.config_entry_id not in coordinators
            ):
                return None
            resolved_entry_id = reg_entry.config_entry_id
            coordinator = coordinators[resolved_entry_id]
        else:
            resolved_entry_id, coordinator = next(iter(coordinators.items()))
    else:
        resolved_entry_id, coordinator = next(iter(coordinators.items()))

    vacuum_entity_id = (
        entity_id if (entity_id and entity_id.startswith("vacuum.")) else "vacuum.roborock_s6"
    )
    floor_select_entity_id = "select.roborock_s6_active_floor_map"

    if er_mod is not None and ent_reg is not None and resolved_entry_id is not None:
        for reg_entry in er_mod.async_entries_for_config_entry(ent_reg, resolved_entry_id):
            if reg_entry.domain == "vacuum" and not (
                entity_id and entity_id.startswith("vacuum.")
            ):
                vacuum_entity_id = reg_entry.entity_id
            elif reg_entry.domain == "select" and "floor" in (reg_entry.unique_id or ""):
                floor_select_entity_id = reg_entry.entity_id

    return resolved_entry_id, coordinator, vacuum_entity_id, floor_select_entity_id


class LocalRoborockMapView(HomeAssistantView):
    """Serve the interactive map UI strictly behind Home Assistant authentication."""

    url = API_MAP_URL
    name = "api:local_roborock:map"
    requires_auth = True

    async def get(self, request: Any) -> Any:
        """Return the rendered interactive HTML map for an authenticated HA session."""
        hass = request.app["hass"]
        query = getattr(request, "query", {}) or {}
        entry_id = query.get("entry_id")
        entity_id = query.get("entity_id")

        resolved = _resolve_coordinator_and_entities(
            hass,
            entry_id=entry_id,
            entity_id=entity_id,
        )
        if resolved is None:
            return web.Response(status=404, text="LocalRoborock map not found.")

        _, coordinator, vacuum_entity_id, floor_select_entity_id = resolved
        active_slot = coordinator.data.status.active_map_slot if coordinator.data is not None else 0

        html_str = await coordinator.runtime.async_get_interactive_html(
            active_slot=active_slot,
            vacuum_entity_id=vacuum_entity_id,
            floor_select_entity_id=floor_select_entity_id,
        )
        return web.Response(
            text=html_str,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )


class LocalRoborockStateView(HomeAssistantView):
    """Serve live maintenance, history, timer, preset, and room metadata JSON."""

    url = API_STATE_URL
    name = "api:local_roborock:state"
    requires_auth = True

    async def get(self, request: Any) -> Any:
        """Return aggregated state JSON strictly behind Home Assistant authentication."""
        hass = request.app["hass"]
        query = getattr(request, "query", {}) or {}
        resolved = _resolve_coordinator_and_entities(
            hass,
            entry_id=query.get("entry_id"),
            entity_id=query.get("entity_id"),
        )
        if resolved is None:
            return web.Response(
                status=404,
                text=json.dumps({"error": "LocalRoborock state not found."}),
                content_type="application/json",
                charset="utf-8",
            )

        resolved_entry_id, coordinator, vacuum_entity_id, floor_select_entity_id = resolved
        data = coordinator.data
        active_slot = data.status.active_map_slot if data is not None else 0

        consumables = (
            data.consumables.to_summary_list()
            if (data is not None and data.consumables is not None)
            else []
        )
        summary_raw = data.clean_summary if data is not None else {}
        clean_summary = {
            "clean_count": summary_raw.get("clean_count", 0),
            "clean_area_m2": summary_raw.get("clean_area_m2", 0.0),
            "clean_time_hours": summary_raw.get("clean_time_hours", 0.0),
        }
        recent_records = (
            [r.to_dict() for r in data.recent_clean_records] if data is not None else []
        )
        timers = [t.to_dict() for t in data.timers] if data is not None else []
        presets = [p.to_dict() for p in coordinator.runtime.preset_store.list_presets()]

        floors: dict[str, Any] = {}
        for slot, fcfg in sorted(coordinator.runtime.room_store.floors.items()):
            floors[str(slot)] = {
                "name": fcfg.name,
                "rooms": {
                    str(seg_id): (rm.name or f"Room {seg_id}")
                    for seg_id, rm in sorted(fcfg.rooms.items())
                },
            }

        payload = {
            "entry_id": resolved_entry_id,
            "vacuum_entity_id": vacuum_entity_id,
            "floor_select_entity_id": floor_select_entity_id,
            "active_map_slot": active_slot,
            "consumables": consumables,
            "clean_summary": clean_summary,
            "recent_records": recent_records,
            "timers": timers,
            "presets": presets,
            "floors": floors,
        }
        return web.Response(
            text=json.dumps(payload, ensure_ascii=False),
            content_type="application/json",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )
