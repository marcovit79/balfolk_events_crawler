"""Abstract base class and shared CLI runner for Balfolk event scrapers."""

from __future__ import annotations

import argparse
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Optional

import requests

from models.event import EventPopup
from utils.http_client import create_session
from utils.io_utils import save_events_json

DEFAULT_JSON_DIR = Path(__file__).resolve().parent.parent.parent / "output" / "json"


class BaseScraper(ABC):
    """Base interface implemented by every Balfolk event source scraper."""

    source_id: str = ""
    source_name: str = ""

    def __init__(self, session: Optional[requests.Session] = None) -> None:
        self.session = session or create_session()
        self.logger = logging.getLogger(f"scraper.{self.source_id}")

    @abstractmethod
    def fetch(self) -> List[EventPopup]:
        """Download and normalize Balfolk events from the upstream source."""

    def fetch_and_save(self, output_path: Path) -> List[EventPopup]:
        """Fetch events and persist them as JSON to output_path."""
        events = self.fetch()
        save_events_json(events, output_path)
        self.logger.info(
            "Saved %d %s events to %s",
            len(events),
            self.source_name,
            output_path,
        )
        return events

    @classmethod
    def run_cli(cls) -> int:
        """Standard CLI entrypoint so every scraper file can be executed directly."""
        default_output = DEFAULT_JSON_DIR / f"{cls.source_id}.json"
        parser = argparse.ArgumentParser(
            description=f"Download Balfolk events from {cls.source_name} and save as JSON."
        )
        output_group = parser.add_mutually_exclusive_group()
        output_group.add_argument(
            "-o",
            "--output",
            type=Path,
            default=None,
            help=f"Destination JSON file path (default: {default_output})",
        )
        output_group.add_argument(
            "--output-folder",
            type=Path,
            default=None,
            help=f"Destination folder where {cls.source_id}.json will be written",
        )
        parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="Enable verbose debug logging",
        )
        args = parser.parse_args()

        logging.basicConfig(
            level=logging.DEBUG if args.verbose else logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )

        if args.output_folder is not None:
            output_path = args.output_folder / f"{cls.source_id}.json"
        elif args.output is not None:
            output_path = args.output
        else:
            output_path = default_output

        scraper = cls()
        try:
            scraper.fetch_and_save(output_path)
            return 0
        except Exception as exc:
            scraper.logger.error("Failed to scrape %s: %s", cls.source_name, exc)
            return 1
