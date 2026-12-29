"""JSON persistence, timestamped-filename, and retention helpers for Balfolk outputs."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from models.event import EventPopup

DEFAULT_RETENTION_DAYS = 7
DATE_SUFFIX_FORMAT = "%Y%m%d"
DATETIME_SUFFIX_FORMAT = "%Y%m%d_%H%M%S"
_DATE_STAMP_RE = re.compile(r"^\d{8}$")
_DATETIME_STAMP_RE = re.compile(r"^\d{8}_\d{6}$")
logger = logging.getLogger(__name__)


def format_timestamp_suffix(run_dt: Optional[datetime] = None) -> str:
    """Return a YYYYMMDD_HHMMSS string for run_dt (defaulting to current local time)."""
    return (run_dt or datetime.now()).strftime(DATETIME_SUFFIX_FORMAT)


def append_timestamp_suffix(
    path: Path,
    run_dt: Optional[datetime] = None,
    sep: str = "_",
) -> Path:
    """Append a YYYYMMDD_HHMMSS suffix before the file extension, leaving the extension unaltered."""
    stamp = format_timestamp_suffix(run_dt)
    suffix_token = f"{sep}{stamp}"
    if path.stem.endswith(suffix_token):
        return path
    return path.with_name(f"{path.stem}{suffix_token}{path.suffix}")


def parse_timestamped_filename(
    path: Path,
    base_stem: str,
    ext: str,
    sep: str = "_",
) -> Optional[Tuple[datetime, bool]]:
    """Extract timestamp from '<base_stem><sep>YYYYMMDD_HHMMSS<ext>' or legacy '<base_stem><sep>YYYYMMDD<ext>'.

    Returns (parsed_datetime, has_time_component), or None if the filename does not match.
    """
    normalized_ext = ext if ext.startswith(".") else f".{ext}"
    if path.suffix.lower() != normalized_ext.lower():
        return None
    prefix = f"{base_stem}{sep}"
    if not path.stem.startswith(prefix):
        return None
    stamp_part = path.stem[len(prefix) :]

    if _DATETIME_STAMP_RE.match(stamp_part):
        try:
            return datetime.strptime(stamp_part, DATETIME_SUFFIX_FORMAT), True
        except ValueError:
            return None

    if _DATE_STAMP_RE.match(stamp_part):
        try:
            return datetime.strptime(stamp_part, DATE_SUFFIX_FORMAT), False
        except ValueError:
            return None

    return None


def format_snapshot_timestamp(
    path: Path,
    base_stem: str,
    ext: str = ".json",
    sep: str = "_",
) -> str:
    """Return a human-readable execution timestamp for a snapshot file."""
    parsed = parse_timestamped_filename(path, base_stem, ext, sep=sep)
    if parsed is not None:
        dt, has_time = parsed
        return dt.strftime("%Y-%m-%d %H:%M:%S") if has_time else dt.strftime("%Y-%m-%d")

    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        return mtime.strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return path.name


def list_dated_json_snapshots(
    json_dir: Path,
    base_stem: str,
    sep: str = "_",
) -> List[Path]:
    """Return all valid timestamped JSON snapshots for base_stem, ordered newest-first."""
    if not json_dir.is_dir():
        return []

    matches: List[Tuple[datetime, str, Path]] = []
    for candidate in json_dir.glob(f"{base_stem}{sep}*.json"):
        if not candidate.is_file():
            continue
        parsed = parse_timestamped_filename(candidate, base_stem, ".json", sep=sep)
        if parsed is not None:
            dt, _ = parsed
            matches.append((dt, candidate.name, candidate))

    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in matches]


def find_latest_json(
    json_dir: Path,
    base_stem: str,
    run_dt: Optional[datetime] = None,
    sep: str = "_",
    exclude: Optional[Path] = None,
) -> Optional[Path]:
    """Resolve a JSON snapshot: exact run_dt -> latest timestamped file -> legacy unsuffixed file.

    When `exclude` is given, that file path is skipped (useful for finding the previous run).
    """
    if not json_dir.is_dir():
        return None

    excluded_resolved = exclude.resolve() if exclude is not None else None

    def _is_excluded(candidate: Path) -> bool:
        return excluded_resolved is not None and candidate.resolve() == excluded_resolved

    if run_dt is not None:
        exact_path = append_timestamp_suffix(json_dir / f"{base_stem}.json", run_dt=run_dt, sep=sep)
        if exact_path.is_file() and not _is_excluded(exact_path):
            return exact_path

    for candidate in list_dated_json_snapshots(json_dir, base_stem, sep=sep):
        if not _is_excluded(candidate):
            return candidate

    legacy_path = json_dir / f"{base_stem}.json"
    if legacy_path.is_file() and not _is_excluded(legacy_path):
        return legacy_path

    return None


def prune_old_dated_files(
    directory: Path,
    stems: Sequence[str],
    ext: str,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    reference_date: Optional[date | datetime] = None,
    sep: str = "_",
) -> List[Path]:
    """Delete timestamped output files older than the last `retention_days` calendar days.

    Matches both '<stem>_YYYYMMDD_HHMMSS<ext>' and legacy '<stem>_YYYYMMDD<ext>'.
    Keeps files with date >= (reference_date - timedelta(days=retention_days - 1)),
    retaining `retention_days` inclusive daily windows (e.g., 7 days total).
    Non-matching or unsuffixed files are never touched.
    """
    if retention_days <= 0 or not directory.is_dir():
        return []

    normalized_ext = ext if ext.startswith(".") else f".{ext}"
    if isinstance(reference_date, datetime):
        ref_date = reference_date.date()
    elif isinstance(reference_date, date):
        ref_date = reference_date
    else:
        ref_date = date.today()
    cutoff_date = ref_date - timedelta(days=retention_days - 1)
    deleted: List[Path] = []

    for stem in stems:
        for candidate in sorted(directory.glob(f"{stem}{sep}*{normalized_ext}")):
            if not candidate.is_file() or candidate.is_symlink():
                continue
            parsed = parse_timestamped_filename(candidate, stem, normalized_ext, sep=sep)
            if parsed is not None and parsed[0].date() < cutoff_date:
                try:
                    candidate.unlink()
                    deleted.append(candidate)
                except OSError as exc:
                    logger.warning("Failed to delete expired output file %s: %s", candidate, exc)

    return deleted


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
