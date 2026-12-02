"""Local JSON storage for cleaning routines / presets (`presets.json`)."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

VALID_PRESET_MODES = frozenset({"full", "rooms", "zone"})


@dataclass
class CleaningPreset:
    """Saved cleaning routine for 1-click execution from UI or HA services."""

    preset_id: str
    name: str
    floor_slot: int = 0
    mode: str = "full"
    segments: list[int] = field(default_factory=list)
    zone: list[int] | None = None
    fan_power: int | None = None
    repeat: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "preset_id": self.preset_id,
            "name": self.name,
            "floor_slot": int(self.floor_slot),
            "mode": self.mode,
            "segments": [int(s) for s in self.segments],
            "zone": [int(c) for c in self.zone] if self.zone else None,
            "fan_power": int(self.fan_power) if self.fan_power is not None else None,
            "repeat": int(self.repeat),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CleaningPreset:
        mode = str(data.get("mode", "full")).strip().lower()
        if mode not in VALID_PRESET_MODES:
            mode = "full"
        raw_zone = data.get("zone")
        zone: list[int] | None = None
        if isinstance(raw_zone, list) and len(raw_zone) >= 4:
            zone = [int(raw_zone[0]), int(raw_zone[1]), int(raw_zone[2]), int(raw_zone[3])]
        raw_fan = data.get("fan_power")
        fan_power = int(raw_fan) if raw_fan is not None and str(raw_fan).strip() else None
        repeat = max(1, min(3, int(data.get("repeat", 1))))
        segments = [
            int(s)
            for s in (data.get("segments") or [])
            if isinstance(s, int) or (isinstance(s, str) and s.strip().isdigit())
        ]
        return cls(
            preset_id=str(data.get("preset_id", "")).strip(),
            name=str(data.get("name", "")).strip() or "Preset",
            floor_slot=max(0, min(3, int(data.get("floor_slot", 0)))),
            mode=mode,
            segments=segments,
            zone=zone,
            fan_power=fan_power,
            repeat=repeat,
        )


def _slugify_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return slug or f"preset_{int(time.time())}"


class PresetStore:
    """Manages local persistence of cleaning presets (`presets.json`)."""

    def __init__(self, path: str | Path = "presets.json") -> None:
        self.path = Path(path)
        self.presets: dict[str, CleaningPreset] = {}

    def load(self) -> None:
        """Load presets from disk if present."""
        if not self.path.is_file():
            self.presets = {}
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        loaded: dict[str, CleaningPreset] = {}
        for item in raw.get("presets", []):
            if isinstance(item, dict):
                preset = CleaningPreset.from_dict(item)
                if preset.preset_id:
                    loaded[preset.preset_id] = preset
        self.presets = loaded

    def save(self) -> None:
        """Persist presets cleanly to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"presets": [p.to_dict() for p in self.presets.values()]}
        self.path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def list_presets(self) -> list[CleaningPreset]:
        """Return all stored presets in insertion order."""
        return list(self.presets.values())

    def get(self, preset_id: str) -> CleaningPreset | None:
        """Look up a preset by ID."""
        return self.presets.get(preset_id.strip())

    def upsert(self, preset: CleaningPreset) -> CleaningPreset:
        """Insert or update a preset, auto-generating a unique slug ID if omitted."""
        clean_name = preset.name.strip()
        if not clean_name:
            raise ValueError("Preset name must not be empty")
        mode = preset.mode.strip().lower()
        if mode not in VALID_PRESET_MODES:
            raise ValueError(f"Unsupported preset mode '{preset.mode}'")
        repeat = int(preset.repeat)
        if not (1 <= repeat <= 3):
            raise ValueError(f"Preset repeat count must be between 1 and 3, got {repeat}")
        floor_slot = int(preset.floor_slot)
        if not (0 <= floor_slot <= 3):
            raise ValueError(f"floor_slot must be between 0 and 3, got {floor_slot}")

        pid = preset.preset_id.strip()
        if not pid:
            base = _slugify_id(clean_name)
            pid = base
            suffix = 2
            while pid in self.presets:
                pid = f"{base}_{suffix}"
                suffix += 1

        zone_coords = (
            [int(c) for c in preset.zone[:4]]
            if preset.zone and len(preset.zone) >= 4
            else None
        )
        stored = CleaningPreset(
            preset_id=pid,
            name=clean_name,
            floor_slot=floor_slot,
            mode=mode,
            segments=[int(s) for s in preset.segments if int(s) > 0],
            zone=zone_coords,
            fan_power=int(preset.fan_power) if preset.fan_power is not None else None,
            repeat=repeat,
        )
        self.presets[pid] = stored
        return stored

    def delete(self, preset_id: str) -> bool:
        """Remove a preset by ID; returns True if an entry was removed."""
        return self.presets.pop(preset_id.strip(), None) is not None
