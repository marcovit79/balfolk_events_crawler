#!/usr/bin/env python3
"""TuttoBalfolk (OpenStreetMap uMap) Balfolk event scraper.

Can be executed standalone:
    python3 src/scrapers/umap.py -o output/json/umap.json
"""

from __future__ import annotations

import html
import re
import sys
from datetime import date
from pathlib import Path
from typing import List, Optional

# Allow direct script execution (`python3 src/scrapers/umap.py`)
_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from models.event import EventPopup
from scrapers.base import BaseScraper
from utils.date_utils import parse_umap_date_range

UMAP_DATALAYER_URL = (
    "https://umap.openstreetmap.fr/it/datalayer/1379731/"
    "c2c6318f-c677-4b24-acce-6e8a49a06bbe/"
)

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")


def _render_markdown_line(line: str) -> str:
    """Escape plain text while safely rendering markdown [label](https://...) links."""
    parts: List[str] = []
    last_end = 0
    for match in _MD_LINK_RE.finditer(line):
        parts.append(html.escape(line[last_end : match.start()]))
        label = html.escape(match.group(1))
        url = html.escape(match.group(2), quote=True)
        parts.append(
            f'<a href="{url}" target="_blank" rel="noopener noreferrer" '
            f'style="color:#2563eb;font-weight:500;">{label}</a>'
        )
        last_end = match.end()
    parts.append(html.escape(line[last_end:]))
    return "".join(parts)


class UmapScraper(BaseScraper):
    """Scrapes Italian Balfolk events from the TuttoBalfolk OpenStreetMap uMap GeoJSON layer."""

    source_id = "umap"
    source_name = "TuttoBalfolk (uMap)"

    def fetch(self) -> List[EventPopup]:
        response = self.session.get(
            UMAP_DATALAYER_URL,
            headers={"Accept": "application/json"},
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list):
            return []

        today_iso = date.today().isoformat()
        results: List[EventPopup] = []
        for feature in features:
            if not isinstance(feature, dict):
                continue

            geometry = feature.get("geometry")
            if not isinstance(geometry, dict) or geometry.get("type") != "Point":
                continue

            coords = geometry.get("coordinates")
            if not isinstance(coords, list) or len(coords) < 2:
                continue

            # GeoJSON Point coordinate order is [lng, lat]
            try:
                lng = float(coords[0])
                lat = float(coords[1])
            except (TypeError, ValueError):
                continue

            props = feature.get("properties") or {}
            title = str(props.get("title") or props.get("name") or "Evento Balfolk")
            description = str(props.get("description") or "").strip()

            lines = [line.strip() for line in description.split("\n") if line.strip()]
            first_line = lines[0] if lines else ""
            remaining_lines = lines[1:]

            if "@" in first_line:
                at_index = first_line.index("@")
                date_display = first_line[:at_index].strip()
                location = first_line[at_index + 1 :].strip()
            else:
                date_display = first_line
                location = ""

            start_date, end_date = parse_umap_date_range(date_display)
            effective_end = end_date or start_date
            if effective_end and effective_end < today_iso:
                continue

            # Find primary link if any (e.g., Facebook event or external share link)
            primary_link: Optional[str] = None
            for line in remaining_lines:
                link_match = _MD_LINK_RE.search(line)
                if link_match:
                    primary_link = link_match.group(2)
                    break

            # Convert remaining markdown-like lines into escaped, formatted HTML
            content_parts: List[str] = []
            for line in remaining_lines:
                if line.startswith("+"):
                    rendered = _render_markdown_line(line[1:].strip())
                    content_parts.append(
                        '<li style="margin-left: 14px; list-style-type: disc;">'
                        f"{rendered}</li>"
                    )
                elif line.startswith("(") and line.endswith(")"):
                    rendered = _render_markdown_line(line)
                    content_parts.append(
                        '<p class="gris" style="font-style: italic; font-size: 13px; margin: 4px 0;">'
                        f"{rendered}</p>"
                    )
                else:
                    rendered = _render_markdown_line(line)
                    content_parts.append(f'<p style="margin: 4px 0;">{rendered}</p>')

            formatted_lines = "".join(content_parts)
            fallback_date_display = ""
            if start_date:
                fallback_date_display = (
                    f"{start_date} – {end_date}"
                    if end_date and end_date != start_date
                    else start_date
                )
            header_date = html.escape(date_display or fallback_date_display)
            safe_title = html.escape(title)
            title_html = (
                f'<a href="{html.escape(primary_link, quote=True)}" target="_blank" rel="noopener noreferrer">{safe_title}</a>'
                if primary_link
                else safe_title
            )
            location_html = (
                f'<p class="event_orgas_bands"><b class="gris">Luogo:</b> {html.escape(location)}</p>'
                if location
                else ""
            )

            content_html = (
                f'<h4 style="font-size: 16px;">{header_date}</h4>\n'
                f"<h5>{title_html}</h5>\n"
                '<div class="geopopup-item">\n'
                '  <div class="event_content">\n'
                f"    {location_html}\n"
                f"    {formatted_lines}\n"
                '    <p style="margin-top: 8px;">'
                '<span class="badge badge-event_types">Balfolk</span> '
                '<span class="badge badge-event_types" style="background:#e0f2fe;color:#0369a1;">TuttoBalfolk</span>'
                "</p>\n"
                "  </div>\n"
                '  <br class="clear" />\n'
                "</div>"
            ).strip()

            results.append(
                EventPopup(
                    lat=lat,
                    lng=lng,
                    content=content_html,
                    evt_type="balfolk",
                    source=self.source_id,
                    start_date=start_date,
                    end_date=end_date or start_date,
                )
            )

        self.logger.info("Fetched %d events from %s.", len(results), self.source_name)
        return results


if __name__ == "__main__":
    raise SystemExit(UmapScraper.run_cli())
