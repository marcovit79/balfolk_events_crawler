#!/usr/bin/env python3
"""AgendaTrad (agendatrad.org) Balfolk event scraper.

Can be executed standalone:
    python3 src/scrapers/agendatrad.py -o output/json/agendatrad.json
"""

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List

# Allow direct script execution (`python3 src/scrapers/agendatrad.py`)
_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from models.event import EventPopup
from scrapers.base import BaseScraper
from utils.date_utils import parse_date_to_iso

MAP_PAGE_URL = "https://agendatrad.org/calendar/map"
MAP_JSON_URL = "https://agendatrad.org/calendar/map.json"
EUROPE_BOUNDS = "-10.0,34.0,35.0,60.0"
EVENT_TYPES = [1, 2, 3, 4, 5, 6, 8, 9, 11, 12]

_H4_RE = re.compile(r"<h4[^>]*>([\s\S]*?)</h4>", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]*>")
_REL_HREF_RE = re.compile(r'href="/([^"]+)"')
_REL_SRC_RE = re.compile(r'src="/([^"]+)"')


class AgendaTradScraper(BaseScraper):
    """Scrapes Balfolk & traditional dance events across Europe from agendatrad.org."""

    source_id = "agendatrad"
    source_name = "AgendaTrad"

    def fetch(self) -> List[EventPopup]:
        # Step 1: Pre-flight GET to acquire session cookies
        try:
            self.session.get(
                MAP_PAGE_URL,
                headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                },
                timeout=10,
            )
        except Exception as exc:
            self.logger.warning("AgendaTrad cookie acquisition warning: %s", exc)

        # Step 2: Build dynamic date payload starting today
        today = date.today()
        date_start_input = today.strftime("%d/%m/%Y")
        date_start = today.strftime("%Y-%m-%d")

        form_payload: Dict[str, str] = {
            "_method": "POST",
            "data[Event][date_startInput]": date_start_input,
            "data[Event][date_start]": date_start,
            "data[Event][bounds]": EUROPE_BOUNDS,
            "data[Event][zoom]": "5",
            "data[Check][types]": "1",
        }
        for idx, event_type in enumerate(EVENT_TYPES):
            form_payload[f"data[EventType][EventType][{idx}]"] = str(event_type)

        # Step 3: POST form payload to map.json
        response = self.session.post(
            MAP_JSON_URL,
            data=form_payload,
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": MAP_PAGE_URL,
                "Origin": "https://agendatrad.org",
            },
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()

        popups = data.get("popups") if isinstance(data, dict) else None
        if not isinstance(popups, list):
            return []

        results: List[EventPopup] = []
        for item in popups:
            if not isinstance(item, dict):
                continue

            lat_raw = item.get("lat")
            lng_raw = item.get("lng")
            if lat_raw is None or lng_raw is None:
                continue

            try:
                lat = float(lat_raw)
                lng = float(lng_raw)
            except (TypeError, ValueError):
                continue

            raw_content = str(item.get("content") or "")

            # Extract date from leading <h4> tag and normalize to YYYY-MM-DD
            date_match = _H4_RE.search(raw_content)
            raw_date = (
                _HTML_TAG_RE.sub("", date_match.group(1)).strip()
                if date_match
                else None
            )
            iso_date = parse_date_to_iso(raw_date)

            # Rewrite relative links and images to absolute agendatrad.org URLs
            sanitized_content = _REL_HREF_RE.sub(
                r'href="https://agendatrad.org/\1" target="_blank" rel="noopener noreferrer"',
                raw_content,
            )
            sanitized_content = _REL_SRC_RE.sub(
                r'src="https://agendatrad.org/\1"',
                sanitized_content,
            )

            results.append(
                EventPopup(
                    lat=lat,
                    lng=lng,
                    content=sanitized_content,
                    evt_type="balfolk",
                    source=self.source_id,
                    start_date=iso_date,
                    end_date=iso_date,
                )
            )

        self.logger.info("Fetched %d events from %s.", len(results), self.source_name)
        return results


if __name__ == "__main__":
    raise SystemExit(AgendaTradScraper.run_cli())
