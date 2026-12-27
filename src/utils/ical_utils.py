"""Lightweight, zero-dependency RFC 5545 iCalendar (.ics) parser."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

_FOLDED_LINE_RE = re.compile(r"\r?\n[ \t]")
_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})")
_UNTIL_RE = re.compile(r"UNTIL=(\d{8})", re.IGNORECASE)
_COUNT_RE = re.compile(r"COUNT=(\d+)", re.IGNORECASE)
_INTERVAL_RE = re.compile(r"INTERVAL=(\d+)", re.IGNORECASE)
_FREQ_RE = re.compile(r"FREQ=([A-Z]+)", re.IGNORECASE)
_BYDAY_RE = re.compile(r"BYDAY=([+-]?\d*[A-Z]{2}(?:,[+-]?\d*[A-Z]{2})*)", re.IGNORECASE)
_BYDAY_TOKEN_RE = re.compile(r"^([+-]?\d+)?([A-Z]{2})$")
_BYMONTHDAY_RE = re.compile(r"BYMONTHDAY=([+-]?\d+(?:,[+-]?\d+)*)", re.IGNORECASE)
_UNESCAPE_RE = re.compile(r"\\(r\\n|[nN,;\\])")

_ICAL_WEEKDAY_MAP: Dict[str, int] = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}


@dataclass
class ICalEvent:
    """Normalized representation of a VEVENT block."""

    uid: str
    summary: str
    start_date: Optional[date]
    end_date: Optional[date]
    location: str = ""
    description: str = ""
    url: str = ""
    status: str = ""
    rrule: str = ""
    geo: Optional[Tuple[float, float]] = None
    exdates: List[date] = field(default_factory=list)
    recurrence_id: Optional[date] = None
    is_all_day: bool = False


def unescape_ical_text(value: str) -> str:
    """Unescape RFC 5545 TEXT property sequences in a single pass."""
    def _replace(match: re.Match[str]) -> str:
        seq = match.group(1)
        if seq in ("n", "N", "r\\n"):
            return "\n"
        return seq

    return _UNESCAPE_RE.sub(_replace, value).strip()


def _parse_ical_date(raw_value: str) -> Optional[date]:
    match = _DATE_RE.match(raw_value.strip())
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_geo(raw_geo: str) -> Optional[Tuple[float, float]]:
    if ";" not in raw_geo:
        return None
    parts = raw_geo.split(";", 1)
    try:
        return float(parts[0]), float(parts[1])
    except ValueError:
        return None


def _nth_weekday_in_month(year: int, month: int, weekday: int, nth: int) -> Optional[date]:
    """Return the nth (positive from start, negative from end) weekday in a month."""
    days_in_month = calendar.monthrange(year, month)[1]
    matching_days = [
        day for day in range(1, days_in_month + 1)
        if date(year, month, day).weekday() == weekday
    ]
    if not matching_days:
        return None
    if nth > 0:
        idx = nth - 1
        return date(year, month, matching_days[idx]) if idx < len(matching_days) else None
    if nth < 0:
        idx = len(matching_days) + nth
        return date(year, month, matching_days[idx]) if idx >= 0 else None
    return None


def _monthly_candidates(
    year: int,
    month: int,
    byday_tokens: List[Tuple[Optional[int], int]],
    bymonthdays: List[int],
    default_day: int,
) -> List[date]:
    days_in_month = calendar.monthrange(year, month)[1]
    candidates: set[date] = set()

    if byday_tokens:
        for nth, weekday in byday_tokens:
            if nth is not None:
                dt = _nth_weekday_in_month(year, month, weekday, nth)
                if dt:
                    candidates.add(dt)
            else:
                for day in range(1, days_in_month + 1):
                    dt = date(year, month, day)
                    if dt.weekday() == weekday:
                        candidates.add(dt)
    elif bymonthdays:
        for dom in bymonthdays:
            actual = dom if dom > 0 else days_in_month + 1 + dom
            if 1 <= actual <= days_in_month:
                candidates.add(date(year, month, actual))
    else:
        if 1 <= default_day <= days_in_month:
            candidates.add(date(year, month, default_day))

    return sorted(candidates)


def next_occurrence_for_rrule(
    event: ICalEvent,
    reference_date: date,
) -> Optional[Tuple[date, date]]:
    """Compute the next active occurrence (>= reference_date) for recurring VEVENTs.

    Supports FREQ=WEEKLY, FREQ=MONTHLY, and FREQ=YEARLY with INTERVAL, UNTIL, COUNT,
    BYDAY (including ordinal positions like 1SA, -1SU), BYMONTHDAY, and EXDATE.
    Returns (start_date, end_date) or None if the recurrence has ended or cannot be expanded.
    """
    if not event.rrule or not event.start_date:
        return None

    until_match = _UNTIL_RE.search(event.rrule)
    until_date: Optional[date] = None
    if until_match:
        until_date = _parse_ical_date(until_match.group(1))
        if until_date and until_date < reference_date:
            return None

    freq_match = _FREQ_RE.search(event.rrule)
    if not freq_match:
        return None
    freq = freq_match.group(1).upper()

    interval_match = _INTERVAL_RE.search(event.rrule)
    interval = max(1, int(interval_match.group(1))) if interval_match else 1

    count_match = _COUNT_RE.search(event.rrule)
    max_count = int(count_match.group(1)) if count_match else None
    if max_count is not None and max_count <= 0:
        return None

    duration = (
        (event.end_date - event.start_date)
        if event.end_date and event.end_date >= event.start_date
        else timedelta(days=0)
    )
    exdate_set = set(event.exdates)

    if freq == "WEEKLY":
        byday_match = _BYDAY_RE.search(event.rrule)
        target_weekdays: List[int] = []
        if byday_match:
            for raw_tok in byday_match.group(1).split(","):
                tok_match = _BYDAY_TOKEN_RE.match(raw_tok.strip().upper())
                if tok_match and tok_match.group(2) in _ICAL_WEEKDAY_MAP:
                    wd = _ICAL_WEEKDAY_MAP[tok_match.group(2)]
                    if wd not in target_weekdays:
                        target_weekdays.append(wd)
            target_weekdays.sort()
        else:
            target_weekdays = [event.start_date.weekday()]

        if not target_weekdays:
            return None

        start_week_monday = event.start_date - timedelta(days=event.start_date.weekday())
        occurrence_count = 0

        if max_count is not None:
            # Count exact occurrences from event.start_date when COUNT is bounded
            week_index = 0
            while occurrence_count < max_count:
                week_monday = start_week_monday + timedelta(weeks=week_index * interval)
                for wd in target_weekdays:
                    candidate = week_monday + timedelta(days=wd)
                    if candidate < event.start_date:
                        continue
                    if until_date and candidate > until_date:
                        return None
                    occurrence_count += 1
                    if candidate >= reference_date and candidate not in exdate_set:
                        return candidate, candidate + duration
                    if occurrence_count >= max_count:
                        return None
                week_index += 1
            return None

        # Unbounded by COUNT: jump straight to the week of max(reference_date, event.start_date)
        probe_start = max(reference_date, event.start_date)
        probe_monday = probe_start - timedelta(days=probe_start.weekday())
        weeks_since = max(0, (probe_monday - start_week_monday).days // 7)
        first_step = (weeks_since + interval - 1) // interval

        for step in range(first_step, first_step + 10):
            week_monday = start_week_monday + timedelta(weeks=step * interval)
            for wd in target_weekdays:
                candidate = week_monday + timedelta(days=wd)
                if candidate < probe_start:
                    continue
                if until_date and candidate > until_date:
                    return None
                if candidate in exdate_set:
                    continue
                return candidate, candidate + duration
        return None

    if freq == "MONTHLY":
        byday_tokens: List[Tuple[Optional[int], int]] = []
        byday_match = _BYDAY_RE.search(event.rrule)
        if byday_match:
            for raw_tok in byday_match.group(1).split(","):
                tok_match = _BYDAY_TOKEN_RE.match(raw_tok.strip().upper())
                if tok_match and tok_match.group(2) in _ICAL_WEEKDAY_MAP:
                    nth = int(tok_match.group(1)) if tok_match.group(1) else None
                    byday_tokens.append((nth, _ICAL_WEEKDAY_MAP[tok_match.group(2)]))

        bymonthdays: List[int] = []
        bymonthday_match = _BYMONTHDAY_RE.search(event.rrule)
        if bymonthday_match:
            bymonthdays = [int(x) for x in bymonthday_match.group(1).split(",")]

        start_total_months = event.start_date.year * 12 + (event.start_date.month - 1)
        ref_total_months = reference_date.year * 12 + (reference_date.month - 1)

        if max_count is not None:
            occurrence_count = 0
            step = 0
            max_steps = max_count * 2 + 24
            while step < max_steps and occurrence_count < max_count:
                total_m = start_total_months + step * interval
                year, month = divmod(total_m, 12)
                month += 1
                for candidate in _monthly_candidates(
                    year, month, byday_tokens, bymonthdays, event.start_date.day
                ):
                    if candidate < event.start_date:
                        continue
                    if until_date and candidate > until_date:
                        return None
                    occurrence_count += 1
                    if candidate >= reference_date and candidate not in exdate_set:
                        return candidate, candidate + duration
                    if occurrence_count >= max_count:
                        return None
                step += 1
            return None

        months_since = max(0, ref_total_months - start_total_months)
        first_step = (months_since + interval - 1) // interval
        # Also check previous step in case we are mid-month of an active interval month
        if first_step > 0 and (first_step - 1) * interval == months_since:
            first_step -= 1

        for step in range(first_step, first_step + 24):
            total_m = start_total_months + step * interval
            year, month = divmod(total_m, 12)
            month += 1
            for candidate in _monthly_candidates(
                year, month, byday_tokens, bymonthdays, event.start_date.day
            ):
                if candidate < max(reference_date, event.start_date):
                    continue
                if until_date and candidate > until_date:
                    return None
                if candidate in exdate_set:
                    continue
                return candidate, candidate + duration
        return None

    if freq == "YEARLY":
        occurrence_count = 0
        years_since = max(0, reference_date.year - event.start_date.year)
        start_step = 0 if max_count is not None else max(0, (years_since // interval))

        for step in range(start_step, start_step + (max_count + 5 if max_count else 10)):
            year = event.start_date.year + step * interval
            try:
                candidate = date(year, event.start_date.month, event.start_date.day)
            except ValueError:
                continue
            if candidate < event.start_date:
                continue
            if until_date and candidate > until_date:
                return None
            if max_count is not None:
                occurrence_count += 1
            if candidate >= reference_date and candidate not in exdate_set:
                return candidate, candidate + duration
            if max_count is not None and occurrence_count >= max_count:
                return None
        return None

    return None


def parse_ical_events(ics_text: str) -> List[ICalEvent]:
    """Parse all VEVENT entries from an iCalendar document."""
    unfolded = _FOLDED_LINE_RE.sub("", ics_text)
    events: List[ICalEvent] = []

    in_vevent = False
    in_valarm = False
    props: Dict[str, str] = {}
    params: Dict[str, str] = {}
    exdates: List[date] = []

    for raw_line in unfolded.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        upper_line = line.upper()
        if upper_line == "BEGIN:VEVENT":
            in_vevent = True
            in_valarm = False
            props = {}
            params = {}
            exdates = []
            continue

        if in_vevent and upper_line == "BEGIN:VALARM":
            in_valarm = True
            continue

        if in_vevent and upper_line == "END:VALARM":
            in_valarm = False
            continue

        if upper_line == "END:VEVENT" and in_vevent:
            in_vevent = False
            in_valarm = False
            start_raw = props.get("DTSTART", "")
            end_raw = props.get("DTEND", "")
            is_all_day = "VALUE=DATE" in params.get("DTSTART", "").upper() or (
                len(start_raw) == 8 and start_raw.isdigit()
            )
            start_dt = _parse_ical_date(start_raw)
            end_dt = _parse_ical_date(end_raw)

            # In RFC 5545, all-day DTEND is exclusive (next day)
            if is_all_day and start_dt and end_dt and end_dt > start_dt:
                end_dt = end_dt - timedelta(days=1)
            if start_dt and not end_dt:
                end_dt = start_dt

            events.append(
                ICalEvent(
                    uid=props.get("UID", ""),
                    summary=unescape_ical_text(props.get("SUMMARY", "")),
                    start_date=start_dt,
                    end_date=end_dt,
                    location=unescape_ical_text(props.get("LOCATION", "")),
                    description=unescape_ical_text(props.get("DESCRIPTION", "")),
                    url=unescape_ical_text(props.get("URL", "")),
                    status=props.get("STATUS", "").upper(),
                    rrule=props.get("RRULE", ""),
                    geo=_parse_geo(props.get("GEO", "")),
                    exdates=exdates,
                    recurrence_id=_parse_ical_date(props.get("RECURRENCE-ID", "")),
                    is_all_day=is_all_day,
                )
            )
            continue

        if not in_vevent or in_valarm or ":" not in line:
            continue

        left, value = line.split(":", 1)
        if ";" in left:
            name, param_str = left.split(";", 1)
        else:
            name, param_str = left, ""
        name = name.upper()

        if name == "EXDATE":
            for part in value.split(","):
                parsed_ex = _parse_ical_date(part)
                if parsed_ex:
                    exdates.append(parsed_ex)
        else:
            props[name] = value
            if param_str:
                params[name] = param_str

    return events
