"""JSON persistence helpers for Balfolk event lists."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, List

from models.event import EventPopup


def save_events_json(events: Iterable[EventPopup], output_path: Path) -> Path:
    """Write a list of EventPopup objects to a UTF-8 JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = [event.to_dict() for event in events]
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(serialized, fh, ensure_ascii=False, indent=2)
    return output_path


def load_events_json(input_path: Path) -> List[EventPopup]:
    """Read a JSON file containing serialized EventPopup objects."""
    with input_path.open("r", encoding="utf-8") as fh:
        raw_items = json.load(fh)
    if not isinstance(raw_items, list):
        raise ValueError(f"Expected a JSON list in {input_path}")
    return [EventPopup.from_dict(item) for item in raw_items]
