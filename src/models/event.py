"""Normalized event model matching the frontend EventPopup schema (Balfolk only)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass
class EventPopup:
    """Represents a single normalized Balfolk event marker for the map."""

    lat: float
    lng: float
    content: str
    source: str
    evt_type: str = "balfolk"
    start_date: Optional[str] = None
    end_date: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "lat": self.lat,
            "lng": self.lng,
            "content": self.content,
            "evt_type": self.evt_type,
            "source": self.source,
        }
        if self.start_date:
            payload["start_date"] = self.start_date
            payload["end_date"] = self.end_date or self.start_date
        elif self.end_date:
            payload["end_date"] = self.end_date
        return payload

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "EventPopup":
        return cls(
            lat=float(data["lat"]),
            lng=float(data["lng"]),
            content=str(data.get("content", "")),
            source=str(data.get("source", "unknown")),
            evt_type=str(data.get("evt_type", "balfolk")),
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
        )
