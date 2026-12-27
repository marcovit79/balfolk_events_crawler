#!/usr/bin/env python3
"""Portugal Balfolk iCal scraper (Agenda Danças Europeias / Tradballs / Folk Lisboa).

Can be executed standalone:
    python3 src/scrapers/portugal_ical.py -o output/json/portugal.json
"""

from __future__ import annotations

import html
import re
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

# Allow direct script execution (`python3 src/scrapers/portugal_ical.py`)
_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from models.event import EventPopup
from scrapers.base import BaseScraper
from utils.geocoder import CityGeocoder
from utils.ical_utils import ICalEvent, next_occurrence_for_rrule, parse_ical_events

PORTUGAL_ICAL_URL = (
    "https://calendar.google.com/calendar/ical/"
    "europeias.agenda%40gmail.com/public/basic.ics"
)

_HTTP_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_FB_SCHEME_RE = re.compile(r"fb://event/(\d+)")
_PT_POSTAL_CITY_RE = re.compile(r"\b\d{4}-\d{3}\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s-]{1,40})")
_BRACKET_LOC_RE = re.compile(r"\[([^\]]+)\]")
_ADMIN_PREFIX_RE = re.compile(
    r"^(?:freguesia\s+d[aeo]s?\s+|praia\s+fluvial\s+d[aeo]s?\s+|junta\s+de\s+freguesia\s+d[aeo]s?\s+|biblioteca\s+municipal\s+d[aeo]s?\s+)",
    re.IGNORECASE,
)
_GENERIC_TITLE_WORDS = re.compile(
    r"^(?:baile\s+folk|baile|balfolk|festival|tert[úu]lia|dan[çc]as\s+europeias|dan[çc]as|oficina|concerto)\s+(?:com\s+|de\s+|da\s+|do\s+|em\s+|na\s+|no\s+)?",
    re.IGNORECASE,
)
_CLEAN_TRAILING_RE = re.compile(r"[\s·•\-–,:;]+$")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _unwrap_url(url: str) -> str:
    """Unwrap Google Calendar redirect URLs (google.com/url?q=...)."""
    cleaned = url.rstrip(".,;)")
    parsed = urlparse(cleaned)
    if parsed.netloc.endswith("google.com") and parsed.path == "/url":
        target = parse_qs(parsed.query).get("q")
        if target and target[0].startswith(("http://", "https://")):
            return target[0]
    return cleaned


def _extract_primary_link(event: ICalEvent) -> Optional[str]:
    if event.url and event.url.startswith(("http://", "https://")):
        return _unwrap_url(event.url)

    http_match = _HTTP_URL_RE.search(event.description)
    if http_match:
        return _unwrap_url(http_match.group(0))

    fb_match = _FB_SCHEME_RE.search(event.description)
    if fb_match:
        return f"https://www.facebook.com/events/{fb_match.group(1)}/"

    return None


def _extract_location_candidates(event: ICalEvent) -> List[str]:
    """Build ordered city/place candidates from SUMMARY and LOCATION for PT geocoding."""
    candidates: List[str] = []

    def add(raw: str) -> None:
        cleaned = _CLEAN_TRAILING_RE.sub("", raw.strip())
        if cleaned and len(cleaned) >= 2 and cleaned.lower() not in {"portugal", "online"}:
            if cleaned not in candidates:
                candidates.append(cleaned)

    # 1. Convention used in this calendar: "Event Title | City" (or "City [Municipality]")
    if "|" in event.summary:
        after_pipe = event.summary.rsplit("|", 1)[1].strip()
        bracket_match = _BRACKET_LOC_RE.search(after_pipe)
        if bracket_match:
            add(bracket_match.group(1))
        add(_BRACKET_LOC_RE.sub("", after_pipe))

    # 2. Portuguese postal code + city in LOCATION (e.g., "4300-473 PORTO ·")
    if event.location:
        postal_match = _PT_POSTAL_CITY_RE.search(event.location)
        if postal_match:
            add(postal_match.group(1).title())

        # Comma-separated parts (from right to left, skipping "Portugal")
        for part in reversed(event.location.split(",")):
            part_clean = re.sub(r"\b\d{4}-\d{3}\b", "", part).strip()
            if part_clean:
                add(_ADMIN_PREFIX_RE.sub("", part_clean))
                add(part_clean)

    # 3. Fallback: try extracting trailing place from short titles like "Baile Trafaria"
    stripped_title = _GENERIC_TITLE_WORDS.sub("", event.summary).strip()
    if stripped_title and stripped_title != event.summary and len(stripped_title.split()) <= 3:
        add(stripped_title)

    return candidates


def _format_description_snippet(description: str, max_chars: int = 260) -> str:
    """Clean description text for popup display, removing leading 'Evento: ...' URL lines."""
    if not description:
        return ""
    plain = _HTML_TAG_RE.sub(" ", description)
    lines = []
    for raw_line in plain.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.lower().startswith("evento:") and ("http" in line.lower() or "fb://" in line.lower()):
            continue
        lines.append(line)
    joined = " ".join(lines)
    joined = re.sub(r"\s+", " ", joined).strip()
    if len(joined) > max_chars:
        joined = joined[: max_chars - 1].rstrip() + "…"
    return joined


class PortugalIcalScraper(BaseScraper):
    """Scrapes upcoming Portuguese Balfolk events from the shared Agenda Danças Europeias iCal."""

    source_id = "portugal"
    source_name = "Portugal (Agenda Europeias)"

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        geocoder: Optional[CityGeocoder] = None,
    ) -> None:
        super().__init__(session=session)
        self.geocoder = geocoder or CityGeocoder(session=self.session)

    def _resolve_coordinates(self, event: ICalEvent) -> Optional[Tuple[float, float, str]]:
        if event.geo:
            label = event.location or (
                event.summary.rsplit("|", 1)[1].strip() if "|" in event.summary else "Portugal"
            )
            return event.geo[0], event.geo[1], label

        candidates = _extract_location_candidates(event)
        for candidate in candidates:
            coords = self.geocoder.get_coordinates(
                candidate,
                "Portugal",
                country_code="PT",
                strict_country=True,
                language="pt",
            )
            if coords:
                display_loc = event.location or f"{candidate}, Portugal"
                return coords[0], coords[1], display_loc

        self.logger.debug(
            "Skipping Portugal event with unresolved location: summary=%r location=%r candidates=%r",
            event.summary,
            event.location,
            candidates,
        )
        return None

    def fetch(self) -> List[EventPopup]:
        response = self.session.get(
            PORTUGAL_ICAL_URL,
            headers={"Accept": "text/calendar, text/plain, */*"},
            timeout=20,
        )
        response.raise_for_status()
        response.encoding = response.encoding or "utf-8"

        raw_events = parse_ical_events(response.text)
        today = date.today()
        results: List[EventPopup] = []
        seen_keys: set[Tuple[str, str]] = set()

        # Collect RECURRENCE-ID overrides so master recurring VEVENTs skip overridden dates
        overridden_by_uid: Dict[str, List[date]] = {}
        for ev in raw_events:
            if ev.uid and ev.recurrence_id:
                overridden_by_uid.setdefault(ev.uid, []).append(ev.recurrence_id)

        for ev in raw_events:
            if not ev.summary or ev.status == "CANCELLED":
                continue
            if "online" in ev.summary.lower() and not ev.location:
                continue

            is_recurring = False
            start_dt = ev.start_date
            end_dt = ev.end_date or ev.start_date

            if not start_dt:
                continue

            if ev.rrule and ev.uid in overridden_by_uid:
                ev.exdates = list(set(ev.exdates) | set(overridden_by_uid[ev.uid]))

            if end_dt and end_dt < today:
                if ev.rrule:
                    next_occ = next_occurrence_for_rrule(ev, today)
                    if not next_occ:
                        continue
                    start_dt, end_dt = next_occ
                    is_recurring = True
                else:
                    continue
            elif ev.rrule and start_dt in set(ev.exdates):
                next_occ = next_occurrence_for_rrule(ev, max(today, start_dt))
                if not next_occ:
                    continue
                start_dt, end_dt = next_occ
                is_recurring = True

            iso_start = start_dt.isoformat()
            iso_end = (end_dt or start_dt).isoformat()

            dedup_key = (ev.summary.strip().lower(), iso_start)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            resolved = self._resolve_coordinates(ev)
            if not resolved:
                continue
            lat, lng, display_location = resolved

            date_display = iso_start if iso_start == iso_end else f"{iso_start} – {iso_end}"
            primary_link = _extract_primary_link(ev)
            safe_title = html.escape(ev.summary)
            safe_location = html.escape(display_location)
            snippet = _format_description_snippet(ev.description)
            safe_snippet = html.escape(snippet) if snippet else ""

            title_html = (
                f'<a href="{html.escape(primary_link, quote=True)}" target="_blank" '
                f'rel="noopener noreferrer">{safe_title}</a>'
                if primary_link
                else safe_title
            )
            desc_html = f'<p style="margin: 4px 0;">{safe_snippet}</p>' if safe_snippet else ""
            if is_recurring:
                rrule_upper = ev.rrule.upper()
                recur_label = (
                    "Monthly"
                    if "FREQ=MONTHLY" in rrule_upper
                    else "Yearly"
                    if "FREQ=YEARLY" in rrule_upper
                    else "Weekly"
                )
                recurring_badge = (
                    f' <span class="badge badge-event_types" style="background:#f3e8ff;color:#6b21a8;">{recur_label}</span>'
                )
            else:
                recurring_badge = ""

            content_html = (
                f'<h4 style="font-size: 16px;">{date_display}</h4>\n'
                f"<h5>{title_html}</h5>\n"
                '<div class="geopopup-item">\n'
                '  <div class="event_content">\n'
                f'    <p class="event_orgas_bands"><b class="gris">Luogo:</b> {safe_location}</p>\n'
                f"    {desc_html}\n"
                '    <p style="margin-top: 8px;">'
                '<span class="badge badge-event_types">Balfolk</span> '
                '<span class="badge badge-event_types" style="background:#dcfce7;color:#15803d;">Portugal (Agenda)</span>'
                f"{recurring_badge}"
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
                    start_date=iso_start,
                    end_date=iso_end,
                )
            )

        self.logger.info("Fetched %d upcoming events from %s.", len(results), self.source_name)
        return results


if __name__ == "__main__":
    raise SystemExit(PortugalIcalScraper.run_cli())
