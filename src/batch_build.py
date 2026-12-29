#!/usr/bin/env python3
"""Batch orchestrator: downloads Balfolk events from all sources, saves JSON, and builds static HTML.

Usage examples:
    python3 src/batch_build.py
    python3 src/batch_build.py --output-folder output
    python3 src/batch_build.py --sources agendatrad umap
    python3 src/batch_build.py --from-json
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# Allow direct script execution (`python3 src/batch_build.py`)
_SRC_DIR = str(Path(__file__).resolve().parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from generator.html_builder import build_static_html
from models.event import EventPopup
from scrapers import SCRAPER_REGISTRY
from utils.TelegramBoot import TelegramBoot
from utils.event_diff import (
    enrich_missing_locations,
    find_new_events,
    format_new_events_html_messages,
    format_new_events_messages,
    format_no_new_events_html_message,
)
from utils.io_utils import (
    DEFAULT_RETENTION_DAYS,
    append_timestamp_suffix,
    find_latest_json,
    format_snapshot_timestamp,
    load_events_json,
    prune_old_dated_files,
    save_events_json,
)

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
_TELEGRAM_ENV_VARS = ("TELEGRAM_BOOT_NAME", "TELEGRAM_BOOT_KEY", "TELEGRAM_DESTINATION_ID")
logger = logging.getLogger("batch_build")


def _non_negative_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected a non-negative integer, got {raw!r}") from exc
    if value < 0:
        raise argparse.ArgumentTypeError(f"Expected a non-negative integer, got {value}")
    return value


def _default_retention_days() -> int:
    raw = os.environ.get("RETENTION_DAYS", "").strip()
    if not raw:
        return DEFAULT_RETENTION_DAYS
    try:
        value = int(raw)
        if value >= 0:
            return value
    except ValueError:
        pass
    logger.warning(
        "Invalid RETENTION_DAYS=%r; falling back to default %d.",
        raw,
        DEFAULT_RETENTION_DAYS,
    )
    return DEFAULT_RETENTION_DAYS


def _run_single_scraper(source_id: str) -> Tuple[str, List[EventPopup]]:
    scraper_cls = SCRAPER_REGISTRY[source_id]
    scraper = scraper_cls()
    events = scraper.fetch()
    return source_id, events


def scrape_all_sources(
    source_ids: Sequence[str],
) -> Tuple[List[EventPopup], Dict[str, int], Dict[str, str]]:
    """Run all requested Balfolk scrapers concurrently and collect results/errors."""
    results_by_source: Dict[str, List[EventPopup]] = {}
    errors_by_source: Dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=len(source_ids) or 1) as executor:
        future_map = {
            executor.submit(_run_single_scraper, source_id): source_id
            for source_id in source_ids
        }
        for future in as_completed(future_map):
            source_id = future_map[future]
            try:
                _, events = future.result()
                results_by_source[source_id] = events
            except Exception as exc:
                logger.error("Scraper '%s' failed: %s", source_id, exc)
                errors_by_source[source_id] = str(exc)

    # Preserve deterministic source ordering in the merged list
    merged_events: List[EventPopup] = []
    counts_by_source: Dict[str, int] = {}
    for source_id in source_ids:
        source_events = results_by_source.get(source_id, [])
        counts_by_source[source_id] = len(source_events)
        merged_events.extend(source_events)

    return merged_events, counts_by_source, errors_by_source


def load_events_from_snapshot(
    snapshot_path: Path,
    source_ids: Sequence[str],
) -> List[EventPopup]:
    """Load events from a merged JSON snapshot and filter to requested sources."""
    events = load_events_json(snapshot_path)
    allowed_sources = set(source_ids)
    filtered = [event for event in events if event.source in allowed_sources]
    logger.info(
        "Loaded %d event(s) from %s (%d matching requested sources)",
        len(events),
        snapshot_path,
        len(filtered),
    )
    return filtered


def load_from_existing_json(
    source_ids: Sequence[str],
    json_dir: Path,
    run_dt: Optional[datetime] = None,
) -> List[EventPopup]:
    """Load events from the latest merged balfolk_events JSON snapshot."""
    merged_path = find_latest_json(json_dir, "balfolk_events", run_dt=run_dt)
    if merged_path is None:
        logger.warning("No merged balfolk_events JSON snapshot found in %s", json_dir)
        return []
    return load_events_from_snapshot(merged_path, source_ids)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Batch-download Balfolk events to JSON and generate a standalone map HTML page."
    )
    parser.add_argument(
        "--output-folder",
        "--output-dir",
        dest="output_folder",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=(
            "Root folder for balfolk_events_YYYYMMDD_HHMMSS.json and "
            "index_YYYYMMDD_HHMMSS.html (default: %(default)s)"
        ),
    )
    parser.add_argument(
        "--sources",
        nargs="+",
        choices=list(SCRAPER_REGISTRY.keys()),
        default=list(SCRAPER_REGISTRY.keys()),
        help="Subset of Balfolk sources to process (default: all)",
    )
    parser.add_argument(
        "--from-json",
        action="store_true",
        help=(
            "Skip web scraping and build index_YYYYMMDD_HHMMSS.html from an existing merged "
            "balfolk_events JSON snapshot in <output-folder>/json"
        ),
    )
    parser.add_argument(
        "--skip-html",
        action="store_true",
        help=(
            "Only download and save balfolk_events_YYYYMMDD_HHMMSS.json without generating "
            "index_YYYYMMDD_HHMMSS.html"
        ),
    )
    parser.add_argument(
        "--skip-telegram",
        action="store_true",
        help="Skip sending Telegram notifications / index_YYYYMMDD_HHMMSS.html",
    )
    parser.add_argument(
        "--retention-days",
        type=_non_negative_int,
        default=_default_retention_days(),
        help=(
            "Number of days of dated output files to retain; older dated files are deleted "
            "(0 disables cleanup, default: %(default)s)"
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging",
    )
    return parser.parse_args(argv)


def _create_telegram_bot() -> Tuple[Optional[TelegramBoot], bool]:
    """Instantiate TelegramBoot when Telegram env vars are configured.

    Returns (bot, ok):
    - (None, True) if no Telegram env vars are set (delivery skipped).
    - (None, False) if credentials are partially configured or init fails.
    - (bot, True) if ready to send.
    """
    configured = {var: bool(os.environ.get(var, "").strip()) for var in _TELEGRAM_ENV_VARS}
    if not any(configured.values()):
        logger.info("Telegram environment variables not set; skipping Telegram delivery.")
        return None, True

    missing = [var for var, is_set in configured.items() if not is_set]
    if missing:
        logger.error(
            "Incomplete Telegram configuration; missing environment variable(s): %s",
            ", ".join(missing),
        )
        return None, False

    try:
        return TelegramBoot(logger=logger), True
    except Exception as exc:
        logger.error("Failed to initialize TelegramBoot: %s", exc)
        return None, False


def notify_via_telegram(
    messages: Sequence[str] = (),
    html_output_path: Optional[Path] = None,
    event_count: int = 0,
    run_dt: Optional[datetime] = None,
    parse_mode: Optional[str] = "HTML",
    disable_web_page_preview: bool = True,
) -> bool:
    """Send text message(s) and/or the generated HTML map via TelegramBoot.

    Returns True if delivery succeeded or was skipped due to unset credentials,
    and False if credentials are partially configured or delivery failed.
    """
    bot, ok = _create_telegram_bot()
    if not ok:
        return False
    if bot is None:
        return True

    try:
        for message in messages:
            bot.send_message(
                message,
                parse_mode=parse_mode,
                disable_web_page_preview=disable_web_page_preview,
            )

        if html_output_path is not None:
            effective_dt = run_dt or datetime.now()
            timestamp_str = effective_dt.strftime("%Y-%m-%d %H:%M:%S")
            if parse_mode == "HTML":
                caption = (
                    f"🗺️ <b>Balfolk Events Map</b> — {event_count} events "
                    f"<i>({timestamp_str})</i>"
                )
            else:
                caption = f"Balfolk Events Map - {event_count} events ({timestamp_str})"
            bot.send_file(str(html_output_path), caption=caption, parse_mode=parse_mode)
            logger.info("Sent %s via Telegram successfully.", html_output_path.name)

        return True
    except Exception as exc:
        logger.error("Telegram delivery failed: %s", exc)
        return False


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    run_dt = datetime.now()
    json_dir = args.output_folder / "json"
    merged_json_path = append_timestamp_suffix(json_dir / "balfolk_events.json", run_dt=run_dt)
    html_output_path = append_timestamp_suffix(args.output_folder / "index.html", run_dt=run_dt)

    previous_json_path: Optional[Path] = None
    previous_events: Optional[List[EventPopup]] = None

    if args.from_json:
        logger.info("Building from existing JSON snapshots in %s", json_dir)
        current_json_path = find_latest_json(json_dir, "balfolk_events")
        if current_json_path is None:
            logger.warning("No merged balfolk_events JSON snapshot found in %s", json_dir)
            merged_events: List[EventPopup] = []
        else:
            merged_events = load_events_from_snapshot(current_json_path, args.sources)
            previous_json_path = find_latest_json(
                json_dir,
                "balfolk_events",
                exclude=current_json_path,
            )
            if previous_json_path is not None:
                try:
                    previous_events = load_events_from_snapshot(previous_json_path, args.sources)
                except Exception as exc:
                    logger.warning(
                        "Failed to load previous snapshot %s for comparison: %s",
                        previous_json_path,
                        exc,
                    )
                    previous_json_path = None
        errors: Dict[str, str] = {}
    else:
        previous_json_path = find_latest_json(
            json_dir,
            "balfolk_events",
            exclude=merged_json_path,
        )

        logger.info("Starting batch scrape for Balfolk sources: %s", ", ".join(args.sources))
        merged_events, counts, errors = scrape_all_sources(args.sources)

        summary = ", ".join(f"{src}={cnt}" for src, cnt in counts.items())
        logger.info("Scrape summary: %s (total=%d)", summary, len(merged_events))

        if len(errors) == len(args.sources):
            logger.error("All scrapers failed; aborting.")
            return 1

        if previous_json_path is not None:
            try:
                previous_events = load_events_from_snapshot(previous_json_path, args.sources)
            except Exception as exc:
                logger.warning(
                    "Failed to load previous snapshot %s for comparison: %s",
                    previous_json_path,
                    exc,
                )
                previous_json_path = None

        save_events_json(merged_events, merged_json_path)
        logger.info("Saved merged Balfolk JSON (%d events) to %s", len(merged_events), merged_json_path)

        deleted_json = prune_old_dated_files(
            json_dir,
            stems=["balfolk_events"],
            ext=".json",
            retention_days=args.retention_days,
            reference_date=run_dt.date(),
        )
        if deleted_json:
            logger.info(
                "Pruned %d expired JSON file(s) older than %d day(s): %s",
                len(deleted_json),
                args.retention_days,
                ", ".join(path.name for path in deleted_json),
            )

    if not args.skip_html:
        build_static_html(merged_events, html_output_path)
        logger.info(
            "Generated standalone HTML map (%d events) at %s",
            len(merged_events),
            html_output_path,
        )
        deleted_html = prune_old_dated_files(
            args.output_folder,
            stems=["index"],
            ext=".html",
            retention_days=args.retention_days,
            reference_date=run_dt.date(),
        )
        if deleted_html:
            logger.info(
                "Pruned %d expired HTML file(s) older than %d day(s): %s",
                len(deleted_html),
                args.retention_days,
                ", ".join(path.name for path in deleted_html),
            )

        # Compare new extraction against previous extraction after building the new index
        if previous_json_path is not None and previous_events is not None:
            prev_timestamp = format_snapshot_timestamp(
                previous_json_path,
                "balfolk_events",
                ".json",
            )
            new_events = find_new_events(merged_events, previous_events)
            if not new_events:
                logger.info("No new balfolk events respect %s", prev_timestamp)
                if not args.skip_telegram:
                    if not notify_via_telegram(
                        messages=[format_no_new_events_html_message(prev_timestamp)],
                        html_output_path=None,
                        event_count=len(merged_events),
                        run_dt=run_dt,
                    ):
                        return 1
            else:
                new_events = enrich_missing_locations(new_events)
                log_messages = format_new_events_messages(
                    new_events,
                    prev_timestamp=prev_timestamp,
                    max_length=TelegramBoot.MAX_MESSAGE_LENGTH,
                )
                for msg in log_messages:
                    logger.info("\n%s", msg)
                if not args.skip_telegram:
                    telegram_messages = format_new_events_html_messages(
                        new_events,
                        prev_timestamp=prev_timestamp,
                        max_length=TelegramBoot.MAX_MESSAGE_LENGTH,
                    )
                    if not notify_via_telegram(
                        messages=telegram_messages,
                        html_output_path=html_output_path,
                        event_count=len(merged_events),
                        run_dt=run_dt,
                    ):
                        return 1
        else:
            logger.info("No previous JSON snapshot found for diff comparison.")
            if not args.skip_telegram:
                if not notify_via_telegram(
                    messages=(),
                    html_output_path=html_output_path,
                    event_count=len(merged_events),
                    run_dt=run_dt,
                ):
                    return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
