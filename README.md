# LocalRoborock – Native Local Home Assistant Integration & Interactive Map Editor for Roborock S6

[![CI](https://github.com/Backo47/LocalRoborock/actions/workflows/ci.yml/badge.svg)](https://github.com/Backo47/LocalRoborock/actions/workflows/ci.yml)
[![Validate HACS & Hassfest](https://github.com/Backo47/LocalRoborock/actions/workflows/validate.yml/badge.svg)](https://github.com/Backo47/LocalRoborock/actions/workflows/validate.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**LocalRoborock** (`local_roborock`) is a native **Home Assistant Custom Component**, async Python library, CLI diagnostic suite, and **Interactive HTML5/Canvas Map Editor** designed for the **Roborock S6** (`roborock.vacuum.s6`) and compatible `miIO`-generation Roborock vacuums paired via **Xiaomi Home**.

Unlike generic cloud-dependent integrations, **LocalRoborock** executes all device control, telemetry polling, room/zone cleaning, Pin & Go navigation, multi-floor switching, and map editing (`save_map`, `merge_segment`, `split_segment`, `del_map`, `reset_map`) **100% locally over UDP port 54321** without requiring device rooting or firmware modification.

---

## ✨ Key Features

- **100% Local Control & Telemetry (`miIO` UDP `0x2131`):**
  - Pure `asyncio` single-queue UDP transport using `cryptography` (AES-128-CBC + PKCS#7 + MD5 key derivation) with automatic stamp synchronization, packet deduplication resistance, and secret redaction.
  - Zero dependency on heavy external libraries (`python-miio` is not required).
- **Complete Home Assistant Integration (`custom_components/local_roborock`):**
  - **`vacuum`**: Full `StateVacuumEntity` (Start, Stop, Pause, Return to Dock, Spot Clean, Locate, Fan Speed: *Quiet, Balanced, Turbo, Max, Gentle*).
  - **`image`**: Live rendered floor map PNG (`image.roborock_s6_floor_map`) with room centroids, charger, robot position, and zone metadata.
  - **`select`**: Multi-floor map switcher (`0: Lower floor`, `1: Upper floor`, up to 4 floors).
  - **`button`**: 1-click *Locate Vacuum*, *Refresh Floor Map*, and 5 consumable reset buttons (including *Water Filter*).
  - **`sensor` & `binary_sensor`**: 16 telemetry & diagnostic sensors (Battery, Status, Error descriptions, Current/Last/Total cleaned area in $\text{m}^2$, Cleaning duration, Main/Side brush, HEPA & Water filter, Sensor clean remaining hours, Wi-Fi RSSI) + *Mop Attached* (`water_box_status`) and *Cleaning Active* binary sensors.
  - **`switch` & `number`**: *Carpet Boost*, *Status Indicator LED*, *Do Not Disturb (DND)* switches, and *Voice Volume* (`0–100%`) slider.
  - **Options Flow & Multi-Vacuum Targeting**: Edit polling interval, tile popup toggle, and Xiaomi Cloud FDS keys via **Configure** in Home Assistant UI; all `local_roborock.*` services support standard Home Assistant `target` (`entity_id` / `device_id`) for multi-vacuum setups.
- **Binary `.rrmap` Decoder & Hybrid Local Cache:**
  - Zero-dependency binary `RRMap` parser decoding all blocks (Charger, Raster Image + Room Segments `1..31`, Trajectory Path, Robot Pose, Virtual Walls, No-Go Zones, and No-Mop Zones).
  - Automatically discovers room segments directly from the map raster—even on floors where rooms were never named in the Xiaomi Cloud app!
- **Interactive HTML5/Canvas Map UI, Native Lovelace Card & Full Vacuum Console:**
  - Served securely inside Home Assistant behind authentication via `/api/local_roborock/map` and `/api/local_roborock/state` (automatically opens on clicking a `local_roborock` vacuum tile, with an `ⓘ` button to open the native Home Assistant entity dialog) and embeddable directly on dashboards via the native **`custom:local-roborock-map-card`** Lovelace card.
  - **Zoom & Pan** (mouse wheel, pinch-to-zoom gestures, pan dragging, `+`/`−`/`⟲` controls) and **Cleaning Sequence (`① → ② → ③`)** chips showing exact room execution order.
  - **Inline Room & Floor Renaming** (`rename_room`, `rename_floor`), **Room Merge/Split**, **Virtual Walls, No-Go & No-Mop Zones** backed by automatic timestamped JSON backups before every `save_map` commit.
  - **Routines (Presets), Hardware Timers, Manual D-Pad Control & Maintenance UI**: Save 1-click multi-room/zone cleaning presets, manage built-in Roborock `get_timer`/`set_timer` schedules, steer manually via `app_rc_start`/`app_rc_move` D-pad, view recent cleaning history, and monitor/reset consumables directly in the slide-out drawer.

---

## 📦 Installation

### Option 1: Install via HACS (Recommended)

1. Open **HACS** in Home Assistant → **Integrations** → click the top-right menu (`⋮`) → **Custom repositories**.
2. Enter the repository URL:
   ```text
   https://github.com/Backo47/LocalRoborock
   ```
   and select category **Integration**.
3. Click **Download** on **Local Roborock S6** and restart Home Assistant.

### Option 2: Manual Installation

1. Copy the `custom_components/local_roborock` folder into your Home Assistant `/config/custom_components/` directory.
2. Restart Home Assistant.

---

## ⚙️ Configuration in Home Assistant

1. Before adding **Local Roborock S6**, disable any existing integration polling the same vacuum over UDP port `54321` (such as *Xiaomi Miot Auto*) to prevent UDP packet collisions.
2. Go to **Settings → Devices & Services → Add Integration** and search for **Local Roborock S6**.
3. Enter:
   - **IP Address:** Your vacuum's local IP (e.g. `192.168.1.110`)
   - **32-character hex miIO Token:** Your local device token (can be extracted from an existing Home Assistant setup using our CLI `extract-token` tool)
   - **Polling Interval:** `15` seconds (default)
   - *(Optional)* **Xiaomi Cloud session fields (`userId`, `serviceToken`, `ssecurity`, `country`)**: Only used when you press *Refresh Floor Map* to download a newly generated `.rrmap` file from Xiaomi FDS into the local disk cache.

### Using the Interactive Map, Native Lovelace Card & Options in Home Assistant

- **Automatic Vacuum Tile Popup:** Clicking your `local_roborock` vacuum entity (`vacuum.roborock_s6`) in Home Assistant automatically opens the authenticated fullscreen interactive map, routines/timers drawer, D-pad remote control, and maintenance panel (with an `ⓘ` header button to jump to the native Home Assistant entity dialog). You can toggle this popup behavior anytime under **Settings → Devices & Services → Local Roborock S6 → Configure**.
- **Native Dashboard Card (`custom:local-roborock-map-card`):** Add a **Manual** Lovelace card with:
  ```yaml
  type: custom:local-roborock-map-card
  entity: vacuum.roborock_s6
  height: 520px
  ```
- **Standard Image Entity:** The rendered floor map PNG is also always available via `image.roborock_s6_floor_map` alongside `select.roborock_s6_active_floor_map`.

---

## 🖥️ Standalone CLI & Development

You can also use `LocalRoborock` as a standalone command-line tool independent of Home Assistant:

```bash
# Install in a Python 3.13+ virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .\.venv\Scripts\activate
pip install -e ".[dev]"

# Copy .env.example to .env and fill in ROBOROCK_IP and ROBOROCK_TOKEN
cp .env.example .env

# 1. Extract token from an existing Home Assistant core.config_entries or xiaomi_miot cache
local-roborock extract-token /path/to/.storage --save-env

# 2. Run read-only diagnostic probe or full firmware capability discovery
local-roborock probe
local-roborock capabilities

# 3. Fetch & decode floor maps into map_cache/ and generate interactive HTML UI
local-roborock map fetch --floor 0
local-roborock map fetch --floor 1
local-roborock map ui

# 4. Control or edit maps from CLI (supports --dry-run on all action commands)
local-roborock clean-rooms 16 18 --repeat 2 --dry-run
local-roborock map-edit --floor 1 show-restrictions
local-roborock map-edit --floor 1 merge-rooms 3 18 --dry-run
```

---

## 🧪 Running Tests & Linter

```bash
ruff check .
pytest
```

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).
