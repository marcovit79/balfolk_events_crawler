"""Helpers for diffing Balfolk event snapshots and formatting new-event notifications."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from models.event import EventPopup
from utils.date_utils import parse_date_to_iso
from utils.geocoder import reverse_geocode_coordinates

_H5_RE = re.compile(r"<h5[^>]*>([\s\S]*?)</h5>", re.IGNORECASE)
_H4_H5_PAIR_RE = re.compile(
    r"<h4[^>]*>([\s\S]*?)</h4>\s*<h5[^>]*>([\s\S]*?)</h5>",
    re.IGNORECASE,
)
_HREF_RE = re.compile(r"""href\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.IGNORECASE)
_LUOGO_RE = re.compile(
    r"<b[^>]*>\s*Luogo:\s*</b>\s*([^<\n]+)",
    re.IGNORECASE,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")

SOURCE_LABELS = {
    "agendatrad": "AgendaTrad",
    "umap": "TuttoBalfolk",
    "folkdance": "Folkdance.page",
    "portugal": "Portugal",
}


@dataclass(frozen=True)
class DiffEvent:
    """Normalized logical event extracted from an EventPopup for cross-run diffing."""

    source: str
    start_date: Optional[str]
    end_date: Optional[str]
    title: str
    location: str
    lat: float
    lng: float
    url: str = ""
    fallback_descriptor: str = ""


def _strip_html(raw: str) -> str:
    return " ".join(html.unescape(_HTML_TAG_RE.sub("", raw)).split())


def _extract_href(raw_html: str) -> str:
    match = _HREF_RE.search(raw_html or "")
    if not match:
        return ""
    candidate = html.unescape((match.group(1) or match.group(2) or "").strip())
    return candidate if candidate.startswith(("http://", "https://")) else ""


def extract_event_title(event: EventPopup) -> str:
    """Extract a clean plain-text event title from the popup HTML."""
    match = _H5_RE.search(event.content or "")
    if not match:
        return ""
    return _strip_html(match.group(1))


def extract_event_url(event: EventPopup) -> str:
    """Extract the primary HTTP(S) URL from the popup's <h5> heading when present."""
    match = _H5_RE.search(event.content or "")
    if not match:
        return ""
    return _extract_href(match.group(1))


def extract_event_location(event: EventPopup) -> str:
    """Extract the plain-text location from the popup HTML when present."""
    match = _LUOGO_RE.search(event.content or "")
    if not match:
        return ""
    return " ".join(html.unescape(match.group(1)).split())


def expand_popup_events(event: EventPopup) -> List[DiffEvent]:
    """Expand an EventPopup into one or more logical DiffEvent entries.

    Handles multi-event venue popups (e.g. AgendaTrad combining multiple events at the
    same coordinates in non-deterministic order inside a single popup HTML payload).
    """
    pairs = _H4_H5_PAIR_RE.findall(event.content or "")
    if len(pairs) > 1:
        entries: List[DiffEvent] = []
        for raw_date_html, raw_title_html in pairs:
            date_text = _strip_html(raw_date_html)
            iso_date = parse_date_to_iso(date_text) or event.start_date
            title = _strip_html(raw_title_html)
            entries.append(
                DiffEvent(
                    source=event.source,
                    start_date=iso_date,
                    end_date=iso_date,
                    title=title,
                    location="",
                    lat=event.lat,
                    lng=event.lng,
                    url=_extract_href(raw_title_html),
                )
            )
        return entries

    title = extract_event_title(event)
    fallback = "" if title else " ".join((event.content or "").split()).lower()
    return [
        DiffEvent(
            source=event.source,
            start_date=event.start_date,
            end_date=event.end_date,
            title=title,
            location=extract_event_location(event),
            lat=event.lat,
            lng=event.lng,
            url=extract_event_url(event),
            fallback_descriptor=fallback,
        )
    ]


def event_identity_key(entry: DiffEvent) -> Tuple[str, str, str, str, float, float]:
    """Build a stable identity key for comparing logical events across extractions."""
    descriptor = entry.title.lower() if entry.title else entry.fallback_descriptor
    return (
        entry.source,
        entry.start_date or "",
        entry.end_date or "",
        descriptor,
        round(float(entry.lat), 4),
        round(float(entry.lng), 4),
    )


def _event_sort_key(entry: DiffEvent) -> Tuple[str, str, str, str]:
    start = entry.start_date or entry.end_date or "9999-99-99"
    end = entry.end_date or entry.start_date or "9999-99-99"
    return (start, end, entry.title.lower(), entry.source)


def find_new_events(
    current_events: Sequence[EventPopup],
    previous_events: Sequence[EventPopup],
) -> List[DiffEvent]:
    """Return events present in current_events and absent in previous_events, ordered by date."""
    previous_keys = {
        event_identity_key(entry)
        for popup in previous_events
        for entry in expand_popup_events(popup)
    }
    seen_new_keys: set[Tuple[str, str, str, str, float, float]] = set()
    new_events: List[DiffEvent] = []

    for popup in current_events:
        for entry in expand_popup_events(popup):
            key = event_identity_key(entry)
            if key not in previous_keys and key not in seen_new_keys:
                seen_new_keys.add(key)
                new_events.append(entry)

    new_events.sort(key=_event_sort_key)
    return new_events


def enrich_missing_locations(
    events: Sequence[DiffEvent],
    reverse_geocoder: Optional[Callable[[float, float], Optional[str]]] = None,
    max_lookups: int = 25,
) -> List[DiffEvent]:
    """Populate missing human-readable locations via reverse geocoding (cached by coords)."""
    resolver = reverse_geocoder or reverse_geocode_coordinates
    cache: Dict[Tuple[float, float], Optional[str]] = {}
    lookups = 0
    enriched: List[DiffEvent] = []

    for event in events:
        if event.location:
            enriched.append(event)
            continue

        coord_key = (round(float(event.lat), 3), round(float(event.lng), 3))
        if coord_key not in cache:
            if lookups < max_lookups:
                cache[coord_key] = resolver(event.lat, event.lng)
                lookups += 1
            else:
                cache[coord_key] = None

        resolved_loc = cache[coord_key]
        enriched.append(replace(event, location=resolved_loc) if resolved_loc else event)

    return enriched


def _group_date_key(entry: DiffEvent) -> str:
    return entry.start_date or entry.end_date or "Date TBD"


def _maps_url(entry: DiffEvent) -> str:
    return f"https://www.google.com/maps?q={entry.lat:.4f},{entry.lng:.4f}"


def _position_text(entry: DiffEvent, max_chars: int = 100) -> str:
    if entry.location:
        loc = entry.location
        if len(loc) > max_chars:
            loc = loc[: max_chars - 1].rstrip() + "…"
        return loc
    return f"{entry.lat:.4f}, {entry.lng:.4f}"


def format_event_line(entry: DiffEvent) -> str:
    """Format a single DiffEvent into a plain-text bullet (used under a date group header)."""
    title = entry.title or "Untitled event"
    source_label = SOURCE_LABELS.get(entry.source, entry.source)
    end_part = (
        f" (→ {entry.end_date})"
        if entry.start_date and entry.end_date and entry.end_date != entry.start_date
        else ""
    )
    coords = f"{entry.lat:.4f}, {entry.lng:.4f}"
    pos = f"{entry.location} ({coords})" if entry.location else coords
    return f"- {title}{end_part} — 📍 {pos} [{source_label}]"


def format_event_html_line(entry: DiffEvent, max_title_chars: int = 160) -> str:
    """Format a single DiffEvent using Telegram-compatible HTML tags (under a date group header)."""
    raw_title = entry.title or "Untitled event"
    if len(raw_title) > max_title_chars:
        raw_title = raw_title[: max_title_chars - 1].rstrip() + "…"
    safe_title = html.escape(raw_title)

    if entry.url:
        safe_url = html.escape(entry.url, quote=True)
        title_html = f'<a href="{safe_url}"><b>{safe_title}</b></a>'
    else:
        title_html = f"<b>{safe_title}</b>"

    end_part = (
        f" <code>(→ {html.escape(entry.end_date)})</code>"
        if entry.start_date and entry.end_date and entry.end_date != entry.start_date
        else ""
    )

    safe_pos = html.escape(_position_text(entry))
    safe_map_url = html.escape(_maps_url(entry), quote=True)
    pos_html = f'📍 <a href="{safe_map_url}">{safe_pos}</a>'

    source_label = html.escape(SOURCE_LABELS.get(entry.source, entry.source))
    return f"• {title_html}{end_part} — {pos_html} <i>({source_label})</i>"


def _group_events_by_date(events: Sequence[DiffEvent]) -> List[Tuple[str, List[DiffEvent]]]:
    sorted_events = sorted(events, key=_event_sort_key)
    return [
        (group_date, list(group_items))
        for group_date, group_items in groupby(sorted_events, key=_group_date_key)
    ]


def _pack_grouped_messages(
    header: str,
    groups: Sequence[Tuple[str, Sequence[str]]],
    max_length: int,
) -> List[str]:
    """Pack (date_header, item_lines) groups into messages <= max_length without orphan headers."""
    messages: List[str] = []
    current = header

    for group_header, item_lines in groups:
        for idx, line in enumerate(item_lines):
            if idx == 0:
                block = f"{group_header}\n{line}"
                joiner = "\n\n" if current else ""
            else:
                block = line
                joiner = "\n"

            candidate = f"{current}{joiner}{block}" if current else block
            if len(candidate) <= max_length:
                current = candidate
            else:
                if current:
                    messages.append(current)
                # Start new message with the group header so context is preserved
                continuation_block = f"{group_header}\n{line}"
                current = (
                    continuation_block
                    if len(continuation_block) <= max_length
                    else line
                )

    if current:
        messages.append(current)

    return messages


def format_new_events_messages(
    new_events: Sequence[DiffEvent],
    prev_timestamp: str,
    max_length: int = 4096,
) -> List[str]:
    """Build one or more plain-text messages listing new events sorted and grouped by date."""
    header = f"New balfolk events ({len(new_events)}) respect {prev_timestamp}:"
    grouped = _group_events_by_date(new_events)
    formatted_groups: List[Tuple[str, List[str]]] = []
    for group_date, items in grouped:
        lines = [
            line if len(line) <= max_length else line[: max_length - 1] + "…"
            for line in (format_event_line(event) for event in items)
        ]
        formatted_groups.append((f"{group_date}:", lines))

    return _pack_grouped_messages(header, formatted_groups, max_length=max_length)


def format_new_events_html_messages(
    new_events: Sequence[DiffEvent],
    prev_timestamp: str,
    max_length: int = 4096,
) -> List[str]:
    """Build one or more Telegram HTML messages sorted and grouped by date within max_length."""
    count = len(new_events)
    noun = "event" if count == 1 else "events"
    header = (
        f"🎵 <b>{count} new Balfolk {noun}</b> "
        f"<i>(respect {html.escape(prev_timestamp)})</i>"
    )
    grouped = _group_events_by_date(new_events)
    formatted_groups: List[Tuple[str, List[str]]] = []

    for group_date, items in grouped:
        group_header = f"📅 <b>{html.escape(group_date)}</b>"
        lines: List[str] = []
        for event in items:
            line = format_event_html_line(event)
            if len(group_header) + 1 + len(line) > max_length:
                short_event = replace(event, url="", location="")
                budget = max(20, max_length - len(group_header) - 120)
                line = format_event_html_line(short_event, max_title_chars=budget)
            lines.append(line)
        formatted_groups.append((group_header, lines))

    return _pack_grouped_messages(header, formatted_groups, max_length=max_length)


def format_no_new_events_html_message(prev_timestamp: str) -> str:
    """Build a Telegram HTML message indicating no new events were found."""
    return (
        f"ℹ️ <b>No new balfolk events</b> "
        f"<i>(respect {html.escape(prev_timestamp)})</i>"
    )
