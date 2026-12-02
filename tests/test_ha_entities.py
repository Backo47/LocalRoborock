"""Unit tests for Home Assistant Custom Component runtime, entities, and actions."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from custom_components.local_roborock import _cleanup_legacy_www_files, _register_domain_services
from custom_components.local_roborock.binary_sensor import (
    RoborockCleaningActiveBinarySensor,
    RoborockMopAttachedBinarySensor,
)
from custom_components.local_roborock.button import (
    RoborockCleanRoomButton,
    RoborockResetConsumableButton,
)
from custom_components.local_roborock.client import RoborockLocalClient
from custom_components.local_roborock.const import API_MAP_URL, DOMAIN
from custom_components.local_roborock.coordinator import (
    LocalRoborockRuntime,
    RoborockCoordinatorData,
)
from custom_components.local_roborock.http import LocalRoborockMapView
from custom_components.local_roborock.image import RoborockFloorMapImageEntity
from custom_components.local_roborock.number import RoborockSoundVolumeNumber
from custom_components.local_roborock.select import RoborockFloorMapSelectEntity
from custom_components.local_roborock.sensor import SENSOR_SPECS, LocalRoborockSensorEntity
from custom_components.local_roborock.switch import (
    RoborockCarpetBoostSwitch,
    RoborockDndSwitch,
    RoborockStatusLedSwitch,
)
from custom_components.local_roborock.vacuum import (
    LocalRoborockVacuumEntity,
    VacuumActivity,
)
from tests.test_client import TEST_TOKEN_HEX, _MockVacuumServer
from tests.test_rrmap import _build_synthetic_rrmap


class _FakeCoordinator:
    """Lightweight coordinator wrapper around LocalRoborockRuntime for entity unit tests."""

    def __init__(self, runtime: LocalRoborockRuntime, data: RoborockCoordinatorData) -> None:
        self.runtime = runtime
        self.client = runtime.client
        self.data = data
        self.refresh_count = 0

    async def async_request_refresh(self) -> None:
        self.refresh_count += 1
        self.data = await self.runtime.async_fetch_state()


def test_ha_runtime_and_entities(tmp_path: Path) -> None:
    async def _run() -> None:
        # Seed a cached map for slot 1 (since mock server returns map_status=7 -> slot 1)
        map_cache_dir = tmp_path / "map_cache"
        map_cache_dir.mkdir(parents=True)
        (map_cache_dir / "map_slot_1.rrmap").write_bytes(_build_synthetic_rrmap())

        loop = asyncio.get_running_loop()
        server = _MockVacuumServer(TEST_TOKEN_HEX)
        transport, _ = await loop.create_datagram_endpoint(
            lambda: server,
            local_addr=("127.0.0.1", 0),
        )
        try:
            port = int(transport.get_extra_info("sockname")[1])
            client = RoborockLocalClient(ip="127.0.0.1", token=TEST_TOKEN_HEX, port=port)
            runtime = LocalRoborockRuntime(client=client, storage_dir=tmp_path)

            data = await runtime.async_fetch_state()
            coord = _FakeCoordinator(runtime, data)

            # 1. Vacuum Entity
            vac = LocalRoborockVacuumEntity(coord, "entry_s6")
            assert vac.activity == VacuumActivity.DOCKED
            assert vac.battery_level == 95
            assert vac.fan_speed == "Turbo"
            assert vac.extra_state_attributes["local_roborock_entry_id"] == "entry_s6"
            assert vac.extra_state_attributes["active_map_slot"] == 1
            assert 16 in vac.extra_state_attributes["floor_rooms"]

            # Verify no unauthenticated files are written into /config/www
            assert not hasattr(runtime, "www_map_html_path")
            assert not (tmp_path.parent / "www").exists()

            # Verify lazy HTML generation + cache + invalidation
            html_a = await runtime.async_get_interactive_html(
                active_slot=1,
                vacuum_entity_id="vacuum.luxik",
                floor_select_entity_id="select.luxik_floor",
            )
            assert "vacuum.luxik" in html_a
            assert "select.luxik_floor" in html_a
            assert "LocalRoborock S6" in html_a
            html_b = await runtime.async_get_interactive_html(
                active_slot=1,
                vacuum_entity_id="vacuum.luxik",
                floor_select_entity_id="select.luxik_floor",
            )
            assert html_b is html_a
            runtime.invalidate_interactive_html()
            html_c = await runtime.async_get_interactive_html(
                active_slot=1,
                vacuum_entity_id="vacuum.luxik",
                floor_select_entity_id="select.luxik_floor",
            )
            assert html_c is not html_a

            await vac.async_start()
            await vac.async_set_fan_speed("Max")
            await vac.async_return_to_base()

            # 2. Sensor Entities
            sensors = [LocalRoborockSensorEntity(coord, "entry_s6", spec) for spec in SENSOR_SPECS]
            sensor_by_key = {s.spec.key: s for s in sensors}
            assert sensor_by_key["battery"].native_value == 95
            assert sensor_by_key["status"].native_value == "Charging"
            assert sensor_by_key["clean_area"].native_value == 20.0

            # 3. Binary Sensors
            mop_bs = RoborockMopAttachedBinarySensor(coord, "entry_s6")
            clean_bs = RoborockCleaningActiveBinarySensor(coord, "entry_s6")
            assert mop_bs.is_on is True
            assert clean_bs.is_on is False

            # 4. Floor Select Entity
            floor_sel = RoborockFloorMapSelectEntity(coord, "entry_s6")
            assert "0: Lower floor" in floor_sel.options
            assert "1: Upper floor" in floor_sel.options
            assert floor_sel.current_option == "1: Upper floor"
            await floor_sel.async_select_option("0: Lower floor")

            # 5. Switches & Volume Number
            carpet_sw = RoborockCarpetBoostSwitch(coord, "entry_s6")
            led_sw = RoborockStatusLedSwitch(coord, "entry_s6")
            dnd_sw = RoborockDndSwitch(coord, "entry_s6")
            vol_num = RoborockSoundVolumeNumber(coord, "entry_s6")

            await carpet_sw.async_turn_on()
            await led_sw.async_turn_off()
            await dnd_sw.async_turn_off()
            await vol_num.async_set_native_value(75.0)

            # 6. Room Cleaning Button & Consumable Reset Button
            room_btn = RoborockCleanRoomButton(
                coordinator=coord,
                entry_id="entry_s6",
                floor_slot=0,
                floor_name="Lower floor",
                segment_id=16,
                room_name="Obývák",
            )
            await room_btn.async_press()

            reset_btn = RoborockResetConsumableButton(
                coord, "entry_s6", "filter_work_time", "Reset Filter", "mdi:air-filter"
            )
            await reset_btn.async_press()

            # 7. Map Image Entity
            img_ent = RoborockFloorMapImageEntity(coord, "entry_s6")
            png_bytes = await img_ent.async_image()
            assert png_bytes is not None and png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
            attrs: dict[str, Any] = img_ent.extra_state_attributes
            assert attrs["active_map_slot"] == 1
            assert len(attrs["rooms"]) == 3

            # Verify commands received by mock server
            called_methods = [m for m, _ in server.received_commands]
            assert "app_start" in called_methods
            assert "set_custom_mode" in called_methods
            assert "load_multi_map" in called_methods
            assert "app_segment_clean" in called_methods
            assert "reset_consumable" in called_methods
        finally:
            transport.close()

    asyncio.run(_run())


class _FakeServices:
    def __init__(self) -> None:
        self.handlers: dict[tuple[str, str], Any] = {}

    def has_service(self, domain: str, service: str) -> bool:
        return (domain, service) in self.handlers

    def async_register(self, domain: str, service: str, handler: Any) -> None:
        self.handlers[(domain, service)] = handler


class _FakeHass:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.services = _FakeServices()
        self.executor_calls: list[tuple[Any, tuple[Any, ...]]] = []

    async def async_add_executor_job(self, func: Any, *args: Any) -> Any:
        self.executor_calls.append((func, args))
        return await asyncio.to_thread(func, *args)


def test_authenticated_map_view_cleanup_and_nonblocking_services(tmp_path: Path) -> None:
    www_dir = tmp_path / "www"
    www_dir.mkdir(parents=True)
    (www_dir / "local_roborock_map.html").write_text("legacy", encoding="utf-8")
    (www_dir / "local_roborock_hook.js").write_text("legacy", encoding="utf-8")
    (www_dir / "custom_card.js").write_text("keep", encoding="utf-8")

    _cleanup_legacy_www_files(www_dir)
    assert not (www_dir / "local_roborock_map.html").exists()
    assert not (www_dir / "local_roborock_hook.js").exists()
    assert (www_dir / "custom_card.js").is_file()

    async def _run() -> None:
        storage_dir = tmp_path / ".storage" / DOMAIN
        map_cache_dir = storage_dir / "map_cache"
        map_cache_dir.mkdir(parents=True)
        (map_cache_dir / "map_slot_1.rrmap").write_bytes(_build_synthetic_rrmap())

        loop = asyncio.get_running_loop()
        server = _MockVacuumServer(TEST_TOKEN_HEX)
        transport, _ = await loop.create_datagram_endpoint(
            lambda: server,
            local_addr=("127.0.0.1", 0),
        )
        try:
            port = int(transport.get_extra_info("sockname")[1])
            client = RoborockLocalClient(ip="127.0.0.1", token=TEST_TOKEN_HEX, port=port)
            runtime = LocalRoborockRuntime(client=client, storage_dir=storage_dir)
            data = await runtime.async_fetch_state()
            coord = _FakeCoordinator(runtime, data)

            fake_hass = _FakeHass(data={DOMAIN: {"entry_s6": coord}})

            # Verify authenticated HTTP view configuration & responses
            assert LocalRoborockMapView.url == API_MAP_URL
            assert LocalRoborockMapView.requires_auth is True

            view = LocalRoborockMapView()
            resp_ok = await view.get(
                SimpleNamespace(app={"hass": fake_hass}, query={"entity_id": "vacuum.luxik"})
            )
            assert resp_ok.status == 200
            assert resp_ok.content_type == "text/html"
            assert resp_ok.headers["Cache-Control"] == "no-store"
            assert "LocalRoborock S6" in resp_ok.text
            assert "vacuum.luxik" in resp_ok.text

            resp_missing = await view.get(
                SimpleNamespace(app={"hass": fake_hass}, query={"entry_id": "nonexistent"})
            )
            assert resp_missing.status == 404

            empty_hass = _FakeHass(data={})
            resp_unloaded = await view.get(SimpleNamespace(app={"hass": empty_hass}, query={}))
            assert resp_unloaded.status == 404

            # Verify restriction services offload save_backup via async_add_executor_job
            _register_domain_services(fake_hass)
            add_handler = fake_hass.services.handlers[(DOMAIN, "add_map_restriction")]
            set_handler = fake_hass.services.handlers[(DOMAIN, "set_map_restrictions")]

            await add_handler(
                SimpleNamespace(
                    data={
                        "restriction_type": "no_go_zone",
                        "x1": 24000,
                        "y1": 24000,
                        "x2": 24600,
                        "y2": 24600,
                    }
                )
            )
            await set_handler(
                SimpleNamespace(
                    data={
                        "virtual_walls": [[25000, 25000, 25500, 25000]],
                        "forbidden_zones": [],
                        "no_mop_zones": [],
                    }
                )
            )

            assert len(fake_hass.executor_calls) == 2
            assert all(fn.__name__ == "save_backup" for fn, _ in fake_hass.executor_calls)
            assert list(map_cache_dir.glob("restrictions_backup_slot_*.json"))
            assert ("save_map", [[0, 25000, 25000, 25500, 25000]]) in server.received_commands
        finally:
            transport.close()

    asyncio.run(_run())
