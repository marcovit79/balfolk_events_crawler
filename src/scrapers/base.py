"""Abstract base class for Balfolk event scrapers."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import List, Optional

import requests

from models.event import EventPopup
from utils.http_client import create_session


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
