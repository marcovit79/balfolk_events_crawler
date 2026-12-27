"""Date normalization utilities ported from shared/utils/date.utils.ts."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Dict, Optional, Tuple

MONTH_MAP: Dict[str, str] = {
    "janvier": "01", "janv": "01", "jan": "01", "gennaio": "01", "gen": "01",
    "fevrier": "02", "fevr": "02", "fev": "02", "febbraio": "02", "feb": "02",
    "mars": "03", "marzo": "03", "mar": "03",
    "avril": "04", "avr": "04", "aprile": "04", "apr": "04",
    "mai": "05", "maggio": "05", "mag": "05",
    "juin": "06", "giugno": "06", "giu": "06",
    "juillet": "07", "juil": "07", "jul": "07", "luglio": "07", "lug": "07",
    "aout": "08", "aou": "08", "agosto": "08", "ago": "08",
    "septembre": "09", "sept": "09", "sep": "09", "settembre": "09", "sett": "09", "set": "09",
    "octobre": "10", "oct": "10", "ottobre": "10", "ott": "10",
    "novembre": "11", "nov": "11",
    "decembre": "12", "dec": "12", "dicembre": "12", "dic": "12",
}

_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_SLASH_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_YEAR_RE = re.compile(r"^\d{4}$")
_DAY_RE = re.compile(r"^\d{1,2}$")
_DASH_SEP = r"[\-–—]"
_MONTH_TOKEN = r"([a-zA-Z\u00C0-\u017F]+)\.?"
_UMAP_CROSS_YEAR_RE = re.compile(
    rf"(\d{{1,2}})\s+{_MONTH_TOKEN}\s+(\d{{4}})\s*{_DASH_SEP}\s*(\d{{1,2}})\s+{_MONTH_TOKEN}\s+(\d{{4}})",
    re.IGNORECASE,
)
_UMAP_CROSS_MONTH_RE = re.compile(
    rf"(\d{{1,2}})\s+{_MONTH_TOKEN}\s*{_DASH_SEP}\s*(\d{{1,2}})\s+{_MONTH_TOKEN}\s+(\d{{4}})",
    re.IGNORECASE,
)
_UMAP_RANGE_RE = re.compile(
    rf"(\d{{1,2}})\s*{_DASH_SEP}\s*(\d{{1,2}})\s+{_MONTH_TOKEN}\s+(\d{{4}})",
    re.IGNORECASE,
)
_UMAP_SINGLE_RE = re.compile(
    rf"(\d{{1,2}})\s+{_MONTH_TOKEN}\s+(\d{{4}})",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    """Strip diacritics and lowercase text for accent-insensitive month lookups."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.lower()


def _valid_iso_date(year: str, month: str, day: str) -> Optional[str]:
    """Validate (year, month, day) as a real calendar date and return YYYY-MM-DD."""
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except (TypeError, ValueError):
        return None


def parse_date_to_iso(raw_date: Optional[str]) -> Optional[str]:
    """Convert ISO, DD/MM/YYYY, or French/Italian textual dates into YYYY-MM-DD.

    Returns None if raw_date cannot be parsed into a valid calendar date.
    """
    if not raw_date:
        return None

    cleaned = raw_date.strip().replace(".", "")

    # 1. Direct match YYYY-MM-DD
    iso_match = _ISO_RE.match(cleaned)
    if iso_match:
        y, m, d = iso_match.groups()
        return _valid_iso_date(y, m, d)

    # 2. Direct match DD/MM/YYYY
    slash_match = _SLASH_RE.match(cleaned)
    if slash_match:
        d, m, y = slash_match.groups()
        return _valid_iso_date(y, m, d)

    # 3. Textual date parsing (French / Italian)
    tokens = cleaned.split()
    year: Optional[str] = None
    month: Optional[str] = None
    day: Optional[str] = None

    for token in tokens:
        if _YEAR_RE.match(token):
            year = token
        elif _DAY_RE.match(token) and not day:
            day = token
        else:
            normalized_token = normalize_text(token)
            if normalized_token in MONTH_MAP:
                month = MONTH_MAP[normalized_token]

    if year and month and day:
        return _valid_iso_date(year, month, day)

    return None


def parse_umap_date_range(date_part: str) -> Tuple[Optional[str], Optional[str]]:
    """Parse Italian/French single or multi-day date ranges from uMap descriptions."""
    cleaned = date_part.strip()

    # 1. Cross-year range: e.g. "29 dicembre 2026 - 1 gennaio 2027"
    cross_year_match = _UMAP_CROSS_YEAR_RE.search(cleaned)
    if cross_year_match:
        d1, m1_raw, y1, d2, m2_raw, y2 = cross_year_match.groups()
        m1 = MONTH_MAP.get(normalize_text(m1_raw))
        m2 = MONTH_MAP.get(normalize_text(m2_raw))
        if m1 and m2:
            start_iso = _valid_iso_date(y1, m1, d1)
            end_iso = _valid_iso_date(y2, m2, d2)
            if start_iso and end_iso:
                return start_iso, end_iso

    # 2. Cross-month range: e.g. "30 novembre - 2 dicembre 2026"
    cross_month_match = _UMAP_CROSS_MONTH_RE.search(cleaned)
    if cross_month_match:
        d1, m1_raw, d2, m2_raw, y = cross_month_match.groups()
        m1 = MONTH_MAP.get(normalize_text(m1_raw))
        m2 = MONTH_MAP.get(normalize_text(m2_raw))
        if m1 and m2:
            # Handle Dec -> Jan year rollover if only the ending year is specified
            y1 = str(int(y) - 1) if int(m1) > int(m2) else y
            start_iso = _valid_iso_date(y1, m1, d1)
            end_iso = _valid_iso_date(y, m2, d2)
            if start_iso and end_iso:
                return start_iso, end_iso

    # 3. Same-month multi-day range: e.g. "5-7 dicembre 2026"
    range_match = _UMAP_RANGE_RE.search(cleaned)
    if range_match:
        d1, d2, month_raw, y = range_match.groups()
        month = MONTH_MAP.get(normalize_text(month_raw))
        if month:
            start_iso = _valid_iso_date(y, month, d1)
            end_iso = _valid_iso_date(y, month, d2)
            if start_iso and end_iso:
                return start_iso, end_iso

    # 4. Single day with potential weekday: e.g. "Domenica 17 dicembre 2026"
    single_match = _UMAP_SINGLE_RE.search(cleaned)
    if single_match:
        d, month_raw, y = single_match.groups()
        month = MONTH_MAP.get(normalize_text(month_raw))
        if month:
            iso = _valid_iso_date(y, month, d)
            if iso:
                return iso, iso

    # 5. Fallback to parse_date_to_iso
    fallback_iso = parse_date_to_iso(cleaned)
    if fallback_iso:
        return fallback_iso, fallback_iso

    return None, None
