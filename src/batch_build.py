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
from datetime import date
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

# Allow direct script execution (`python3 src/batch_build.py`)
_SRC_DIR = str(Path(__file__).resolve().parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from generator.html_builder import build_static_html
from models.event import EventPopup
from scrapers import SCRAPER_REGISTRY
from utils.TelegramBoot import TelegramBoot
from utils.io_utils import load_events_json, save_events_json

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
_TELEGRAM_ENV_VARS = ("TELEGRAM_BOOT_NAME", "TELEGRAM_BOOT_KEY", "TELEGRAM_DESTINATION_ID")
logger = logging.getLogger("batch_build")


def _run_single_scraper(source_id: str, json_dir: Path) -> Tuple[str, List[EventPopup]]:
    scraper_cls = SCRAPER_REGISTRY[source_id]
    scraper = scraper_cls()
    output_file = json_dir / f"{source_id}.json"
    events = scraper.fetch_and_save(output_file)
    return source_id, events


def scrape_all_sources(
    source_ids: Sequence[str],
    json_dir: Path,
) -> Tuple[List[EventPopup], Dict[str, int], Dict[str, str]]:
    """Run all requested Balfolk scrapers concurrently and collect results/errors."""
    results_by_source: Dict[str, List[EventPopup]] = {}
    errors_by_source: Dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=len(source_ids) or 1) as executor:
        future_map = {
            executor.submit(_run_single_scraper, source_id, json_dir): source_id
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


def load_from_existing_json(source_ids: Sequence[str], json_dir: Path) -> List[EventPopup]:
    """Load previously scraped per-source JSON files (or merged file if present)."""
    merged_events: List[EventPopup] = []
    loaded_any = False

    for source_id in source_ids:
        path = json_dir / f"{source_id}.json"
        if path.exists():
            events = load_events_json(path)
            logger.info("Loaded %d events from %s", len(events), path)
            merged_events.extend(events)
            loaded_any = True
        else:
            logger.warning("Skipping missing JSON file: %s", path)

    if not loaded_any:
        fallback_merged = json_dir / "balfolk_events.json"
        if fallback_merged.exists():
            merged_events = load_events_json(fallback_merged)
            logger.info("Loaded %d events from %s", len(merged_events), fallback_merged)

    return merged_events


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
        help="Root folder for generated JSON files and index.html (default: %(default)s)",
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
        help="Skip web scraping and build index.html from existing JSON files in <output-folder>/json",
    )
    parser.add_argument(
        "--skip-html",
        action="store_true",
        help="Only download and save JSON files without generating index.html",
    )
    parser.add_argument(
        "--skip-telegram",
        action="store_true",
        help="Skip sending the generated index.html via Telegram",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose debug logging",
    )
    return parser.parse_args(argv)


def send_via_telegram(html_output_path: Path, event_count: int) -> bool:
    """Send the generated HTML map via TelegramBoot when Telegram env vars are set.

    Returns True if delivery succeeded or was skipped due to unset credentials,
    and False if credentials are partially configured or delivery failed.
    """
    configured = {var: bool(os.environ.get(var, "").strip()) for var in _TELEGRAM_ENV_VARS}
    if not any(configured.values()):
        logger.info("Telegram environment variables not set; skipping Telegram delivery.")
        return True

    missing = [var for var, is_set in configured.items() if not is_set]
    if missing:
        logger.error(
            "Incomplete Telegram configuration; missing environment variable(s): %s",
            ", ".join(missing),
        )
        return False

    try:
        bot = TelegramBoot(logger=logger)
        caption = f"Balfolk Events Map - {event_count} upcoming events ({date.today().isoformat()})"
        bot.send_file(str(html_output_path), caption=caption)
        logger.info("Sent %s via Telegram successfully.", html_output_path.name)
        return True
    except Exception as exc:
        logger.error("Failed to send %s via Telegram: %s", html_output_path, exc)
        return False


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    json_dir = args.output_folder / "json"
    merged_json_path = json_dir / "balfolk_events.json"
    html_output_path = args.output_folder / "index.html"

    if args.from_json:
        logger.info("Building from existing JSON snapshots in %s", json_dir)
        merged_events = load_from_existing_json(args.sources, json_dir)
        errors: Dict[str, str] = {}
    else:
        logger.info("Starting batch scrape for Balfolk sources: %s", ", ".join(args.sources))
        merged_events, counts, errors = scrape_all_sources(args.sources, json_dir)

        summary = ", ".join(f"{src}={cnt}" for src, cnt in counts.items())
        logger.info("Scrape summary: %s (total=%d)", summary, len(merged_events))

        if len(errors) == len(args.sources):
            logger.error("All scrapers failed; aborting.")
            return 1

        save_events_json(merged_events, merged_json_path)
        logger.info("Saved merged Balfolk JSON (%d events) to %s", len(merged_events), merged_json_path)

    if not args.skip_html:
        build_static_html(merged_events, html_output_path)
        logger.info(
            "Generated standalone HTML map (%d events) at %s",
            len(merged_events),
            html_output_path,
        )
        if not args.skip_telegram:
            if not send_via_telegram(html_output_path, len(merged_events)):
                return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
