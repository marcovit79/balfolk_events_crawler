"""Registry of all Balfolk event scrapers."""

from __future__ import annotations

from typing import Dict, Type

from .agendatrad import AgendaTradScraper
from .base import BaseScraper
from .folkdance import FolkdanceScraper
from .portugal_ical import PortugalIcalScraper
from .umap import UmapScraper

SCRAPER_REGISTRY: Dict[str, Type[BaseScraper]] = {
    AgendaTradScraper.source_id: AgendaTradScraper,
    UmapScraper.source_id: UmapScraper,
    FolkdanceScraper.source_id: FolkdanceScraper,
    PortugalIcalScraper.source_id: PortugalIcalScraper,
}

__all__ = [
    "BaseScraper",
    "AgendaTradScraper",
    "UmapScraper",
    "FolkdanceScraper",
    "PortugalIcalScraper",
    "SCRAPER_REGISTRY",
]
