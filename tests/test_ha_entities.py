"""Unit tests for Home Assistant Custom Component runtime, entities, and actions."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from custom_components.local_roborock import (
    _cleanup_legacy_www_files,
    _register_domain_services,
    _resolve_coordinators_for_call,
)
from custom_components.local_roborock.binary_sensor import (
    RoborockCleaningActiveBinarySensor,
    RoborockMopAttachedBinarySensor,
)
from custom_components.local_roborock.button import (
    RoborockCleanRoomButton,
    RoborockResetConsumableButton,
)
from custom_components.local_roborock.client import RoborockLocalClient
from custom_components.local_roborock.config_flow import (
    LocalRoborockConfigFlow,
    LocalRoborockOptionsFlow,
)
from custom_components.local_roborock.const import API_MAP_URL, API_STATE_URL, DOMAIN
from custom_components.local_roborock.coordinator import (
    LocalRoborockRuntime,
    RoborockCoordinatorData,
)
from custom_components.local_roborock.http import LocalRoborockMapView, LocalRoborockStateView
from custom_components.local_roborock.image import RoborockFloorMapImageEntity
from custom_components.local_roborock.number import RoborockSoundVolumeNumber
from custom_components.local_roborock.preset_store import CleaningPreset, PresetStore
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
            assert "filter_element_left" in sensor_by_key
            assert sensor_by_key["filter_element_left"].native_value is not None

            # Verify water filter reset button works
            water_reset = RoborockResetConsumableButton(
                coord,
                "entry_s6",
                "filter_element_work_time",
                "Reset Water Filter",
                "mdi:water-sync",
            )
            await water_reset.async_press()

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

            # Verify LocalRoborockStateView
            assert LocalRoborockStateView.url == API_STATE_URL
            assert LocalRoborockStateView.requires_auth is True
            state_view = LocalRoborockStateView()
            st_ok = await state_view.get(
                SimpleNamespace(app={"hass": fake_hass}, query={"entity_id": "vacuum.luxik"})
            )
            assert st_ok.status == 200
            st_payload = json.loads(st_ok.text)
            assert len(st_payload["consumables"]) == 5
            assert len(st_payload["timers"]) == 1
            assert len(st_payload["recent_records"]) == 1
            st_missing = await state_view.get(
                SimpleNamespace(app={"hass": fake_hass}, query={"entry_id": "unknown"})
            )
            assert st_missing.status == 404

            # Verify new v0.3.0 services and executor-offloaded persistence
            exec_before = len(fake_hass.executor_calls)
            await fake_hass.services.handlers[(DOMAIN, "rename_floor")](
                SimpleNamespace(data={"floor": 1, "name": "Podkroví"})
            )
            await fake_hass.services.handlers[(DOMAIN, "rename_room")](
                SimpleNamespace(data={"floor": 1, "segment_id": 16, "name": "Pracovna"})
            )
            await fake_hass.services.handlers[(DOMAIN, "reset_consumable")](
                SimpleNamespace(data={"consumable": "filter_element_work_time"})
            )
            await fake_hass.services.handlers[(DOMAIN, "add_timer")](
                SimpleNamespace(data={"cron": "15 10 * * 1,4", "segments": [16], "repeat": 2})
            )
            await fake_hass.services.handlers[(DOMAIN, "toggle_timer")](
                SimpleNamespace(data={"timer_id": "1700000100", "enabled": False})
            )
            await fake_hass.services.handlers[(DOMAIN, "delete_timer")](
                SimpleNamespace(data={"timer_id": "1700000100"})
            )
            await fake_hass.services.handlers[(DOMAIN, "save_preset")](
                SimpleNamespace(
                    data={
                        "name": "Večerní úklid",
                        "floor": 1,
                        "mode": "rooms",
                        "segments": ["Pracovna"],
                        "fan_power": 101,
                        "repeat": 2,
                    }
                )
            )
            presets_after = runtime.preset_store.list_presets()
            assert len(presets_after) == 1
            pid = presets_after[0].preset_id
            await fake_hass.services.handlers[(DOMAIN, "run_preset")](
                SimpleNamespace(data={"preset_id": pid})
            )
            await fake_hass.services.handlers[(DOMAIN, "delete_preset")](
                SimpleNamespace(data={"preset_id": pid})
            )
            assert runtime.preset_store.list_presets() == []
            await fake_hass.services.handlers[(DOMAIN, "remote_control_start")](
                SimpleNamespace(data={})
            )
            await fake_hass.services.handlers[(DOMAIN, "remote_control_move")](
                SimpleNamespace(
                    data={"velocity": 0.2, "omega": 0.0, "duration_ms": 800, "seqnum": 2}
                )
            )
            await fake_hass.services.handlers[(DOMAIN, "remote_control_end")](
                SimpleNamespace(data={})
            )

            new_execs = [fn.__name__ for fn, _ in fake_hass.executor_calls[exec_before:]]
            assert new_execs.count("save") >= 4
            called_methods = [m for m, _ in server.received_commands]
            assert "set_timer" in called_methods
            assert "upd_timer" in called_methods
            assert "del_timer" in called_methods
            assert "app_rc_start" in called_methods
            assert "app_rc_move" in called_methods
            assert "app_rc_end" in called_methods
        finally:
            transport.close()

    asyncio.run(_run())


def test_preset_store_options_flow_and_multivacuum_targets(tmp_path: Path) -> None:
    # 1. PresetStore CRUD & disk roundtrip
    store = PresetStore(tmp_path / "presets.json")
    created = store.upsert(
        CleaningPreset(
            preset_id="",
            name="Kuchyně po vaření",
            floor_slot=0,
            mode="rooms",
            segments=[16, 18],
            fan_power=104,
            repeat=2,
        )
    )
    assert created.preset_id
    store.save()
    reloaded = PresetStore(tmp_path / "presets.json")
    reloaded.load()
    assert len(reloaded.list_presets()) == 1
    assert reloaded.get(created.preset_id) is not None
    assert reloaded.delete(created.preset_id) is True

    # 2. Options Flow initialization & save
    class _TestableOptionsFlow(LocalRoborockOptionsFlow):
        def async_show_form(self, **kwargs: Any) -> dict[str, Any]:
            return {"type": "form", **kwargs}

        def async_create_entry(self, **kwargs: Any) -> dict[str, Any]:
            return {"type": "create_entry", **kwargs}

    fake_entry = SimpleNamespace(
        data={"host": "192.168.1.110", "token": TEST_TOKEN_HEX, "scan_interval": 15},
        options={"enable_tile_hook": True},
    )
    flow = LocalRoborockConfigFlow.async_get_options_flow(fake_entry)
    assert isinstance(flow, LocalRoborockOptionsFlow)
    t_flow = _TestableOptionsFlow(fake_entry)

    async def _run_flow() -> None:
        form_res = await t_flow.async_step_init(None)
        assert form_res["type"] == "form"
        assert form_res["step_id"] == "init"
        save_res = await t_flow.async_step_init(
            {
                "scan_interval": 30,
                "enable_tile_hook": False,
                "xiaomi_country": "de",
                "xiaomi_user_id": "12345",
                "xiaomi_service_token": "tok",
                "xiaomi_ssecurity": "sec",
            }
        )
        assert save_res["type"] == "create_entry"
        assert save_res["data"]["scan_interval"] == 30
        assert save_res["data"]["enable_tile_hook"] is False

    asyncio.run(_run_flow())

    # 3. Multi-vacuum coordinator targeting
    c1 = SimpleNamespace(name="Vac1")
    c2 = SimpleNamespace(name="Vac2")
    multi_hass = _FakeHass(
        data={
            DOMAIN: {"entry_1": c1, "entry_2": c2},
            f"{DOMAIN}_entity_to_entry": {"vacuum.s6_one": "entry_1", "vacuum.s6_two": "entry_2"},
        }
    )
    assert _resolve_coordinators_for_call(
        multi_hass, SimpleNamespace(data={"entry_id": "entry_2"})
    ) == [c2]
    assert _resolve_coordinators_for_call(
        multi_hass, SimpleNamespace(data={"entity_id": ["vacuum.s6_two", "vacuum.s6_one"]})
    ) == [c2, c1]


def test_vacuum_async_start_resumes_paused_clean() -> None:
    calls: list[str] = []

    class _FakeClient:
        async def resume_segment_clean(self) -> bool:
            calls.append("resume_segment_clean")
            return True

        async def resume_zoned_clean(self) -> bool:
            calls.append("resume_zoned_clean")
            return True

        async def start_cleaning(self) -> bool:
            calls.append("app_start")
            return True

    class _StubCoord:
        def __init__(self, state: int, in_cleaning: int) -> None:
            self.client = _FakeClient()
            self.data = SimpleNamespace(
                status=SimpleNamespace(state=state, in_cleaning=in_cleaning)
            )
            self.refreshes = 0

        async def async_request_refresh(self) -> None:
            self.refreshes += 1

    async def _run() -> None:
        vac_seg = LocalRoborockVacuumEntity(_StubCoord(state=10, in_cleaning=3), "entry_1")
        await vac_seg.async_start()

        vac_zone = LocalRoborockVacuumEntity(_StubCoord(state=10, in_cleaning=2), "entry_1")
        await vac_zone.async_start()

        vac_full = LocalRoborockVacuumEntity(_StubCoord(state=10, in_cleaning=1), "entry_1")
        await vac_full.async_start()

    asyncio.run(_run())
    assert calls == ["resume_segment_clean", "resume_zoned_clean", "app_start"]
