"""Phase 6 & 7: Safe Map Editor & App-Style Fullscreen Interactive HTML5/Canvas Map UI."""

# ruff: noqa: E501

import base64
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .rrmap import (
    ParsedRRMap,
    compute_content_bbox,
    extract_room_run_lengths,
    render_rrmap_png,
)


def rect_to_quad(x1: int, y1: int, x2: int, y2: int) -> tuple[int, int, int, int, int, int, int, int]:
    """Convert an axis-aligned rectangle (x1, y1, x2, y2) into an 8-coord Roborock polygon."""
    min_x, max_x = min(int(x1), int(x2)), max(int(x1), int(x2))
    min_y, max_y = min(int(y1), int(y2)), max(int(y1), int(y2))
    if min_x == max_x or min_y == max_y:
        raise ValueError("Zone rectangle must have non-zero width and height")
    return (min_x, max_y, max_x, max_y, max_x, min_y, min_x, min_y)


@dataclass
class MapRestrictionEditor:
    """Safe stateful editor for Roborock `save_map` restrictions (walls, no-go, no-mop zones)."""

    virtual_walls: list[tuple[int, int, int, int]] = field(default_factory=list)
    forbidden_zones: list[tuple[int, int, int, int, int, int, int, int]] = field(
        default_factory=list
    )
    no_mop_zones: list[tuple[int, int, int, int, int, int, int, int]] = field(
        default_factory=list
    )

    @classmethod
    def from_parsed_map(cls, parsed: ParsedRRMap) -> "MapRestrictionEditor":
        """Initialize the editor with all existing walls and zones from a decoded RRMap."""
        return cls(
            virtual_walls=list(parsed.virtual_walls),
            forbidden_zones=list(parsed.forbidden_zones),
            no_mop_zones=list(parsed.no_mop_zones),
        )

    def add_virtual_wall(self, x1: int, y1: int, x2: int, y2: int) -> None:
        if x1 == x2 and y1 == y2:
            raise ValueError("Virtual wall endpoints must be distinct")
        self.virtual_walls.append((int(x1), int(y1), int(x2), int(y2)))

    def add_forbidden_zone_rect(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.forbidden_zones.append(rect_to_quad(x1, y1, x2, y2))

    def add_no_mop_zone_rect(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.no_mop_zones.append(rect_to_quad(x1, y1, x2, y2))

    def clear_all(self) -> None:
        self.virtual_walls.clear()
        self.forbidden_zones.clear()
        self.no_mop_zones.clear()

    def to_save_map_params(self) -> list[list[int]]:
        """Serialize current walls and zones into the exact `save_map` miIO parameter array."""
        payload: list[list[int]] = []
        for x1, y1, x2, y2 in self.virtual_walls:
            payload.append([0, int(x1), int(y1), int(x2), int(y2)])
        for z in self.forbidden_zones:
            payload.append([1, *[int(c) for c in z]])
        for mz in self.no_mop_zones:
            payload.append([2, *[int(c) for c in mz]])
        return payload

    def save_backup(self, backup_dir: str | Path, floor_slot: int) -> Path:
        """Write a timestamped JSON backup of the current restrictions before committing."""
        out_dir = Path(backup_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = int(time.time())
        backup_path = out_dir / f"restrictions_backup_slot_{floor_slot}_{ts}.json"
        data = {
            "floor_slot": floor_slot,
            "timestamp": ts,
            "virtual_walls": [list(w) for w in self.virtual_walls],
            "forbidden_zones": [list(z) for z in self.forbidden_zones],
            "no_mop_zones": [list(mz) for mz in self.no_mop_zones],
            "save_map_params": self.to_save_map_params(),
        }
        backup_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return backup_path


def generate_interactive_map_html(
    floors_data: dict[int, tuple[str, ParsedRRMap, dict[int, str]]],
    active_slot: int = 1,
    *,
    vacuum_entity_id: str = "vacuum.roborock_s6",
    floor_select_entity_id: str = "select.roborock_s6_active_floor_map",
) -> str:
    """Generate a modern Xiaomi/Roborock App-inspired Fullscreen Interactive Map UI & Editor."""
    js_floors: dict[str, Any] = {}
    for slot, (floor_name, parsed, room_names) in sorted(floors_data.items()):
        png_bytes = render_rrmap_png(parsed, scale=4)
        b64_png = base64.b64encode(png_bytes).decode("ascii")
        runs = extract_room_run_lengths(parsed, step=2)
        crop_x, crop_y, crop_w, crop_h = compute_content_bbox(parsed, padding_px=8)

        rooms_meta: dict[str, Any] = {}
        for seg_id, stats in sorted(parsed.rooms.items()):
            rooms_meta[str(seg_id)] = {
                "id": seg_id,
                "name": room_names.get(seg_id, f"Room {seg_id}"),
                "area_m2": stats.area_m2,
                "cx_px": round(stats.centroid_px_x, 1),
                "cy_px": round(stats.centroid_px_y, 1),
                "cx_mm": stats.centroid_mm_x,
                "cy_mm": stats.centroid_mm_y,
                "runs": runs.get(seg_id, []),
            }

        raw_path = parsed.path or []
        step = max(1, len(raw_path) // 350)
        path_sampled = [[pt[0], pt[1]] for pt in raw_path[::step]]

        js_floors[str(slot)] = {
            "slot": slot,
            "name": floor_name,
            "width": parsed.image_width,
            "height": parsed.image_height,
            "left": parsed.image_left,
            "top": parsed.image_top,
            "crop_x": crop_x,
            "crop_y": crop_y,
            "crop_w": crop_w,
            "crop_h": crop_h,
            "scale": 4,
            "image_b64": f"data:image/png;base64,{b64_png}",
            "charger": (
                {"x": parsed.charger.x, "y": parsed.charger.y} if parsed.charger else None
            ),
            "robot": (
                {"x": parsed.robot.x, "y": parsed.robot.y, "angle": parsed.robot.angle}
                if parsed.robot
                else None
            ),
            "path": path_sampled,
            "predicted_path": [[pt[0], pt[1]] for pt in (parsed.predicted_path or [])],
            "virtual_walls": [list(w) for w in parsed.virtual_walls],
            "forbidden_zones": [list(z) for z in parsed.forbidden_zones],
            "no_mop_zones": [list(mz) for mz in parsed.no_mop_zones],
            "rooms": rooms_meta,
        }

    floors_json = json.dumps(js_floors, ensure_ascii=False)
    vacuum_entity_id_json = json.dumps(vacuum_entity_id)
    floor_select_entity_id_json = json.dumps(floor_select_entity_id)
    if active_slot in floors_data:
        default_slot = str(active_slot)
    elif floors_data:
        default_slot = str(next(iter(floors_data)))
    else:
        default_slot = "0"

    return f"""<!DOCTYPE html>
<html lang="cs">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover" />
  <title>LocalRoborock S6 – App UI & Map</title>
  <style>
    :root {{
      --bg: #0f172a;
      --glass: rgba(30, 41, 59, 0.88);
      --glass-border: rgba(255, 255, 255, 0.12);
      --accent: #38bdf8;
      --accent-dark: #0284c7;
      --text: #f8fafc;
      --muted: #94a3b8;
      --success: #10b981;
      --warning: #f59e0b;
      --danger: #ef4444;
    }}
    * {{
      box-sizing: border-box;
      user-select: none;
      -webkit-user-select: none;
      -webkit-touch-callout: none;
      -webkit-tap-highlight-color: transparent;
    }}
    html {{
      height: 100%;
      width: 100%;
    }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      height: 100%;
      width: 100%;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      position: relative;
    }}

    /* --- TOP HERO HEADER (Xiaomi Home App style) --- */
    header.hero {{
      position: absolute;
      top: 10px;
      left: 50%;
      transform: translateX(-50%);
      width: min(680px, calc(100vw - 20px));
      background: var(--glass);
      backdrop-filter: blur(14px);
      -webkit-backdrop-filter: blur(14px);
      border: 1px solid var(--glass-border);
      border-radius: 20px;
      padding: 11px 16px 13px;
      z-index: 20;
      box-shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
    }}
    .hero-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 9px;
      gap: 6px;
    }}
    .left-nav {{
      display: flex;
      align-items: center;
      gap: 6px;
    }}
    .back-btn {{
      background: rgba(15, 23, 42, 0.75);
      color: var(--text);
      border: 1px solid var(--glass-border);
      border-radius: 12px;
      width: 34px;
      height: 34px;
      font-size: 1.05rem;
      font-weight: 700;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
    }}
    .back-btn:hover {{ border-color: var(--accent); }}
    .floor-pill {{
      background: rgba(15, 23, 42, 0.75);
      color: var(--text);
      border: 1px solid var(--glass-border);
      border-radius: 12px;
      padding: 6px 9px;
      font-size: 0.78rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .title-center {{
      text-align: center;
      flex: 1;
    }}
    .title-center h1 {{
      margin: 0;
      font-size: 1rem;
      font-weight: 700;
      letter-spacing: 0.01em;
      white-space: nowrap;
    }}
    .status-subtitle {{
      font-size: 0.76rem;
      color: var(--success);
      font-weight: 600;
      margin-top: 2px;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 5px;
    }}
    .status-dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--success);
      display: inline-block;
    }}
    .icon-btn-top {{
      background: rgba(15, 23, 42, 0.75);
      color: var(--text);
      border: 1px solid var(--glass-border);
      border-radius: 12px;
      padding: 6px 11px;
      font-size: 0.8rem;
      font-weight: 600;
      cursor: pointer;
      display: flex;
      align-items: center;
      gap: 5px;
      transition: all 0.15s;
    }}
    .icon-btn-top:hover, .icon-btn-top.active {{
      border-color: var(--accent);
      background: rgba(56, 189, 248, 0.2);
    }}
    .right-nav {{
      display: flex;
      align-items: center;
      gap: 6px;
    }}
    .zoom-stack {{
      position: absolute;
      left: max(14px, calc(50vw - 340px));
      bottom: calc(142px + env(safe-area-inset-bottom, 0px));
      display: flex;
      flex-direction: column;
      gap: 7px;
      z-index: 20;
    }}
    .sequence-bar {{
      display: flex;
      align-items: center;
      gap: 6px;
      overflow-x: auto;
      background: var(--glass);
      backdrop-filter: blur(14px);
      border: 1px solid var(--glass-border);
      border-radius: 14px;
      padding: 6px 10px;
      box-shadow: 0 6px 18px rgba(0, 0, 0, 0.35);
    }}
    .seq-chip {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      background: rgba(56, 189, 248, 0.18);
      border: 1px solid rgba(56, 189, 248, 0.5);
      color: var(--text);
      border-radius: 10px;
      padding: 3px 8px;
      font-size: 0.74rem;
      font-weight: 600;
      white-space: nowrap;
      cursor: pointer;
    }}
    .seq-num {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 17px;
      height: 17px;
      border-radius: 50%;
      background: var(--accent);
      color: #0f172a;
      font-size: 0.68rem;
      font-weight: 800;
    }}
    .seq-arrow {{
      color: var(--muted);
      font-size: 0.75rem;
      font-weight: 700;
    }}
    .drawer-tabs {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 4px;
      background: rgba(15, 23, 42, 0.75);
      border: 1px solid rgba(255, 255, 255, 0.1);
      border-radius: 10px;
      padding: 4px;
    }}
    .drawer-tab {{
      background: transparent;
      border: none;
      color: var(--muted);
      border-radius: 7px;
      padding: 6px 4px;
      font-size: 0.72rem;
      font-weight: 700;
      cursor: pointer;
    }}
    .drawer-tab.active {{
      background: var(--accent);
      color: #0f172a;
    }}
    .drawer-pane {{
      display: none;
      flex-direction: column;
      gap: 12px;
    }}
    .drawer-pane.active {{ display: flex; }}
    .drawer-input, .drawer-select {{
      width: 100%;
      background: #0f172a;
      color: var(--text);
      border: 1px solid rgba(255, 255, 255, 0.16);
      border-radius: 8px;
      padding: 7px 9px;
      font-size: 0.8rem;
    }}
    .rename-row {{
      display: flex;
      gap: 6px;
      align-items: center;
      margin-bottom: 6px;
    }}
    .primary-sm {{
      background: rgba(56, 189, 248, 0.22);
      color: #7dd3fc;
      border: 1px solid rgba(56, 189, 248, 0.45);
      border-radius: 7px;
      padding: 6px 9px;
      font-size: 0.76rem;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
    }}
    .primary-sm:hover {{ background: var(--accent); color: #0f172a; }}
    .cons-card {{
      padding: 8px;
      border-radius: 8px;
      border: 1px solid rgba(255, 255, 255, 0.08);
      margin-bottom: 7px;
      background: rgba(15, 23, 42, 0.45);
    }}
    .cons-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      font-size: 0.78rem;
      margin-bottom: 5px;
    }}
    .cons-bar-bg {{
      height: 6px;
      border-radius: 99px;
      background: rgba(255, 255, 255, 0.1);
      overflow: hidden;
    }}
    .cons-bar-fill {{ height: 100%; border-radius: 99px; }}
    .hist-row {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 6px 8px;
      border-radius: 8px;
      border: 1px solid rgba(255, 255, 255, 0.08);
      margin-bottom: 5px;
      font-size: 0.76rem;
    }}
    .day-pills {{
      display: flex;
      gap: 4px;
      flex-wrap: wrap;
      margin: 6px 0;
    }}
    .day-pill {{
      background: #0f172a;
      color: var(--muted);
      border: 1px solid rgba(255, 255, 255, 0.14);
      border-radius: 6px;
      padding: 4px 7px;
      font-size: 0.72rem;
      font-weight: 700;
      cursor: pointer;
    }}
    .day-pill.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
    }}
    .dpad-grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      max-width: 240px;
      margin: 10px auto 4px;
    }}
    .dpad-btn {{
      height: 48px;
      border-radius: 12px;
      background: #0f172a;
      color: var(--text);
      border: 1px solid rgba(255, 255, 255, 0.16);
      font-size: 1.05rem;
      font-weight: 700;
      cursor: pointer;
    }}
    .dpad-btn:active {{ background: var(--accent); color: #0f172a; }}
    .metrics-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr 1fr;
      text-align: center;
      border-top: 1px solid rgba(255, 255, 255, 0.08);
      padding-top: 9px;
    }}
    .metric-box {{
      position: relative;
    }}
    .metric-box:not(:last-child)::after {{
      content: "";
      position: absolute;
      right: 0;
      top: 15%;
      height: 70%;
      width: 1px;
      background: rgba(255, 255, 255, 0.1);
    }}
    .metric-val {{
      font-size: 1.4rem;
      font-weight: 700;
      color: #ffffff;
      line-height: 1.1;
    }}
    .metric-unit {{
      font-size: 0.8rem;
      font-weight: 500;
      color: var(--muted);
      margin-left: 2px;
    }}
    .metric-label {{
      font-size: 0.72rem;
      color: var(--muted);
      margin-top: 2px;
    }}

    /* --- CENTER INTERACTIVE MAP CANVAS (AUTO-CROPPED TO FILL VIEWPORT) --- */
    main.map-viewport {{
      flex: 1;
      width: 100%;
      height: 100%;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 122px 10px calc(136px + env(safe-area-inset-bottom, 0px));
      overflow: hidden;
      position: relative;
    }}
    #canvas-wrap {{
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      width: 100%;
      height: 100%;
    }}
    canvas {{
      touch-action: none;
      outline: none;
      -webkit-tap-highlight-color: transparent;
      max-width: min(760px, 96vw);
      max-height: calc(100vh - 260px);
      width: auto;
      height: auto;
      border-radius: 18px;
      filter: drop-shadow(0 16px 40px rgba(0,0,0,0.55));
    }}

    /* --- FLOATING RIGHT ACTION BUTTONS (Pin & Go, Fan Power, Passes) --- */
    .fab-stack {{
      position: absolute;
      right: max(14px, calc(50vw - 340px));
      bottom: calc(142px + env(safe-area-inset-bottom, 0px));
      display: flex;
      flex-direction: column;
      gap: 9px;
      z-index: 20;
    }}
    .fab-btn {{
      width: 45px;
      height: 45px;
      border-radius: 14px;
      background: var(--glass);
      backdrop-filter: blur(12px);
      border: 1px solid var(--glass-border);
      color: var(--text);
      font-size: 1.15rem;
      display: flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      box-shadow: 0 6px 20px rgba(0,0,0,0.35);
      transition: all 0.15s;
      position: relative;
    }}
    .fab-btn:hover, .fab-btn.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
    }}
    .fab-badge {{
      position: absolute;
      bottom: -4px;
      right: -4px;
      background: var(--accent);
      color: #0f172a;
      font-size: 0.65rem;
      font-weight: 800;
      padding: 1px 5px;
      border-radius: 8px;
    }}

    /* Fan Power Popover */
    .fan-popover {{
      position: absolute;
      right: 54px;
      bottom: 0;
      background: var(--glass);
      backdrop-filter: blur(16px);
      border: 1px solid var(--glass-border);
      border-radius: 14px;
      padding: 8px;
      display: none;
      flex-direction: column;
      gap: 4px;
      width: 165px;
      box-shadow: 0 10px 28px rgba(0,0,0,0.5);
    }}
    .fan-popover.open {{ display: flex; }}
    .fan-opt {{
      background: transparent;
      border: 1px solid transparent;
      color: var(--text);
      padding: 7px 10px;
      border-radius: 9px;
      text-align: left;
      font-size: 0.82rem;
      cursor: pointer;
      display: flex;
      justify-content: space-between;
    }}
    .fan-opt:hover {{ background: rgba(255,255,255,0.08); }}
    .fan-opt.active {{
      background: rgba(56, 189, 248, 0.22);
      border-color: var(--accent);
      color: var(--accent);
      font-weight: 700;
    }}

    /* --- BOTTOM FLOATING CONTROLS (Mode Tabs + Dock / Clean Bar) --- */
    footer.bottom-bar {{
      position: absolute;
      bottom: calc(12px + env(safe-area-inset-bottom, 0px));
      left: 50%;
      transform: translateX(-50%);
      width: min(680px, calc(100vw - 20px));
      z-index: 20;
      display: flex;
      flex-direction: column;
      gap: 9px;
    }}
    .mode-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }}
    .mode-pills {{
      display: inline-flex;
      background: var(--glass);
      backdrop-filter: blur(14px);
      border: 1px solid var(--glass-border);
      border-radius: 16px;
      padding: 4px;
      box-shadow: 0 8px 24px rgba(0,0,0,0.35);
    }}
    .mode-pill {{
      background: transparent;
      border: none;
      color: var(--muted);
      padding: 8px 17px;
      border-radius: 12px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s;
    }}
    .mode-pill.active {{
      background: var(--accent);
      color: #0f172a;
      font-weight: 700;
    }}
    .action-dock-clean {{
      display: grid;
      grid-template-columns: 1fr 1.35fr;
      gap: 10px;
      background: var(--glass);
      backdrop-filter: blur(14px);
      border: 1px solid var(--glass-border);
      border-radius: 20px;
      padding: 8px;
      box-shadow: 0 12px 32px rgba(0,0,0,0.45);
    }}
    .big-action-btn {{
      border: none;
      border-radius: 14px;
      padding: 12px 15px;
      font-size: 0.94rem;
      font-weight: 700;
      cursor: pointer;
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      transition: all 0.15s;
    }}
    .btn-dock {{
      background: rgba(15, 23, 42, 0.75);
      color: var(--text);
      border: 1px solid var(--glass-border);
    }}
    .btn-dock:hover {{ border-color: var(--accent); }}
    .btn-clean {{
      background: linear-gradient(135deg, #38bdf8, #0284c7);
      color: #0f172a;
    }}
    .btn-clean.cleaning {{
      background: linear-gradient(135deg, #f59e0b, #d97706);
      color: #fff;
    }}

    /* --- SLIDE-OUT MAP EDITOR DRAWER --- */
    .drawer-backdrop {{
      position: fixed;
      inset: 0;
      background: rgba(0,0,0,0.45);
      z-index: 30;
      display: none;
    }}
    .drawer-backdrop.open {{ display: block; }}
    aside.editor-drawer {{
      position: fixed;
      top: 0;
      right: 0;
      width: min(390px, 92vw);
      height: 100%;
      background: #1e293b;
      border-left: 1px solid rgba(255,255,255,0.12);
      z-index: 35;
      transform: translateX(100%);
      transition: transform 0.25s cubic-bezier(0.16, 1, 0.3, 1);
      padding: 16px 16px calc(24px + env(safe-area-inset-bottom, 0px));
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
      box-shadow: -12px 0 40px rgba(0,0,0,0.6);
    }}
    aside.editor-drawer.open {{ transform: translateX(0); }}
    .drawer-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid rgba(255,255,255,0.1);
      padding-bottom: 10px;
    }}
    .drawer-card {{
      background: rgba(15, 23, 42, 0.55);
      border: 1px solid rgba(255,255,255,0.1);
      border-radius: 12px;
      padding: 12px;
    }}
    .drawer-card h3 {{
      margin: 0 0 8px 0;
      font-size: 0.78rem;
      text-transform: uppercase;
      color: var(--muted);
      letter-spacing: 0.05em;
    }}
    .tool-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 6px;
    }}
    .drawer-btn {{
      background: #0f172a;
      color: var(--text);
      border: 1px solid rgba(255,255,255,0.14);
      border-radius: 8px;
      padding: 8px 10px;
      font-size: 0.8rem;
      cursor: pointer;
      font-weight: 600;
    }}
    .drawer-btn.active {{
      background: var(--warning);
      color: #451a03;
      border-color: var(--warning);
    }}
    .zone-item {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 6px 9px;
      margin-bottom: 5px;
      border-radius: 8px;
      border: 1px solid rgba(255,255,255,0.1);
      font-size: 0.8rem;
    }}
    .zone-item.selected {{
      border-color: var(--warning);
      background: rgba(245, 158, 11, 0.18);
    }}
    .badge {{
      display: inline-block;
      padding: 2px 6px;
      border-radius: 4px;
      font-size: 0.7rem;
      font-weight: 700;
      margin-right: 6px;
    }}
    .badge-nogo {{ background: rgba(239, 68, 68, 0.25); color: #fca5a5; border: 1px solid #ef4444; }}
    .badge-nomop {{ background: rgba(59, 130, 246, 0.25); color: #93c5fd; border: 1px solid #3b82f6; }}
    .badge-wall {{ background: rgba(245, 158, 11, 0.25); color: #fcd34d; border: 1px solid #f59e0b; }}
    .danger-sm {{
      background: rgba(239, 68, 68, 0.18);
      color: #fca5a5;
      border: 1px solid rgba(239, 68, 68, 0.45);
      border-radius: 6px;
      padding: 4px 8px;
      font-size: 0.74rem;
      cursor: pointer;
    }}
    .danger-sm:hover {{ background: var(--danger); color: #fff; }}
    .warn-full-btn {{
      width: 100%;
      background: var(--warning);
      color: #451a03;
      border: none;
      border-radius: 9px;
      padding: 10px;
      font-weight: 700;
      font-size: 0.85rem;
      cursor: pointer;
      margin-top: 8px;
    }}

    /* Toast & Helper Banner */
    #toast {{
      position: fixed;
      top: 132px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(15, 23, 42, 0.94);
      border: 1px solid var(--accent);
      color: #fff;
      padding: 8px 16px;
      border-radius: 12px;
      font-size: 0.84rem;
      font-weight: 600;
      z-index: 40;
      display: none;
      box-shadow: 0 8px 24px rgba(0,0,0,0.45);
    }}
  </style>
</head>
<body>

  <!-- TOP HERO STATUS BAR -->
  <header class="hero">
    <div class="hero-top">
      <div class="left-nav">
        <button id="btn-back" class="back-btn" title="Zpět do Home Assistantu">‹</button>
        <select id="floor-select" class="floor-pill" title="Přepnout patro"></select>
      </div>
      <div class="title-center">
        <h1 id="vac-title">Roborock S6</h1>
        <div class="status-subtitle">
          <span class="status-dot" id="status-dot"></span>
          <span id="status-text">Nabito (V doku)</span>
        </div>
      </div>
      <div class="right-nav">
        <button id="btn-ha-info" class="icon-btn-top" title="Nastavení a historie entity v Home Assistantu">ⓘ</button>
        <button id="btn-open-editor" class="icon-btn-top" title="Editor mapy, rutin, ovládání a údržby">
          ⚙️ Editor
        </button>
      </div>
    </div>

    <div class="metrics-grid">
      <div class="metric-box">
        <div><span class="metric-val" id="val-area">0.0</span><span class="metric-unit">m²</span></div>
        <div class="metric-label">Plocha úklidu</div>
      </div>
      <div class="metric-box">
        <div><span class="metric-val" id="val-battery">100</span><span class="metric-unit">%</span></div>
        <div class="metric-label">Baterie</div>
      </div>
      <div class="metric-box">
        <div><span class="metric-val" id="val-time">0</span><span class="metric-unit">min</span></div>
        <div class="metric-label">Doba úklidu</div>
      </div>
    </div>
  </header>

  <div id="toast"></div>

  <!-- FULLSCREEN INTERACTIVE MAP (CROPPED TO BUILDING BOUNDING BOX) -->
  <main class="map-viewport">
    <div id="canvas-wrap">
      <canvas id="map-canvas"></canvas>
      <div id="empty-map-card" style="display:none;background:var(--glass);border:1px solid var(--glass-border);border-radius:20px;padding:28px;max-width:420px;text-align:center;box-shadow:0 16px 40px rgba(0,0,0,0.5);">
        <div style="font-size:2.4rem;margin-bottom:10px;">🗺️</div>
        <h2 style="margin:0 0 8px 0;font-size:1.1rem;">Mapa zatím není v lokální cache</h2>
        <p style="font-size:0.84rem;color:var(--muted);line-height:1.45;margin:0 0 18px 0;">
          Ovládání vysavače, výběr sacího výkonu i telemetrie fungují 100% lokálně ihned. Pro zobrazení interaktivní mapy klikněte na tlačítko níže pro stažení prvního snímku mapy z vysavače.
        </p>
        <button id="btn-empty-fetch" class="big-action-btn btn-clean" style="width:100%;">
          🔄 Stáhnout mapu z vysavače
        </button>
      </div>
    </div>
  </main>

  <!-- LEFT FLOATING ZOOM CONTROLS -->
  <div class="zoom-stack">
    <button id="btn-zoom-in" class="fab-btn" title="Přiblížit mapu">＋</button>
    <button id="btn-zoom-out" class="fab-btn" title="Oddálit mapu">－</button>
    <button id="btn-zoom-reset" class="fab-btn" title="Obnovit zobrazení">⟲</button>
  </div>

  <!-- RIGHT FLOATING QUICK BUTTONS (Pin & Go, Fan Speed, Repeat Passes) -->
  <div class="fab-stack">
    <button id="fab-goto" class="fab-btn" title="Pin & Go – Dojet na vybrané místo v mapě">
      📍
    </button>
    <button id="fab-repeat" class="fab-btn" title="Počet průjezdů (1× / 2× křížově / 3×)">
      🔁
      <span class="fab-badge" id="repeat-badge">1×</span>
    </button>
    <div style="position:relative;">
      <button id="fab-fan" class="fab-btn" title="Nastavit výkon sání">
        🌀
      </button>
      <div class="fan-popover" id="fan-popover">
        <button class="fan-opt" data-fan="Quiet"><span>🔉 Tichý</span><span>101</span></button>
        <button class="fan-opt active" data-fan="Balanced"><span>⚖️ Vyvážený</span><span>102</span></button>
        <button class="fan-opt" data-fan="Turbo"><span>🌪️ Turbo</span><span>103</span></button>
        <button class="fan-opt" data-fan="Max"><span>⚡ Max</span><span>104</span></button>
        <button class="fan-opt" data-fan="Gentle"><span>💧 Jemný / Mop</span><span>105</span></button>
      </div>
    </div>
  </div>

  <!-- BOTTOM BAR (Sequence Bar + Mode Tabs + Dock / Clean Bar) -->
  <footer class="bottom-bar">
    <div id="sequence-bar" class="sequence-bar" style="display:none;"></div>
    <div class="mode-row">
      <div class="mode-pills" id="mode-pills">
        <button class="mode-pill active" data-mode="full">Celé patro</button>
        <button class="mode-pill" data-mode="rooms">Místnosti</button>
        <button class="mode-pill" data-mode="zone">Zóna</button>
      </div>
      <button id="btn-quick-refresh" class="icon-btn-top" title="Stáhnout čerstvý snímek mapy z vysavače">
        🔄 Mapa
      </button>
    </div>

    <div class="action-dock-clean">
      <button id="btn-dock" class="big-action-btn btn-dock">
        <span>🔌</span><span id="dock-label">Do doku</span>
      </button>
      <button id="btn-clean" class="big-action-btn btn-clean">
        <span id="clean-icon">🧹</span><span id="clean-label">Uklidit celé patro</span>
      </button>
    </div>
  </footer>

  <!-- SLIDE-OUT MAP EDITOR DRAWER -->
  <div class="drawer-backdrop" id="drawer-backdrop"></div>
  <aside class="editor-drawer" id="editor-drawer">
    <div class="drawer-header">
      <h2 style="margin:0;font-size:1rem;color:var(--accent);">⚙️ Ovládání &amp; Editor</h2>
      <button id="btn-close-editor" class="drawer-btn">✕ Zavřít</button>
    </div>

    <div class="drawer-tabs" id="drawer-tabs">
      <button class="drawer-tab active" data-tab="map">🗺️ Mapa</button>
      <button class="drawer-tab" data-tab="routines">⚡ Rutiny</button>
      <button class="drawer-tab" data-tab="control">🕹️ Ovládání</button>
      <button class="drawer-tab" data-tab="maintenance">🔧 Údržba</button>
    </div>

    <div class="drawer-pane active" data-pane="map">
      <div class="drawer-card">
        <h3>1. Kreslení do mapy</h3>
        <div style="font-size:0.75rem;color:var(--muted);margin-bottom:8px;">
          Zvolte nástroj a tažením v mapě nakreslete novou zónu, zeď nebo dělicí čáru místnosti:
        </div>
        <div class="tool-grid" id="editor-tools">
          <button class="drawer-btn" data-etool="nogo">🚫 + No-Go zóna</button>
          <button class="drawer-btn" data-etool="nomop">💧 + No-Mop zóna</button>
          <button class="drawer-btn" data-etool="wall">🧱 + Virtuální zeď</button>
          <button class="drawer-btn" data-etool="split">✂️ Rozdělit místnost</button>
        </div>
        <div id="editor-pending-box"></div>
      </div>

      <div class="drawer-card">
        <h3>2. Uložené zóny a zdi na tomto patře</h3>
        <div style="font-size:0.74rem;color:var(--muted);margin-bottom:8px;">
          Kliknutím na řádek zónu v mapě rozsvítíte žlutě, tlačítkem 🗑️ ji smažete:
        </div>
        <div id="restrictions-list"></div>
        <button id="btn-save-restrictions" class="warn-full-btn" style="display:none;">
          💾 Uložit změny zón do vysavače (save_map)
        </button>
      </div>

      <div class="drawer-card">
        <h3>3. Sloučení místností</h3>
        <div style="font-size:0.75rem;color:var(--muted);margin-bottom:6px;">
          V režimu <strong>Místnosti</strong> vyberte na mapě 2 sousední místnosti a klikněte zde:
        </div>
        <button id="btn-merge-rooms" class="drawer-btn" style="width:100%;">
          🔗 Sloučit 2 vybrané místnosti (merge_segment)
        </button>
      </div>

      <div class="drawer-card">
        <h3>4. Názvy patra a místností</h3>
        <div class="rename-row">
          <input id="rename-floor-input" class="drawer-input" type="text" placeholder="Název patra..." />
          <button id="btn-rename-floor" class="primary-sm">💾 Patro</button>
        </div>
        <div id="rename-rooms-list"></div>
      </div>

      <div class="drawer-card">
        <h3>5. Správa pater &amp; Rychlé akce</h3>
        <div style="display:flex;flex-direction:column;gap:6px;">
          <button id="btn-locate-vac" class="drawer-btn">🔊 Kde jsi? (Zvuková lokalizace)</button>
          <button id="btn-new-mapping" class="drawer-btn">🗺️ Spustit mapování nového patra</button>
          <div style="display:flex;gap:6px;margin-top:4px;">
            <button id="btn-delete-floor" class="danger-sm" style="flex:1;padding:7px;">🗑️ Smazat patro</button>
            <button id="btn-reset-map" class="danger-sm" style="flex:1;padding:7px;">⚠️ Reset mapy</button>
          </div>
        </div>
      </div>
    </div>

    <div class="drawer-pane" data-pane="routines">
      <div class="drawer-card">
        <h3>Rychlé rutiny (Presets)</h3>
        <div id="presets-list" style="margin-bottom:8px;"></div>
        <div style="font-size:0.74rem;color:var(--muted);margin-bottom:6px;">
          Uložit aktuálně zvolený režim (patro / vybrané místnosti / zónu):
        </div>
        <div style="display:flex;flex-direction:column;gap:6px;">
          <input id="preset-name-input" class="drawer-input" type="text" placeholder="Název rutiny (např. Kuchyně po vaření)" />
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            <select id="preset-fan-select" class="drawer-select">
              <option value="">Výchozí výkon</option>
              <option value="101">Tichý (101)</option>
              <option value="102">Vyvážený (102)</option>
              <option value="103">Turbo (103)</option>
              <option value="104">Max (104)</option>
              <option value="105">Jemný (105)</option>
            </select>
            <select id="preset-repeat-select" class="drawer-select">
              <option value="1">1× průjezd</option>
              <option value="2">2× průjezdy</option>
              <option value="3">3× průjezdy</option>
            </select>
          </div>
          <button id="btn-save-preset" class="primary-sm" style="width:100%;">💾 Uložit jako rutinu</button>
        </div>
      </div>

      <div class="drawer-card">
        <h3>Plánované časovače ve vysavači</h3>
        <div id="timers-list" style="margin-bottom:8px;"></div>
        <div style="display:flex;flex-direction:column;gap:6px;">
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            <input id="timer-time-input" class="drawer-input" type="time" value="09:00" />
            <select id="timer-scope-select" class="drawer-select">
              <option value="full">Celé patro</option>
              <option value="rooms">Vybrané místnosti</option>
            </select>
          </div>
          <div class="day-pills" id="timer-days">
            <button type="button" class="day-pill active" data-day="1">Po</button>
            <button type="button" class="day-pill active" data-day="2">Út</button>
            <button type="button" class="day-pill active" data-day="3">St</button>
            <button type="button" class="day-pill active" data-day="4">Čt</button>
            <button type="button" class="day-pill active" data-day="5">Pá</button>
            <button type="button" class="day-pill" data-day="6">So</button>
            <button type="button" class="day-pill" data-day="0">Ne</button>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">
            <select id="timer-fan-select" class="drawer-select">
              <option value="">Aktuální sání</option>
              <option value="101">Tichý (101)</option>
              <option value="102">Vyvážený (102)</option>
              <option value="103">Turbo (103)</option>
              <option value="104">Max (104)</option>
            </select>
            <select id="timer-repeat-select" class="drawer-select">
              <option value="1">1× průjezd</option>
              <option value="2">2× průjezdy</option>
              <option value="3">3× průjezdy</option>
            </select>
          </div>
          <button id="btn-add-timer" class="primary-sm" style="width:100%;">⏰ Přidat časovač do vysavače</button>
        </div>
      </div>
    </div>

    <div class="drawer-pane" data-pane="control">
      <div class="drawer-card">
        <h3>Ruční řízení vysavače (Joystick / D-pad)</h3>
        <div style="font-size:0.74rem;color:var(--muted);margin-bottom:8px;">
          Užitečné např. pro vyjetí zpod nábytku nebo k odpadkovému koši:
        </div>
        <button id="btn-rc-toggle" class="drawer-btn" style="width:100%;">🕹️ Spustit ruční řízení</button>
        <div class="dpad-grid">
          <div></div>
          <button class="dpad-btn" id="rc-fwd" title="Vpřed">▲</button>
          <div></div>
          <button class="dpad-btn" id="rc-left" title="Otočit doleva">◄</button>
          <button class="dpad-btn" id="rc-stop" title="Zastavit">■</button>
          <button class="dpad-btn" id="rc-right" title="Otočit doprava">►</button>
          <div></div>
          <button class="dpad-btn" id="rc-back" title="Dozadu">▼</button>
          <div></div>
        </div>
        <button id="btn-locate-ctrl" class="drawer-btn" style="width:100%;margin-top:8px;">🔊 Kde jsi? (Zvuková lokalizace)</button>
      </div>
    </div>

    <div class="drawer-pane" data-pane="maintenance">
      <div class="drawer-card">
        <h3>Spotřební materiál</h3>
        <div id="consumables-list">
          <div style="font-size:0.78rem;color:var(--muted);">Načítám údaje údržby...</div>
        </div>
      </div>
      <div class="drawer-card">
        <h3>Poslední úklidy &amp; Statistiky</h3>
        <div id="history-summary" style="font-size:0.78rem;color:var(--accent);margin-bottom:8px;"></div>
        <div id="history-list">
          <div style="font-size:0.78rem;color:var(--muted);">Načítám historii úklidů...</div>
        </div>
      </div>
    </div>
  </aside>

  <script>
    const FLOORS = {floors_json};
    const VACUUM_ENTITY_ID = {vacuum_entity_id_json};
    const FLOOR_SELECT_ENTITY_ID = {floor_select_entity_id_json};
    let currentSlot = "{default_slot}";
    let currentMode = "full";
    let repeatCount = 1;
    let selectedRooms = [];
    let gotoPoint = null;
    let dragStart = null;
    let dragCurrent = null;
    let isPointerDragging = false;
    let selectedRestriction = null;
    let restrictionsDirty = false;
    let viewScale = 1.0;
    let viewPanX = 0;
    let viewPanY = 0;
    const activePointers = new Map();
    let pinchStartDist = 0;
    let pinchStartScale = 1.0;
    let panStartPt = null;
    let panMoved = false;
    let rcActive = false;
    let rcSeqnum = 1;
    let liveAppState = {{
      consumables: [],
      clean_summary: {{ clean_count: 0, clean_area_m2: 0, clean_time_hours: 0 }},
      recent_records: [],
      timers: [],
      presets: [],
    }};
    let liveVacuumState = {{
      isCleaning: false,
      isPaused: false,
      isDocked: true,
      stateText: "Nabito (V doku)",
      fanSpeed: "Balanced",
      robotMm: null,
      chargerMm: null,
      pathMm: [],
      predictedPathMm: [],
    }};
    let baseImg = new Image();

    const canvas = document.getElementById("map-canvas");
    const ctx = canvas.getContext("2d");
    const floorSelect = document.getElementById("floor-select");
    const toastEl = document.getElementById("toast");
    const cleanBtn = document.getElementById("btn-clean");
    const cleanLabel = document.getElementById("clean-label");
    const cleanIcon = document.getElementById("clean-icon");
    const dockBtn = document.getElementById("btn-dock");
    const dockLabel = document.getElementById("dock-label");
    const restrictionsListEl = document.getElementById("restrictions-list");
    const btnSaveRestrictions = document.getElementById("btn-save-restrictions");
    const editorPendingBox = document.getElementById("editor-pending-box");
    const sequenceBarEl = document.getElementById("sequence-bar");

    document.getElementById("btn-ha-info").onclick = () => {{
      try {{
        if (window.parent && window.parent !== window) {{
          window.parent.postMessage(
            {{ type: "local_roborock_open_native_more_info", entityId: VACUUM_ENTITY_ID }},
            "*"
          );
          return;
        }}
      }} catch (e) {{}}
    }};

    // Back button closes overlay modal or returns to previous Home Assistant screen
    document.getElementById("btn-back").onclick = () => {{
      try {{
        if (window.parent && window.parent !== window) {{
          window.parent.postMessage("local_roborock_close_modal", "*");
          const modal = window.parent.document.getElementById("local-roborock-fullscreen-modal");
          if (modal) {{
            modal.remove();
            return;
          }}
        }}
      }} catch (e) {{}}
      if (window.history.length > 1) {{
        window.history.back();
      }} else {{
        window.top.location.href = "/";
      }}
    }};

    function getParentHass() {{
      try {{
        if (window.parent && window.parent !== window) {{
          const ha = window.parent.document.querySelector("home-assistant");
          if (ha && ha.hass) return ha.hass;
        }}
      }} catch (e) {{}}
      return null;
    }}

    function getHaOrigin() {{
      try {{
        if (window.location && window.location.origin && window.location.origin !== "null") {{
          return window.location.origin;
        }}
      }} catch (e) {{}}
      try {{
        if (
          window.parent &&
          window.parent.location &&
          window.parent.location.origin &&
          window.parent.location.origin !== "null"
        ) {{
          return window.parent.location.origin;
        }}
      }} catch (e) {{}}
      return "";
    }}

    function reloadMapUi() {{
      try {{
        if (window.parent && window.parent !== window) {{
          window.parent.postMessage("local_roborock_reload_modal", "*");
          return;
        }}
      }} catch (e) {{}}
      window.location.reload();
    }}

    function getHaAccessToken() {{
      const parentHass = getParentHass();
      if (parentHass && parentHass.auth && parentHass.auth.data && parentHass.auth.data.access_token) {{
        return parentHass.auth.data.access_token;
      }}
      for (const win of [window, window.parent]) {{
        try {{
          if (!win) continue;
          const raw = win.localStorage.getItem("hassTokens");
          if (raw) {{
            const parsed = JSON.parse(raw);
            if (parsed && parsed.access_token) return parsed.access_token;
          }}
        }} catch (e) {{}}
      }}
      return null;
    }}

    function showToast(msg, isError = false) {{
      toastEl.style.display = "block";
      toastEl.style.borderColor = isError ? "#ef4444" : "#38bdf8";
      toastEl.style.color = isError ? "#fca5a5" : "#f8fafc";
      toastEl.textContent = msg;
      clearTimeout(window._toastTimer);
      window._toastTimer = setTimeout(() => {{ toastEl.style.display = "none"; }}, 4200);
    }}

    async function callHaService(domain, service, data) {{
      const parentHass = getParentHass();
      if (parentHass && typeof parentHass.callService === "function") {{
        try {{
          await parentHass.callService(domain, service, data);
          setTimeout(pollLiveVacuumState, 800);
          return true;
        }} catch (err) {{
          const msg = err && err.message ? err.message : String(err);
          showToast(`Chyba příkazu: ${{msg}}`, true);
          return false;
        }}
      }}
      const token = getHaAccessToken();
      if (!token) {{
        showToast("Otevřete mapu uvnitř Home Assistantu pro přímé ovládání.", true);
        return false;
      }}
      try {{
        const origin = getHaOrigin();
        const resp = await fetch(`${{origin}}/api/services/${{domain}}/${{service}}`, {{
          method: "POST",
          headers: {{
            "Authorization": `Bearer ${{token}}`,
            "Content-Type": "application/json",
          }},
          body: JSON.stringify(data),
        }});
        if (!resp.ok) {{
          showToast(`Chyba příkazu (${{resp.status}})`, true);
          return false;
        }}
        setTimeout(pollLiveVacuumState, 800);
        return true;
      }} catch (err) {{
        showToast(`Chyba spojení: ${{err}}`, true);
        return false;
      }}
    }}

    async function pollLiveVacuumState() {{
      let vac = null;
      const parentHass = getParentHass();
      if (parentHass && parentHass.states) {{
        vac = parentHass.states[VACUUM_ENTITY_ID] || Object.values(parentHass.states).find(
          s => s.entity_id && s.entity_id.startsWith("vacuum.") && s.attributes && (
            s.attributes.local_roborock_entry_id !== undefined ||
            s.attributes.roborock_state !== undefined
          )
        ) || null;
      }}
      if (!vac) {{
        const token = getHaAccessToken();
        if (!token) return;
        try {{
          const origin = getHaOrigin();
          const resp = await fetch(`${{origin}}/api/states`, {{
            headers: {{ "Authorization": `Bearer ${{token}}` }},
          }});
          if (!resp.ok) return;
          const states = await resp.json();
          vac = states.find(s => s.entity_id === VACUUM_ENTITY_ID) || states.find(
            s => s.entity_id && s.entity_id.startsWith("vacuum.") && s.attributes && (
              s.attributes.local_roborock_entry_id !== undefined ||
              s.attributes.roborock_state !== undefined
            )
          ) || null;
        }} catch (e) {{
          return;
        }}
      }}
      if (!vac) return;
      try {{

        const attrs = vac.attributes;
        if (attrs.friendly_name) {{
          document.getElementById("vac-title").textContent = attrs.friendly_name;
        }}
        const bat = attrs.battery_level !== undefined ? attrs.battery_level : 100;
        const area = attrs.clean_area_m2 !== undefined ? attrs.clean_area_m2 : 0;
        const timeMin = attrs.clean_time_min !== undefined ? Math.round(attrs.clean_time_min) : 0;

        document.getElementById("val-area").textContent = area;
        document.getElementById("val-battery").textContent = bat;
        document.getElementById("val-time").textContent = timeMin;

        const rState = attrs.roborock_state || vac.state;
        const isPaused = vac.state === "paused" || attrs.roborock_state_code === 10;
        const isDocked = vac.state === "docked";
        const isReturning = !isPaused && !isDocked && (vac.state === "returning" || Boolean(attrs.in_returning));
        const isCleaning = !isPaused && !isDocked && !isReturning && vac.state === "cleaning";

        liveVacuumState.isCleaning = isCleaning;
        liveVacuumState.isPaused = isPaused;
        liveVacuumState.isDocked = isDocked;

        const dot = document.getElementById("status-dot");
        const stText = document.getElementById("status-text");
        if (isCleaning) {{
          stText.textContent = `Uklízí (${{rState}})`;
          stText.style.color = "#38bdf8";
          dot.style.background = "#38bdf8";
        }} else if (isReturning) {{
          stText.textContent = "Návrat do doku";
          stText.style.color = "#f59e0b";
          dot.style.background = "#f59e0b";
        }} else if (isPaused) {{
          stText.textContent = "Pozastaveno";
          stText.style.color = "#f59e0b";
          dot.style.background = "#f59e0b";
        }} else if (isDocked) {{
          stText.textContent = bat >= 100 ? "Nabito (V doku)" : `Nabíjení (${{bat}} %)`;
          stText.style.color = "#10b981";
          dot.style.background = "#10b981";
        }} else {{
          stText.textContent = rState;
          stText.style.color = "#94a3b8";
          dot.style.background = "#94a3b8";
        }}

        if (attrs.fan_speed) {{
          liveVacuumState.fanSpeed = attrs.fan_speed;
          document.querySelectorAll(".fan-opt").forEach(btn => {{
            btn.classList.toggle("active", btn.dataset.fan.toLowerCase() === String(attrs.fan_speed).toLowerCase());
          }});
        }}

        const activeSlot = String(attrs.active_map_slot !== undefined ? attrs.active_map_slot : currentSlot);
        if (activeSlot === currentSlot) {{
          if (Array.isArray(attrs.robot_mm) && attrs.robot_mm.length >= 2) {{
            liveVacuumState.robotMm = {{
              x: attrs.robot_mm[0],
              y: attrs.robot_mm[1],
              angle: attrs.robot_mm[2] || 0,
            }};
          }}
          if (Array.isArray(attrs.charger_mm) && attrs.charger_mm.length >= 2) {{
            liveVacuumState.chargerMm = {{ x: attrs.charger_mm[0], y: attrs.charger_mm[1] }};
          }}
          if (Array.isArray(attrs.path_mm)) {{
            liveVacuumState.pathMm = attrs.path_mm;
          }}
          if (Array.isArray(attrs.predicted_path_mm)) {{
            liveVacuumState.predictedPathMm = attrs.predicted_path_mm;
          }}
          renderCanvas();
        }}

        updateBottomBarLabels();
      }} catch (e) {{}}
    }}

    // --- Full-map pixel <-> Millimeter conversion ---
    function pxToMm(f, fullPx, fullPy) {{
      const relY = (f.height - 1) - fullPy;
      const xMm = Math.round((fullPx + f.left) * 50.0);
      const yMm = Math.round((relY + f.top) * 50.0);
      return [xMm, yMm];
    }}

    function mmToPx(f, xMm, yMm) {{
      const relX = (xMm / 50.0) - f.left;
      const relY = (yMm / 50.0) - f.top;
      const screenY = (f.height - 1) - relY;
      return [relX, screenY];
    }}

    function rectToQuad(x1, y1, x2, y2) {{
      const minX = Math.min(x1, x2), maxX = Math.max(x1, x2);
      const minY = Math.min(y1, y2), maxY = Math.max(y1, y2);
      return [minX, maxY, maxX, maxY, maxX, minY, minX, minY];
    }}

    function quadBounds(q) {{
      const xs = [q[0], q[2], q[4], q[6]];
      const ys = [q[1], q[3], q[5], q[7]];
      return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    }}

    function hitTestRoom(f, fullPx, fullPy) {{
      const ix = Math.floor(fullPx);
      const iy = Math.floor(fullPy);
      for (const [segId, r] of Object.entries(f.rooms)) {{
        for (const [rx, ry, rw, rh] of r.runs) {{
          if (ix >= rx && ix <= rx + rw && iy >= ry && iy <= ry + rh) {{
            return parseInt(segId, 10);
          }}
        }}
      }}
      return null;
    }}

    function initApp() {{
      const keys = Object.keys(FLOORS);
      if (keys.length === 0) {{
        canvas.style.display = "none";
        floorSelect.style.display = "none";
        document.getElementById("empty-map-card").style.display = "block";
        document.getElementById("btn-empty-fetch").onclick = async () => {{
          showToast("Stahuji první mapu z vysavače...");
          const ok = await callHaService("local_roborock", "refresh_map", {{ entity_id: VACUUM_ENTITY_ID }});
          if (ok) setTimeout(reloadMapUi, 2500);
        }};
        pollLiveVacuumState();
        fetchLocalRoborockState();
        setInterval(pollLiveVacuumState, 3000);
        return;
      }}
      floorSelect.innerHTML = "";
      for (const [slot, f] of Object.entries(FLOORS)) {{
        const opt = document.createElement("option");
        opt.value = slot;
        opt.textContent = `${{f.name}}`;
        if (slot === currentSlot) opt.selected = true;
        floorSelect.appendChild(opt);
      }}
      loadFloor(currentSlot);
      pollLiveVacuumState();
      fetchLocalRoborockState();
      setInterval(pollLiveVacuumState, 3000);
    }}

    function applyCanvasTransform() {{
      viewScale = Math.max(1.0, Math.min(4.0, viewScale));
      if (viewScale <= 1.02) {{
        viewScale = 1.0;
        viewPanX = 0;
        viewPanY = 0;
      }}
      canvas.style.transformOrigin = "center center";
      canvas.style.transform = `translate(${{viewPanX}}px, ${{viewPanY}}px) scale(${{viewScale}})`;
    }}

    function resetCanvasView() {{
      viewScale = 1.0;
      viewPanX = 0;
      viewPanY = 0;
      applyCanvasTransform();
    }}

    function renderSequenceBar() {{
      if (!sequenceBarEl) return;
      if (selectedRooms.length === 0) {{
        sequenceBarEl.style.display = "none";
        sequenceBarEl.innerHTML = "";
        return;
      }}
      const f = FLOORS[currentSlot];
      sequenceBarEl.style.display = "flex";
      sequenceBarEl.innerHTML = "";
      selectedRooms.forEach((segId, idx) => {{
        if (idx > 0) {{
          const arr = document.createElement("span");
          arr.className = "seq-arrow";
          arr.textContent = "→";
          sequenceBarEl.appendChild(arr);
        }}
        const r = f && f.rooms ? f.rooms[String(segId)] : null;
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "seq-chip";
        const num = document.createElement("span");
        num.className = "seq-num";
        num.textContent = String(idx + 1);
        const lbl = document.createElement("span");
        lbl.textContent = `${{r ? r.name : "Místnost " + segId}} ✕`;
        chip.appendChild(num);
        chip.appendChild(lbl);
        chip.onclick = () => {{
          selectedRooms.splice(idx, 1);
          renderCanvas();
          updateBottomBarLabels();
        }};
        sequenceBarEl.appendChild(chip);
      }});
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "danger-sm";
      clearBtn.textContent = "Zrušit vše";
      clearBtn.onclick = () => {{
        selectedRooms = [];
        renderCanvas();
        updateBottomBarLabels();
      }};
      sequenceBarEl.appendChild(clearBtn);
    }}

    function renderRenameTab() {{
      const f = FLOORS[currentSlot];
      const floorInput = document.getElementById("rename-floor-input");
      const listEl = document.getElementById("rename-rooms-list");
      if (!f || !floorInput || !listEl) return;
      floorInput.value = f.name || "";
      listEl.innerHTML = "";
      Object.values(f.rooms || {{}}).forEach((r) => {{
        const row = document.createElement("div");
        row.className = "rename-row";
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "drawer-input";
        inp.value = r.name || "";
        inp.placeholder = `Místnost ${{r.id}}`;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "primary-sm";
        btn.textContent = "💾";
        btn.title = `Uložit název místnosti ID ${{r.id}}`;
        btn.onclick = async () => {{
          const newName = inp.value.trim();
          if (!newName) return;
          const ok = await callHaService("local_roborock", "rename_room", {{
            entity_id: VACUUM_ENTITY_ID,
            floor: parseInt(currentSlot, 10),
            segment_id: r.id,
            name: newName,
          }});
          if (ok) {{
            r.name = newName;
            renderCanvas();
            renderSequenceBar();
            showToast(`Místnost přejmenována na "${{newName}}"`);
          }}
        }};
        row.appendChild(inp);
        row.appendChild(btn);
        listEl.appendChild(row);
      }});
    }}

    const CONSUMABLE_LABELS = {{
      main_brush_work_time: "Hlavní kartáč (300 h)",
      side_brush_work_time: "Boční kartáč (200 h)",
      filter_work_time: "HEPA filtr (150 h)",
      filter_element_work_time: "Vodní filtr mopu (100 h)",
      sensor_dirty_time: "Čištění senzorů (30 h)",
    }};

    function renderMaintenanceTab() {{
      const consEl = document.getElementById("consumables-list");
      const sumEl = document.getElementById("history-summary");
      const histEl = document.getElementById("history-list");
      if (!consEl || !sumEl || !histEl) return;

      const items = liveAppState.consumables || [];
      if (items.length === 0) {{
        consEl.innerHTML = `<div style="font-size:0.78rem;color:var(--muted);">Žádná data spotřebního materiálu.</div>`;
      }} else {{
        consEl.innerHTML = "";
        items.forEach((c) => {{
          const pct = Math.max(0, Math.min(100, Number(c.remaining_percent || 0)));
          const color = pct > 35 ? "#10b981" : (pct > 15 ? "#f59e0b" : "#ef4444");
          const card = document.createElement("div");
          card.className = "cons-card";
          const top = document.createElement("div");
          top.className = "cons-top";
          const lbl = document.createElement("span");
          lbl.textContent = `${{CONSUMABLE_LABELS[c.key] || c.key}} · ${{c.remaining_hours}} h (${{pct}} %)`;
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "danger-sm";
          btn.textContent = "↺ Reset";
          btn.onclick = async () => {{
            if (!confirm(`Vynulovat počitadlo "${{CONSUMABLE_LABELS[c.key] || c.key}}"?`)) return;
            const ok = await callHaService("local_roborock", "reset_consumable", {{
              entity_id: VACUUM_ENTITY_ID,
              consumable: c.key,
            }});
            if (ok) {{
              showToast("Počitadlo údržby vynulováno.");
              setTimeout(fetchLocalRoborockState, 800);
            }}
          }};
          top.appendChild(lbl);
          top.appendChild(btn);
          const bg = document.createElement("div");
          bg.className = "cons-bar-bg";
          const fill = document.createElement("div");
          fill.className = "cons-bar-fill";
          fill.style.width = `${{pct}}%`;
          fill.style.background = color;
          bg.appendChild(fill);
          card.appendChild(top);
          card.appendChild(bg);
          consEl.appendChild(card);
        }});
      }}

      const cs = liveAppState.clean_summary || {{}};
      sumEl.textContent = `Celkem: ${{cs.clean_count || 0}} úklidů · ${{cs.clean_area_m2 || 0}} m² · ${{cs.clean_time_hours || 0}} h`;
      const recs = liveAppState.recent_records || [];
      if (recs.length === 0) {{
        histEl.innerHTML = `<div style="font-size:0.78rem;color:var(--muted);">Zatím bez záznamů úklidu.</div>`;
      }} else {{
        histEl.innerHTML = "";
        recs.forEach((rec) => {{
          const dt = rec.start_timestamp ? new Date(rec.start_timestamp * 1000).toLocaleString("cs-CZ") : "—";
          const row = document.createElement("div");
          row.className = "hist-row";
          const left = document.createElement("span");
          left.textContent = dt;
          const right = document.createElement("span");
          right.textContent = `${{rec.area_m2}} m² · ${{rec.duration_min}} min · ${{rec.completed ? "✓" : "⚠️"}}`;
          row.appendChild(left);
          row.appendChild(right);
          histEl.appendChild(row);
        }});
      }}
    }}

    function renderRoutinesTab() {{
      const pEl = document.getElementById("presets-list");
      const tEl = document.getElementById("timers-list");
      if (!pEl || !tEl) return;

      const presets = liveAppState.presets || [];
      if (presets.length === 0) {{
        pEl.innerHTML = `<div style="font-size:0.76rem;color:var(--muted);">Zatím žádné uložené rutiny.</div>`;
      }} else {{
        pEl.innerHTML = "";
        presets.forEach((p) => {{
          const row = document.createElement("div");
          row.className = "zone-item";
          const info = document.createElement("span");
          info.textContent = `${{p.name}} (Patro ${{p.floor_slot}}, ${{p.mode}}, ${{p.repeat}}×)`;
          const acts = document.createElement("div");
          acts.style.display = "flex";
          acts.style.gap = "4px";
          const runB = document.createElement("button");
          runB.type = "button";
          runB.className = "primary-sm";
          runB.textContent = "▶";
          runB.onclick = async () => {{
            const ok = await callHaService("local_roborock", "run_preset", {{
              entity_id: VACUUM_ENTITY_ID,
              preset_id: p.preset_id,
            }});
            if (ok) showToast(`Spouštím rutinu "${{p.name}}"`);
          }};
          const delB = document.createElement("button");
          delB.type = "button";
          delB.className = "danger-sm";
          delB.textContent = "🗑️";
          delB.onclick = async () => {{
            const ok = await callHaService("local_roborock", "delete_preset", {{
              entity_id: VACUUM_ENTITY_ID,
              preset_id: p.preset_id,
            }});
            if (ok) setTimeout(fetchLocalRoborockState, 500);
          }};
          acts.appendChild(runB);
          acts.appendChild(delB);
          row.appendChild(info);
          row.appendChild(acts);
          pEl.appendChild(row);
        }});
      }}

      const timers = liveAppState.timers || [];
      if (timers.length === 0) {{
        tEl.innerHTML = `<div style="font-size:0.76rem;color:var(--muted);">Ve vysavači nejsou žádné časovače.</div>`;
      }} else {{
        tEl.innerHTML = "";
        timers.forEach((t) => {{
          const row = document.createElement("div");
          row.className = "zone-item";
          const info = document.createElement("span");
          const segLabel = (t.segments && t.segments.length) ? ` · Místnosti [${{t.segments.join(",")}}]` : "";
          info.textContent = `${{t.cron}}${{segLabel}} (${{t.repeat || 1}}×)`;
          const acts = document.createElement("div");
          acts.style.display = "flex";
          acts.style.gap = "4px";
          const togB = document.createElement("button");
          togB.type = "button";
          togB.className = "primary-sm";
          togB.textContent = t.enabled ? "✓ Zap" : "Vyp";
          togB.onclick = async () => {{
            const ok = await callHaService("local_roborock", "toggle_timer", {{
              entity_id: VACUUM_ENTITY_ID,
              timer_id: t.timer_id,
              enabled: !t.enabled,
            }});
            if (ok) setTimeout(fetchLocalRoborockState, 600);
          }};
          const delB = document.createElement("button");
          delB.type = "button";
          delB.className = "danger-sm";
          delB.textContent = "🗑️";
          delB.onclick = async () => {{
            const ok = await callHaService("local_roborock", "delete_timer", {{
              entity_id: VACUUM_ENTITY_ID,
              timer_id: t.timer_id,
            }});
            if (ok) setTimeout(fetchLocalRoborockState, 600);
          }};
          acts.appendChild(togB);
          acts.appendChild(delB);
          row.appendChild(info);
          row.appendChild(acts);
          tEl.appendChild(row);
        }});
      }}
    }}

    async function fetchLocalRoborockState() {{
      const url = `/api/local_roborock/state?entity_id=${{encodeURIComponent(VACUUM_ENTITY_ID)}}&t=${{Date.now()}}`;
      try {{
        const parentHass = getParentHass();
        let resp;
        if (parentHass && typeof parentHass.fetchWithAuth === "function") {{
          resp = await parentHass.fetchWithAuth(url, {{ cache: "no-store" }});
        }} else {{
          const token = getHaAccessToken();
          if (!token) return;
          resp = await fetch(`${{getHaOrigin()}}${{url}}`, {{
            headers: {{ "Authorization": `Bearer ${{token}}` }},
            cache: "no-store",
          }});
        }}
        if (!resp.ok) return;
        liveAppState = await resp.json();
        renderMaintenanceTab();
        renderRoutinesTab();
      }} catch (e) {{}}
    }}

    function loadFloor(slot) {{
      if (!FLOORS[slot]) return;
      currentSlot = slot;
      selectedRooms = [];
      gotoPoint = null;
      dragStart = null;
      dragCurrent = null;
      isPointerDragging = false;
      selectedRestriction = null;
      restrictionsDirty = false;
      btnSaveRestrictions.style.display = "none";

      const f = FLOORS[slot];
      liveVacuumState.robotMm = f.robot;
      liveVacuumState.chargerMm = f.charger;
      liveVacuumState.pathMm = f.path || [];
      liveVacuumState.predictedPathMm = f.predicted_path || [];

      // Set canvas size to the tight auto-cropped bounding box!
      canvas.width = f.crop_w * f.scale;
      canvas.height = f.crop_h * f.scale;
      baseImg.onload = () => {{ renderCanvas(); }};
      baseImg.src = f.image_b64;
      resetCanvasView();
      renderRestrictionsList();
      renderRenameTab();
      updateBottomBarLabels();
    }}

    function updateBottomBarLabels() {{
      renderSequenceBar();
      dockLabel.textContent = liveVacuumState.isDocked ? "Nabito" : "Do doku";
      if (liveVacuumState.isCleaning) {{
        cleanBtn.classList.add("cleaning");
        cleanIcon.textContent = "⏸️";
        cleanLabel.textContent = "Pozastavit úklid";
        return;
      }}
      cleanBtn.classList.remove("cleaning");
      if (liveVacuumState.isPaused) {{
        cleanIcon.textContent = "▶️";
        cleanLabel.textContent = "Pokračovat v úklidu";
        return;
      }}
      cleanIcon.textContent = "🧹";

      if (currentMode === "goto" && gotoPoint) {{
        cleanIcon.textContent = "📍";
        cleanLabel.textContent = "Dojet na vybraný bod";
      }} else if (currentMode === "rooms") {{
        cleanLabel.textContent = selectedRooms.length > 0
          ? `Uklidit místnosti (${{selectedRooms.length}})`
          : "Klepněte na místnosti v mapě";
      }} else if (currentMode === "zone") {{
        cleanLabel.textContent = (dragStart && dragCurrent)
          ? "Uklidit vybranou zónu"
          : "Nakreslete zónu v mapě";
      }} else {{
        cleanLabel.textContent = liveVacuumState.isPaused ? "Pokračovat v úklidu" : "Uklidit celé patro";
      }}
    }}

    function renderCanvas() {{
      const f = FLOORS[currentSlot];
      if (!f) return;
      const s = f.scale;
      const cxOff = f.crop_x * s;
      const cyOff = f.crop_y * s;

      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.save();
      // Shift entire drawing context by (-crop_x, -crop_y) so the house fills 100% of the canvas
      ctx.translate(-cxOff, -cyOff);
      ctx.drawImage(baseImg, 0, 0);

      // 1. Highlight selected rooms
      for (let i = 0; i < selectedRooms.length; i++) {{
        const segId = selectedRooms[i];
        const r = f.rooms[String(segId)];
        if (!r) continue;
        ctx.fillStyle = "rgba(56, 189, 248, 0.42)";
        for (const [rx, ry, rw, rh] of r.runs) {{
          ctx.fillRect(rx * s, ry * s, rw * s, rh * s);
        }}
      }}

      // 2. Draw saved Forbidden Zones (Red)
      f.forbidden_zones.forEach((z, idx) => {{
        const isSel = selectedRestriction && selectedRestriction.kind === "nogo" && selectedRestriction.index === idx;
        ctx.strokeStyle = isSel ? "#fde047" : "rgba(239, 68, 68, 0.85)";
        ctx.fillStyle = isSel ? "rgba(253, 224, 71, 0.35)" : "rgba(239, 68, 68, 0.22)";
        ctx.lineWidth = isSel ? 3 : 2;
        ctx.beginPath();
        for (let i = 0; i < 8; i += 2) {{
          const [px, py] = mmToPx(f, z[i], z[i+1]);
          if (i === 0) ctx.moveTo(px * s, py * s);
          else ctx.lineTo(px * s, py * s);
        }}
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }});

      // 3. Draw saved No-Mop Zones (Blue border)
      f.no_mop_zones.forEach((z, idx) => {{
        const isSel = selectedRestriction && selectedRestriction.kind === "nomop" && selectedRestriction.index === idx;
        ctx.strokeStyle = isSel ? "#fde047" : "rgba(59, 130, 246, 0.85)";
        ctx.fillStyle = isSel ? "rgba(253, 224, 71, 0.35)" : "rgba(59, 130, 246, 0.14)";
        ctx.lineWidth = isSel ? 3 : 2;
        ctx.beginPath();
        for (let i = 0; i < 8; i += 2) {{
          const [px, py] = mmToPx(f, z[i], z[i+1]);
          if (i === 0) ctx.moveTo(px * s, py * s);
          else ctx.lineTo(px * s, py * s);
        }}
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }});

      // 4. Draw saved Virtual Walls
      f.virtual_walls.forEach((w, idx) => {{
        const isSel = selectedRestriction && selectedRestriction.kind === "wall" && selectedRestriction.index === idx;
        ctx.strokeStyle = isSel ? "#fde047" : "#ef4444";
        ctx.lineWidth = isSel ? 5 : 3;
        const [x1, y1] = mmToPx(f, w[0], w[1]);
        const [x2, y2] = mmToPx(f, w[2], w[3]);
        ctx.beginPath();
        ctx.moveTo(x1 * s, y1 * s);
        ctx.lineTo(x2 * s, y2 * s);
        ctx.stroke();
      }});

      // 5. Draw Predicted Path
      const predPath = liveVacuumState.predictedPathMm || [];
      if (predPath.length > 1) {{
        ctx.save();
        ctx.strokeStyle = "rgba(56, 189, 248, 0.8)";
        ctx.lineWidth = 2.5;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        predPath.forEach((pt, idx) => {{
          const [px, py] = mmToPx(f, pt[0], pt[1]);
          if (idx === 0) ctx.moveTo(px * s, py * s);
          else ctx.lineTo(px * s, py * s);
        }});
        ctx.stroke();
        ctx.restore();
      }}

      // 6. Draw Live Cleaning Path Trajectory
      const pathPts = liveVacuumState.pathMm || [];
      if (pathPts.length > 1) {{
        ctx.save();
        ctx.strokeStyle = "rgba(255, 255, 255, 0.92)";
        ctx.lineWidth = 2.5;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.beginPath();
        pathPts.forEach((pt, idx) => {{
          const [px, py] = mmToPx(f, pt[0], pt[1]);
          if (idx === 0) ctx.moveTo(px * s, py * s);
          else ctx.lineTo(px * s, py * s);
        }});
        ctx.stroke();
        ctx.restore();
      }}

      // 7. Room labels & selection order badge
      ctx.font = "bold 12px system-ui, sans-serif";
      ctx.textAlign = "center";
      for (const r of Object.values(f.rooms)) {{
        const lx = r.cx_px * s;
        const ly = r.cy_px * s + 20;
        ctx.strokeStyle = "rgba(15, 23, 42, 0.92)";
        ctx.lineWidth = 3.5;
        ctx.strokeText(r.name, lx, ly);
        ctx.fillStyle = "#ffffff";
        ctx.fillText(r.name, lx, ly);

        const selIdx = selectedRooms.indexOf(r.id);
        if (selIdx !== -1) {{
          ctx.fillStyle = "#38bdf8";
          ctx.beginPath();
          ctx.arc(lx, r.cy_px * s - 15, 11, 0, Math.PI * 2);
          ctx.fill();
          ctx.strokeStyle = "#ffffff";
          ctx.lineWidth = 2;
          ctx.stroke();
          ctx.fillStyle = "#0f172a";
          ctx.font = "bold 12px sans-serif";
          ctx.fillText(String(selIdx + 1), lx, r.cy_px * s - 11);
          ctx.font = "bold 12px system-ui, sans-serif";
        }}
      }}

      // 8. Draw Charging Dock Icon
      const dock = liveVacuumState.chargerMm || f.charger;
      if (dock) {{
        const [dx, dy] = mmToPx(f, dock.x, dock.y);
        ctx.save();
        ctx.fillStyle = "#10b981";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(dx * s, dy * s, 6.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }}

      // 9. Draw Robot Vacuum Icon with Heading Orientation
      const rob = liveVacuumState.robotMm || f.robot;
      if (rob) {{
        const [rx, ry] = mmToPx(f, rob.x, rob.y);
        const cx = rx * s, cy = ry * s;
        ctx.save();
        if (liveVacuumState.isCleaning) {{
          ctx.strokeStyle = "rgba(56, 189, 248, 0.45)";
          ctx.lineWidth = 4;
          ctx.beginPath();
          ctx.arc(cx, cy, 14, 0, Math.PI * 2);
          ctx.stroke();
        }}
        ctx.fillStyle = "#ffffff";
        ctx.strokeStyle = liveVacuumState.isCleaning ? "#38bdf8" : "#10b981";
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.arc(cx, cy, 9.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        const rad = ((rob.angle || 0) * Math.PI) / 180.0;
        const tx = cx + Math.cos(rad) * 4;
        const ty = cy - Math.sin(rad) * 4;
        ctx.fillStyle = "#f59e0b";
        ctx.beginPath();
        ctx.arc(tx, ty, 2.8, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }}

      // 10. Draw GoTo Pin & Go target marker
      if (gotoPoint) {{
        const [gx, gy] = mmToPx(f, gotoPoint[0], gotoPoint[1]);
        ctx.save();
        ctx.fillStyle = "#38bdf8";
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.arc(gx * s, gy * s, 8, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }}

      // 11. Draw active drag Zone / Line
      if (dragStart && dragCurrent) {{
        const [sx, sy] = dragStart;
        const [ex, ey] = dragCurrent;
        if (currentMode === "edit_split" || currentMode === "edit_wall") {{
          ctx.strokeStyle = currentMode === "edit_split" ? "#f59e0b" : "#ef4444";
          ctx.lineWidth = 3.5;
          ctx.beginPath();
          ctx.moveTo(sx * s, sy * s);
          ctx.lineTo(ex * s, ey * s);
          ctx.stroke();
        }} else {{
          const isNogo = currentMode === "edit_nogo";
          const isNomop = currentMode === "edit_nomop";
          ctx.strokeStyle = isNogo ? "#ef4444" : (isNomop ? "#3b82f6" : "#10b981");
          ctx.fillStyle = isNogo ? "rgba(239,68,68,0.28)" : (isNomop ? "rgba(59,130,246,0.25)" : "rgba(16,185,129,0.25)");
          ctx.lineWidth = 2.5;
          const rx = Math.min(sx, ex) * s, ry = Math.min(sy, ey) * s;
          const rw = Math.abs(ex - sx) * s, rh = Math.abs(ey - sy) * s;
          ctx.fillRect(rx, ry, rw, rh);
          ctx.strokeRect(rx, ry, rw, rh);
        }}
      }}

      ctx.restore();
    }}

    // --- Map Editor Drawer & Restrictions List ---
    function renderRestrictionsList() {{
      const f = FLOORS[currentSlot];
      restrictionsListEl.innerHTML = "";
      let total = 0;

      const addRow = (kind, badgeClass, badgeText, label, idx, onDelete) => {{
        total++;
        const isSel = selectedRestriction && selectedRestriction.kind === kind && selectedRestriction.index === idx;
        const div = document.createElement("div");
        div.className = "zone-item" + (isSel ? " selected" : "");
        div.innerHTML =
          `<div style="cursor:pointer;flex:1"><span class="badge ${{badgeClass}}">${{badgeText}}</span>${{label}}</div>` +
          `<button class="danger-sm">🗑️ Smazat</button>`;
        div.querySelector("div").onclick = () => {{
          selectedRestriction = (isSel ? null : {{ kind, index: idx }});
          renderRestrictionsList();
          renderCanvas();
        }};
        div.querySelector("button").onclick = (e) => {{
          e.stopPropagation();
          onDelete();
        }};
        restrictionsListEl.appendChild(div);
      }};

      f.forbidden_zones.forEach((z, idx) => {{
        const [x1, y1] = quadBounds(z);
        addRow("nogo", "badge-nogo", "No-Go", `Zóna #${{idx + 1}} [${{x1}}, ${{y1}}]`, idx, () => {{
          f.forbidden_zones.splice(idx, 1);
          selectedRestriction = null;
          markRestrictionsDirty();
        }});
      }});

      f.no_mop_zones.forEach((z, idx) => {{
        const [x1, y1] = quadBounds(z);
        addRow("nomop", "badge-nomop", "No-Mop", `Zóna #${{idx + 1}} [${{x1}}, ${{y1}}]`, idx, () => {{
          f.no_mop_zones.splice(idx, 1);
          selectedRestriction = null;
          markRestrictionsDirty();
        }});
      }});

      f.virtual_walls.forEach((w, idx) => {{
        addRow("wall", "badge-wall", "Zeď", `Zeď #${{idx + 1}} [${{w[0]}}, ${{w[1]}}]`, idx, () => {{
          f.virtual_walls.splice(idx, 1);
          selectedRestriction = null;
          markRestrictionsDirty();
        }});
      }});

      if (total === 0) {{
        restrictionsListEl.innerHTML = `<div style="font-size:0.78rem;color:var(--muted);">Žádné zakázané zóny ani zdi.</div>`;
      }}
    }}

    function markRestrictionsDirty() {{
      restrictionsDirty = true;
      btnSaveRestrictions.style.display = "block";
      renderRestrictionsList();
      renderCanvas();
    }}

    function updateEditorPendingAction() {{
      editorPendingBox.innerHTML = "";
      if (!dragStart || !dragCurrent) return;
      const f = FLOORS[currentSlot];
      const [x1, y1] = pxToMm(f, dragStart[0], dragStart[1]);
      const [x2, y2] = pxToMm(f, dragCurrent[0], dragCurrent[1]);
      const minX = Math.min(x1, x2), maxX = Math.max(x1, x2);
      const minY = Math.min(y1, y2), maxY = Math.max(y1, y2);

      if (currentMode === "edit_nogo" && minX !== maxX && minY !== maxY) {{
        const btn = document.createElement("button");
        btn.className = "warn-full-btn";
        btn.textContent = "➕ Přidat nakreslenou No-Go zónu";
        btn.onclick = () => {{
          f.forbidden_zones.push(rectToQuad(minX, minY, maxX, maxY));
          dragStart = null; dragCurrent = null;
          editorPendingBox.innerHTML = "";
          markRestrictionsDirty();
          document.getElementById("editor-drawer").classList.add("open");
        }};
        editorPendingBox.appendChild(btn);
      }} else if (currentMode === "edit_nomop" && minX !== maxX && minY !== maxY) {{
        const btn = document.createElement("button");
        btn.className = "warn-full-btn";
        btn.textContent = "➕ Přidat nakreslenou No-Mop zónu";
        btn.onclick = () => {{
          f.no_mop_zones.push(rectToQuad(minX, minY, maxX, maxY));
          dragStart = null; dragCurrent = null;
          editorPendingBox.innerHTML = "";
          markRestrictionsDirty();
          document.getElementById("editor-drawer").classList.add("open");
        }};
        editorPendingBox.appendChild(btn);
      }} else if (currentMode === "edit_wall" && (x1 !== x2 || y1 !== y2)) {{
        const btn = document.createElement("button");
        btn.className = "warn-full-btn";
        btn.textContent = "➕ Přidat nakreslenou virtuální zeď";
        btn.onclick = () => {{
          f.virtual_walls.push([x1, y1, x2, y2]);
          dragStart = null; dragCurrent = null;
          editorPendingBox.innerHTML = "";
          markRestrictionsDirty();
          document.getElementById("editor-drawer").classList.add("open");
        }};
        editorPendingBox.appendChild(btn);
      }} else if (currentMode === "edit_split" && (x1 !== x2 || y1 !== y2)) {{
        const hitSeg = hitTestRoom(f, (dragStart[0] + dragCurrent[0]) / 2, (dragStart[1] + dragCurrent[1]) / 2) || 16;
        const btn = document.createElement("button");
        btn.className = "warn-full-btn";
        btn.textContent = `✂️ Rozdělit místnost ID ${{hitSeg}} podle čáry`;
        btn.onclick = async () => {{
          if (confirm(`Rozdělit místnost ID ${{hitSeg}} podle nakreslené čáry?`)) {{
            await callHaService("local_roborock", "split_room", {{
              entity_id: VACUUM_ENTITY_ID,
              segment_id: hitSeg,
              x1,
              y1,
              x2,
              y2,
            }});
            dragStart = null; dragCurrent = null;
            editorPendingBox.innerHTML = "";
          }}
        }};
        editorPendingBox.appendChild(btn);
      }}
    }}

    // --- Unified PointerEvents + Pinch-to-Zoom & Pan ---
    function getFullMapPx(clientX, clientY) {{
      const f = FLOORS[currentSlot];
      const rect = canvas.getBoundingClientRect();
      const scaleX = canvas.width / rect.width;
      const scaleY = canvas.height / rect.height;
      const croppedPx = ((clientX - rect.left) * scaleX) / f.scale;
      const croppedPy = ((clientY - rect.top) * scaleY) / f.scale;
      return [croppedPx + f.crop_x, croppedPy + f.crop_y];
    }}

    function getPointerDistance(p1, p2) {{
      return Math.hypot(p1.clientX - p2.clientX, p1.clientY - p2.clientY);
    }}

    document.querySelector(".map-viewport").addEventListener(
      "wheel",
      (e) => {{
        if (!FLOORS[currentSlot]) return;
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.15 : 0.87;
        viewScale *= factor;
        applyCanvasTransform();
      }},
      {{ passive: false }}
    );

    document.getElementById("btn-zoom-in").onclick = () => {{
      viewScale *= 1.25;
      applyCanvasTransform();
    }};
    document.getElementById("btn-zoom-out").onclick = () => {{
      viewScale /= 1.25;
      applyCanvasTransform();
    }};
    document.getElementById("btn-zoom-reset").onclick = () => {{
      resetCanvasView();
    }};

    function toggleRoomAtPoint(px, py) {{
      const f = FLOORS[currentSlot];
      const segId = hitTestRoom(f, px, py);
      if (segId === null) return;
      if (currentMode === "full") {{
        currentMode = "rooms";
        document.querySelectorAll("#mode-pills .mode-pill").forEach(b => {{
          b.classList.toggle("active", b.dataset.mode === "rooms");
        }});
      }}
      const idx = selectedRooms.indexOf(segId);
      if (idx !== -1) selectedRooms.splice(idx, 1);
      else selectedRooms.push(segId);
      renderCanvas();
      updateBottomBarLabels();
    }}

    canvas.addEventListener("pointerdown", (e) => {{
      e.preventDefault();
      activePointers.set(e.pointerId, {{ clientX: e.clientX, clientY: e.clientY }});
      document.getElementById("fan-popover").classList.remove("open");

      if (activePointers.size === 2) {{
        isPointerDragging = false;
        panStartPt = null;
        const pts = Array.from(activePointers.values());
        pinchStartDist = getPointerDistance(pts[0], pts[1]);
        pinchStartScale = viewScale;
        return;
      }}

      const f = FLOORS[currentSlot];
      const [px, py] = getFullMapPx(e.clientX, e.clientY);

      if (currentMode === "full" || currentMode === "rooms") {{
        if (viewScale > 1.05) {{
          panStartPt = {{ x: e.clientX, y: e.clientY, origPanX: viewPanX, origPanY: viewPanY }};
          panMoved = false;
          try {{ canvas.setPointerCapture(e.pointerId); }} catch (err) {{}}
        }} else {{
          toggleRoomAtPoint(px, py);
        }}
      }} else if (currentMode === "goto") {{
        gotoPoint = pxToMm(f, px, py);
        renderCanvas();
        updateBottomBarLabels();
      }} else {{
        isPointerDragging = true;
        try {{ canvas.setPointerCapture(e.pointerId); }} catch (err) {{}}
        dragStart = [px, py];
        dragCurrent = [px, py];
        renderCanvas();
      }}
    }});

    canvas.addEventListener("pointermove", (e) => {{
      if (activePointers.has(e.pointerId)) {{
        activePointers.set(e.pointerId, {{ clientX: e.clientX, clientY: e.clientY }});
      }}
      if (activePointers.size === 2 && pinchStartDist > 0) {{
        e.preventDefault();
        const pts = Array.from(activePointers.values());
        const dist = getPointerDistance(pts[0], pts[1]);
        viewScale = pinchStartScale * (dist / pinchStartDist);
        applyCanvasTransform();
        return;
      }}
      if (panStartPt) {{
        e.preventDefault();
        const dx = e.clientX - panStartPt.x;
        const dy = e.clientY - panStartPt.y;
        if (Math.hypot(dx, dy) > 8) panMoved = true;
        viewPanX = panStartPt.origPanX + dx;
        viewPanY = panStartPt.origPanY + dy;
        applyCanvasTransform();
        return;
      }}
      if (!isPointerDragging || !dragStart) return;
      e.preventDefault();
      const [px, py] = getFullMapPx(e.clientX, e.clientY);
      dragCurrent = [px, py];
      renderCanvas();
      updateBottomBarLabels();
    }});

    function handlePointerRelease(e) {{
      activePointers.delete(e.pointerId);
      if (activePointers.size < 2) pinchStartDist = 0;

      if (panStartPt) {{
        const wasMoved = panMoved;
        panStartPt = null;
        try {{ canvas.releasePointerCapture(e.pointerId); }} catch (err) {{}}
        if (!wasMoved) {{
          const [px, py] = getFullMapPx(e.clientX, e.clientY);
          toggleRoomAtPoint(px, py);
        }}
        return;
      }}

      if (!isPointerDragging) return;
      isPointerDragging = false;
      try {{ canvas.releasePointerCapture(e.pointerId); }} catch (err) {{}}
      if (currentMode.startsWith("edit_") && dragStart && dragCurrent) {{
        updateEditorPendingAction();
        document.getElementById("editor-drawer").classList.add("open");
        document.getElementById("drawer-backdrop").classList.add("open");
      }}
    }}

    canvas.addEventListener("pointerup", handlePointerRelease);
    canvas.addEventListener("pointercancel", handlePointerRelease);

    // --- UI Controls Event Listeners ---
    function setMode(mode) {{
      currentMode = mode;
      gotoPoint = null;
      dragStart = null;
      dragCurrent = null;
      isPointerDragging = false;
      document.querySelectorAll("#mode-pills .mode-pill").forEach(b => {{
        b.classList.toggle("active", b.dataset.mode === mode);
      }});
      document.getElementById("fab-goto").classList.toggle("active", mode === "goto");
      document.querySelectorAll("#editor-tools .drawer-btn").forEach(b => {{
        b.classList.toggle("active", `edit_${{b.dataset.etool}}` === mode);
      }});
      if (mode === "zone") {{
        const f = FLOORS[currentSlot];
        const cx = f.crop_x + f.crop_w * 0.5;
        const cy = f.crop_y + f.crop_h * 0.5;
        dragStart = [cx - f.crop_w * 0.18, cy - f.crop_h * 0.18];
        dragCurrent = [cx + f.crop_w * 0.18, cy + f.crop_h * 0.18];
        showToast("Tažením prstem nebo myší v mapě označte zónu");
      }}
      renderCanvas();
      updateBottomBarLabels();
    }}

    document.querySelectorAll("#mode-pills .mode-pill").forEach(btn => {{
      btn.addEventListener("click", () => setMode(btn.dataset.mode));
    }});

    document.getElementById("fab-goto").onclick = () => {{
      if (currentMode === "goto") setMode("full");
      else {{
        setMode("goto");
        showToast("Klepněte do mapy na místo, kam má vysavač dojet");
      }}
    }};

    document.getElementById("fab-repeat").onclick = () => {{
      repeatCount = (repeatCount % 3) + 1;
      document.getElementById("repeat-badge").textContent = `${{repeatCount}}×`;
      showToast(`Počet průjezdů úklidu: ${{repeatCount}}×`);
    }};

    document.getElementById("fab-fan").onclick = (e) => {{
      e.stopPropagation();
      document.getElementById("fan-popover").classList.toggle("open");
    }};

    document.querySelectorAll(".fan-opt").forEach(btn => {{
      btn.onclick = async () => {{
        const speed = btn.dataset.fan;
        document.querySelectorAll(".fan-opt").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById("fan-popover").classList.remove("open");
        showToast(`Nastavuji výkon sání: ${{speed}}`);
        await callHaService("vacuum", "set_fan_speed", {{
          entity_id: VACUUM_ENTITY_ID,
          fan_speed: speed,
        }});
      }};
    }});

    floorSelect.onchange = async (e) => {{
      const newSlot = e.target.value;
      loadFloor(newSlot);
      showToast(`Přepínám aktivní mapu ve vysavači na patro ${{newSlot}}...`);
      await callHaService("select", "select_option", {{
        entity_id: FLOOR_SELECT_ENTITY_ID,
        option: `${{newSlot}}: ${{FLOORS[newSlot].name}}`,
      }});
    }};

    dockBtn.onclick = async () => {{
      showToast("Odesílám vysavač do nabíjecí stanice...");
      await callHaService("vacuum", "return_to_base", {{ entity_id: VACUUM_ENTITY_ID }});
    }};

    cleanBtn.onclick = async () => {{
      if (liveVacuumState.isCleaning) {{
        showToast("Pozastavuji úklid...");
        await callHaService("vacuum", "pause", {{ entity_id: VACUUM_ENTITY_ID }});
        return;
      }}
      if (liveVacuumState.isPaused) {{
        showToast("Pokračuji v úklidu...");
        await callHaService("vacuum", "start", {{ entity_id: VACUUM_ENTITY_ID }});
        return;
      }}
      if (currentMode === "goto") {{
        if (!gotoPoint) {{
          showToast("Nejprve klepněte do mapy na cílový bod", true);
          return;
        }}
        showToast(`Vysavač jede na bod [${{gotoPoint[0]}}, ${{gotoPoint[1]}}]...`);
        await callHaService("local_roborock", "goto", {{
          entity_id: VACUUM_ENTITY_ID,
          x: gotoPoint[0],
          y: gotoPoint[1],
        }});
        return;
      }}
      if (currentMode === "rooms") {{
        if (selectedRooms.length === 0) {{
          showToast("Nejprve klepnutím do mapy vyberte alespoň jednu místnost", true);
          return;
        }}
        showToast(`Spouštím úklid vybraných místností (${{repeatCount}}×)...`);
        await callHaService("local_roborock", "clean_segments", {{
          entity_id: VACUUM_ENTITY_ID,
          segments: selectedRooms,
          repeat: repeatCount,
        }});
        return;
      }}
      if (currentMode === "zone") {{
        if (!dragStart || !dragCurrent) {{
          showToast("Nejprve tažením v mapě označte zónu", true);
          return;
        }}
        const f = FLOORS[currentSlot];
        const [x1, y1] = pxToMm(f, dragStart[0], dragStart[1]);
        const [x2, y2] = pxToMm(f, dragCurrent[0], dragCurrent[1]);
        showToast(`Spouštím zónový úklid (${{repeatCount}}×)...`);
        await callHaService("local_roborock", "clean_zone", {{
          entity_id: VACUUM_ENTITY_ID,
          x1: Math.min(x1, x2),
          y1: Math.min(y1, y2),
          x2: Math.max(x1, x2),
          y2: Math.max(y1, y2),
          repeat: repeatCount,
        }});
        return;
      }}
      showToast("Spouštím celkový úklid patra...");
      await callHaService("vacuum", "start", {{ entity_id: VACUUM_ENTITY_ID }});
    }};

    document.getElementById("btn-quick-refresh").onclick = async () => {{
      showToast("Stahuji čerstvou mapu a trasu z vysavače...");
      const ok = await callHaService("local_roborock", "refresh_map", {{
        entity_id: VACUUM_ENTITY_ID,
        floor: parseInt(currentSlot, 10),
      }});
      if (ok) setTimeout(reloadMapUi, 2500);
    }};

    const drawer = document.getElementById("editor-drawer");
    const backdrop = document.getElementById("drawer-backdrop");
    document.getElementById("btn-open-editor").onclick = () => {{
      drawer.classList.add("open");
      backdrop.classList.add("open");
      fetchLocalRoborockState();
    }};
    const closeDrawer = () => {{
      drawer.classList.remove("open");
      backdrop.classList.remove("open");
    }};
    document.getElementById("btn-close-editor").onclick = closeDrawer;
    backdrop.onclick = closeDrawer;

    document.querySelectorAll("#drawer-tabs .drawer-tab").forEach(tabBtn => {{
      tabBtn.onclick = () => {{
        const target = tabBtn.dataset.tab;
        document.querySelectorAll("#drawer-tabs .drawer-tab").forEach(b => {{
          b.classList.toggle("active", b.dataset.tab === target);
        }});
        document.querySelectorAll("#editor-drawer .drawer-pane").forEach(p => {{
          p.classList.toggle("active", p.dataset.pane === target);
        }});
        if (target === "routines" || target === "maintenance") {{
          fetchLocalRoborockState();
        }}
      }};
    }});

    document.querySelectorAll("#editor-tools .drawer-btn").forEach(btn => {{
      btn.onclick = () => {{
        const tool = `edit_${{btn.dataset.etool}}`;
        setMode(tool);
        closeDrawer();
        showToast("Nakreslete tažením v mapě požadovaný prvek");
      }};
    }});

    btnSaveRestrictions.onclick = async () => {{
      const f = FLOORS[currentSlot];
      if (!confirm(`Uložit změny zón (${{f.forbidden_zones.length}} No-Go, ${{f.no_mop_zones.length}} No-Mop, ${{f.virtual_walls.length}} zdí) do vysavače?`)) return;
      showToast("Ukládám zóny do vysavače (save_map)...");
      const ok = await callHaService("local_roborock", "set_map_restrictions", {{
        entity_id: VACUUM_ENTITY_ID,
        virtual_walls: f.virtual_walls,
        forbidden_zones: f.forbidden_zones,
        no_mop_zones: f.no_mop_zones,
      }});
      if (ok) {{
        restrictionsDirty = false;
        btnSaveRestrictions.style.display = "none";
        showToast("Zóny byly úspěšně uloženy do vysavače!");
      }}
    }};

    document.getElementById("btn-merge-rooms").onclick = async () => {{
      if (selectedRooms.length !== 2) {{
        showToast("Nejprve na mapě vyberte přesně 2 sousední místnosti.", true);
        return;
      }}
      if (!confirm(`Opravdu sloučit místnosti ID ${{selectedRooms[0]}} a ID ${{selectedRooms[1]}} do jedné?`)) return;
      await callHaService("local_roborock", "merge_rooms", {{
        entity_id: VACUUM_ENTITY_ID,
        segment_a: selectedRooms[0],
        segment_b: selectedRooms[1],
      }});
    }};

    document.getElementById("btn-rename-floor").onclick = async () => {{
      const f = FLOORS[currentSlot];
      const inp = document.getElementById("rename-floor-input");
      const newName = inp ? inp.value.trim() : "";
      if (!f || !newName) return;
      const ok = await callHaService("local_roborock", "rename_floor", {{
        entity_id: VACUUM_ENTITY_ID,
        floor: parseInt(currentSlot, 10),
        name: newName,
      }});
      if (ok) {{
        f.name = newName;
        const opt = floorSelect.querySelector(`option[value="${{currentSlot}}"]`);
        if (opt) opt.textContent = newName;
        showToast(`Patro přejmenováno na "${{newName}}"`);
      }}
    }};

    document.getElementById("btn-save-preset").onclick = async () => {{
      const nameInp = document.getElementById("preset-name-input");
      const name = nameInp ? nameInp.value.trim() : "";
      if (!name) {{
        showToast("Zadejte název rutiny.", true);
        return;
      }}
      const fanRaw = document.getElementById("preset-fan-select").value;
      const repRaw = parseInt(document.getElementById("preset-repeat-select").value || "1", 10);
      let mode = "full";
      let segments = [];
      let zone = null;
      if (selectedRooms.length > 0 || currentMode === "rooms") {{
        if (selectedRooms.length === 0) {{
          showToast("Vyberte na mapě alespoň jednu místnost.", true);
          return;
        }}
        mode = "rooms";
        segments = [...selectedRooms];
      }} else if (currentMode === "zone" && dragStart && dragCurrent) {{
        const f = FLOORS[currentSlot];
        const [x1, y1] = pxToMm(f, dragStart[0], dragStart[1]);
        const [x2, y2] = pxToMm(f, dragCurrent[0], dragCurrent[1]);
        mode = "zone";
        zone = [Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2)];
      }}
      const ok = await callHaService("local_roborock", "save_preset", {{
        entity_id: VACUUM_ENTITY_ID,
        name,
        floor: parseInt(currentSlot, 10),
        mode,
        segments,
        zone,
        fan_power: fanRaw ? parseInt(fanRaw, 10) : null,
        repeat: repRaw,
      }});
      if (ok) {{
        nameInp.value = "";
        showToast(`Rutina "${{name}}" uložena.`);
        setTimeout(fetchLocalRoborockState, 500);
      }}
    }};

    document.querySelectorAll("#timer-days .day-pill").forEach(pill => {{
      pill.onclick = () => pill.classList.toggle("active");
    }});

    document.getElementById("btn-add-timer").onclick = async () => {{
      const timeVal = document.getElementById("timer-time-input").value || "09:00";
      const [hh, mm] = timeVal.split(":");
      const activeDays = Array.from(document.querySelectorAll("#timer-days .day-pill.active"))
        .map(el => el.dataset.day);
      const dayPart = activeDays.length > 0 && activeDays.length < 7 ? activeDays.join(",") : "*";
      const cron = `${{parseInt(mm || "0", 10)}} ${{parseInt(hh || "9", 10)}} * * ${{dayPart}}`;
      const scope = document.getElementById("timer-scope-select").value;
      if (scope === "rooms" && selectedRooms.length === 0) {{
        showToast("Vyberte na mapě místnosti pro časovač.", true);
        return;
      }}
      const fanRaw = document.getElementById("timer-fan-select").value;
      const repRaw = parseInt(document.getElementById("timer-repeat-select").value || "1", 10);
      const ok = await callHaService("local_roborock", "add_timer", {{
        entity_id: VACUUM_ENTITY_ID,
        cron,
        fan_power: fanRaw ? parseInt(fanRaw, 10) : null,
        segments: scope === "rooms" ? selectedRooms : null,
        repeat: repRaw,
      }});
      if (ok) {{
        showToast("Časovač uložen do vysavače.");
        setTimeout(fetchLocalRoborockState, 700);
      }}
    }};

    const rcToggleBtn = document.getElementById("btn-rc-toggle");
    rcToggleBtn.onclick = async () => {{
      if (!rcActive) {{
        const ok = await callHaService("local_roborock", "remote_control_start", {{ entity_id: VACUUM_ENTITY_ID }});
        if (ok) {{
          rcActive = true;
          rcToggleBtn.classList.add("active");
          rcToggleBtn.textContent = "⏹️ Ukončit ruční řízení";
          showToast("Ruční řízení spuštěno.");
        }}
      }} else {{
        await callHaService("local_roborock", "remote_control_end", {{ entity_id: VACUUM_ENTITY_ID }});
        rcActive = false;
        rcToggleBtn.classList.remove("active");
        rcToggleBtn.textContent = "🕹️ Spustit ruční řízení";
        showToast("Ruční řízení ukončeno.");
      }}
    }};

    async function sendRcStep(velocity, omega) {{
      if (!rcActive) {{
        const started = await callHaService("local_roborock", "remote_control_start", {{ entity_id: VACUUM_ENTITY_ID }});
        if (!started) return;
        rcActive = true;
        rcToggleBtn.classList.add("active");
        rcToggleBtn.textContent = "⏹️ Ukončit ruční řízení";
      }}
      rcSeqnum += 1;
      await callHaService("local_roborock", "remote_control_move", {{
        entity_id: VACUUM_ENTITY_ID,
        velocity,
        omega,
        duration_ms: 1200,
        seqnum: rcSeqnum,
      }});
    }}

    document.getElementById("rc-fwd").onclick = () => sendRcStep(0.25, 0.0);
    document.getElementById("rc-back").onclick = () => sendRcStep(-0.2, 0.0);
    document.getElementById("rc-left").onclick = () => sendRcStep(0.0, 1.5);
    document.getElementById("rc-right").onclick = () => sendRcStep(0.0, -1.5);
    document.getElementById("rc-stop").onclick = () => sendRcStep(0.0, 0.0);

    document.getElementById("btn-locate-vac").onclick = () => {{
      callHaService("vacuum", "locate", {{ entity_id: VACUUM_ENTITY_ID }});
    }};
    document.getElementById("btn-locate-ctrl").onclick = () => {{
      callHaService("vacuum", "locate", {{ entity_id: VACUUM_ENTITY_ID }});
    }};

    document.getElementById("btn-new-mapping").onclick = async () => {{
      if (!confirm("Spustit průzkum a mapování nového patra?")) return;
      await callHaService("local_roborock", "start_new_floor_mapping", {{ entity_id: VACUUM_ENTITY_ID }});
    }};

    document.getElementById("btn-delete-floor").onclick = async () => {{
      const f = FLOORS[currentSlot];
      if (!confirm(`POZOR: Trvale smazat mapu patra ${{f.name}} (Slot ${{currentSlot}})?`)) return;
      await callHaService("local_roborock", "delete_floor_map", {{
        entity_id: VACUUM_ENTITY_ID,
        floor: parseInt(currentSlot, 10),
      }});
    }};

    document.getElementById("btn-reset-map").onclick = async () => {{
      if (!confirm("POZOR: Vyresetovat aktuální mapu ve vysavači?")) return;
      await callHaService("local_roborock", "reset_active_map", {{ entity_id: VACUUM_ENTITY_ID }});
    }};

    initApp();
  </script>
</body>
</html>
"""


def generate_ha_frontend_hook_js() -> str:
    """Return the frontend hook script packaged in `frontend/local_roborock_hook.js`."""
    hook_path = Path(__file__).parent / "frontend" / "local_roborock_hook.js"
    return hook_path.read_text(encoding="utf-8")

