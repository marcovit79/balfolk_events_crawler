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
from typing import List, Optional, Sequence, Tuple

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

_LINK_RE = re.compile(
    r"\[([^\]]+)\]\((https?://[^)\s]+)\)"           # Markdown: [label](url)
    r"|\[\[(https?://[^|\]]+?)(?:\|([^\]]+))?\]\]"  # uMap wiki: [[url|label]] or [[url]]
    r"|(https?://[^\s<>\"']+)"                      # Bare URL: https://...
)
_MULTI_EVENT_TITLE = "[più eventi]"
_BLANK_LINE_SPLIT_RE = re.compile(r"\r?\n\s*\r?\n")


def _split_trailing_punct(url: str) -> Tuple[str, str]:
    """Separate trailing sentence punctuation from a bare URL."""
    trailing = ""
    while url:
        last = url[-1]
        if last in ".,;:!?":
            trailing = last + trailing
            url = url[:-1]
        elif last == ")" and url.count(")") > url.count("("):
            trailing = last + trailing
            url = url[:-1]
        elif last == "]" and url.count("]") > url.count("["):
            trailing = last + trailing
            url = url[:-1]
        else:
            break
    return url, trailing


def _extract_first_link(lines: Sequence[str]) -> Optional[str]:
    """Return the first HTTP(S) link found in markdown, uMap wiki, or bare URL form."""
    for line in lines:
        match = _LINK_RE.search(line)
        if not match:
            continue
        if match.group(2):
            return match.group(2)
        if match.group(3):
            return match.group(3)
        if match.group(5):
            url, _ = _split_trailing_punct(match.group(5))
            if url:
                return url
    return None


def _render_markdown_line(line: str) -> str:
    """Escape plain text while safely rendering markdown, uMap wiki, and bare HTTP(S) links."""
    parts: List[str] = []
    last_end = 0
    for match in _LINK_RE.finditer(line):
        parts.append(html.escape(line[last_end : match.start()]))
        trailing = ""
        if match.group(2):
            label = match.group(1)
            url = match.group(2)
        elif match.group(3):
            url = match.group(3)
            label = match.group(4) or url
        else:
            url, trailing = _split_trailing_punct(match.group(5))
            label = url

        safe_url = html.escape(url, quote=True)
        safe_label = html.escape(label)
        parts.append(
            f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer" '
            f'style="color:#2563eb;font-weight:500;overflow-wrap:anywhere;">{safe_label}</a>'
        )
        if trailing:
            parts.append(html.escape(trailing))
        last_end = match.end()
    parts.append(html.escape(line[last_end:]))
    return "".join(parts)


def _split_date_location(line: str) -> Tuple[str, str]:
    """Split a 'Date @ Location' header line into (date_display, location)."""
    if "@" in line:
        at_index = line.index("@")
        return line[:at_index].strip(), line[at_index + 1 :].strip()
    return line.strip(), ""


def _build_event_popup(
    lat: float,
    lng: float,
    source_id: str,
    title: str,
    date_display: str,
    location: str,
    body_lines: Sequence[str],
    today_iso: str,
) -> Optional[EventPopup]:
    """Build a normalized EventPopup for a single uMap event entry, or None if in the past."""
    start_date, end_date = parse_umap_date_range(date_display)
    effective_end = end_date or start_date
    if effective_end and effective_end < today_iso:
        return None

    # Find primary link if any (e.g., Facebook event or external share link)
    primary_link = _extract_first_link(body_lines)

    # Convert body lines into escaped, formatted HTML with clickable <a> links
    content_parts: List[str] = []
    for line in body_lines:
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

    return EventPopup(
        lat=lat,
        lng=lng,
        content=content_html,
        evt_type="balfolk",
        source=source_id,
        start_date=start_date,
        end_date=end_date or start_date,
    )


def _parse_multi_event_blocks(
    description: str,
) -> List[Tuple[str, str, str, List[str]]]:
    """Parse blank-line-separated sub-events inside a '[più eventi]' uMap feature."""
    parsed_blocks: List[Tuple[str, str, str, List[str]]] = []
    for raw_block in _BLANK_LINE_SPLIT_RE.split(description):
        block_lines = [line.strip() for line in raw_block.splitlines() if line.strip()]
        if not block_lines:
            continue

        date_idx: Optional[int] = None
        for idx, line in enumerate(block_lines):
            date_candidate, _ = _split_date_location(line)
            if parse_umap_date_range(date_candidate)[0] is not None:
                date_idx = idx
                break

        if date_idx is None:
            return []

        title_lines = block_lines[:date_idx]
        sub_title = " ".join(title_lines) if title_lines else "Evento Balfolk"
        date_display, location = _split_date_location(block_lines[date_idx])
        body_lines = block_lines[date_idx + 1 :]
        parsed_blocks.append((sub_title, date_display, location, body_lines))

    return parsed_blocks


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
            title = str(props.get("title") or props.get("name") or "Evento Balfolk").strip()
            description = str(props.get("description") or "").strip()

            if title.lower() == _MULTI_EVENT_TITLE:
                multi_blocks = _parse_multi_event_blocks(description)
                if multi_blocks:
                    for sub_title, date_display, location, body_lines in multi_blocks:
                        popup = _build_event_popup(
                            lat=lat,
                            lng=lng,
                            source_id=self.source_id,
                            title=sub_title,
                            date_display=date_display,
                            location=location,
                            body_lines=body_lines,
                            today_iso=today_iso,
                        )
                        if popup is not None:
                            results.append(popup)
                    continue

            lines = [line.strip() for line in description.splitlines() if line.strip()]
            first_line = lines[0] if lines else ""
            remaining_lines = lines[1:]
            date_display, location = _split_date_location(first_line)

            popup = _build_event_popup(
                lat=lat,
                lng=lng,
                source_id=self.source_id,
                title=title,
                date_display=date_display,
                location=location,
                body_lines=remaining_lines,
                today_iso=today_iso,
            )
            if popup is not None:
                results.append(popup)

        self.logger.info("Fetched %d events from %s.", len(results), self.source_name)
        return results


if __name__ == "__main__":
    raise SystemExit(UmapScraper.run_cli())
