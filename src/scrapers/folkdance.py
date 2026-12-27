#!/usr/bin/env python3
"""Folkdance.page (folkdance.page) Balfolk event scraper.

Can be executed standalone:
    python3 src/scrapers/folkdance.py -o output/json/folkdance.json
"""

from __future__ import annotations

import html
import sys
from datetime import date
from pathlib import Path
from typing import List, Optional

import requests

# Allow direct script execution (`python3 src/scrapers/folkdance.py`)
_SRC_DIR = str(Path(__file__).resolve().parent.parent)
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from models.event import EventPopup
from scrapers.base import BaseScraper
from utils.date_utils import parse_date_to_iso
from utils.geocoder import CityGeocoder

FOLKDANCE_URL = "https://folkdance.page/index.json?styles=balfolk"


class FolkdanceScraper(BaseScraper):
    """Scrapes international Balfolk events from folkdance.page with city geocoding."""

    source_id = "folkdance"
    source_name = "Folkdance.page"

    def __init__(
        self,
        session: Optional[requests.Session] = None,
        geocoder: Optional[CityGeocoder] = None,
    ) -> None:
        super().__init__(session=session)
        self.geocoder = geocoder or CityGeocoder(session=self.session)

    def fetch(self) -> List[EventPopup]:
        response = self.session.get(
            FOLKDANCE_URL,
            headers={"Accept": "application/json"},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()

        events = data.get("events") if isinstance(data, dict) else None
        if not isinstance(events, list):
            return []

        today_iso = date.today().isoformat()
        results: List[EventPopup] = []
        for ev in events:
            if not isinstance(ev, dict):
                continue

            city = str(ev.get("city") or "").strip()
            country = str(ev.get("country") or "").strip()
            if not city or not country:
                continue

            start_str = str(ev.get("start") or ev.get("start_date") or "")
            end_str = str(ev.get("end") or ev.get("end_date") or "")

            iso_start = parse_date_to_iso(start_str[:10]) if len(start_str) >= 10 else None
            iso_end = parse_date_to_iso(end_str[:10]) if len(end_str) >= 10 else None
            if not iso_end and iso_start:
                iso_end = iso_start

            effective_end = iso_end or iso_start
            if effective_end and effective_end < today_iso:
                continue

            coords = self.geocoder.get_coordinates(city, country)
            if not coords:
                continue
            lat, lng = coords

            date_display = ""
            if iso_start and iso_end:
                date_display = iso_start if iso_start == iso_end else f"{iso_start} – {iso_end}"
            elif iso_start:
                date_display = iso_start

            links = ev.get("links")
            raw_link = str(links[0]).strip() if isinstance(links, list) and links else ""
            primary_link = (
                raw_link if raw_link.startswith(("http://", "https://")) else None
            )
            title = html.escape(str(ev.get("name") or "Balfolk Event"))
            state = ev.get("state")
            location = html.escape(f"{city}, {country}" + (f" ({state})" if state else ""))
            bands_list = ev.get("bands")
            bands = (
                html.escape(", ".join(str(b) for b in bands_list))
                if isinstance(bands_list, list) and bands_list
                else ""
            )
            organisation = html.escape(str(ev.get("organisation") or ""))
            details = html.escape(str(ev.get("details") or ""))
            price = html.escape(str(ev.get("price") or ""))
            workshop_badge = (
                '<span class="badge badge-event_types" style="background:#fef08a;color:#854d0e;">Workshop</span>'
                if ev.get("workshop")
                else ""
            )

            title_html = (
                f'<a href="{html.escape(primary_link, quote=True)}" target="_blank" rel="noopener noreferrer">{title}</a>'
                if primary_link
                else title
            )
            bands_html = (
                f'<p class="event_orgas_bands"><b class="gris">Artisti:</b> {bands}</p>'
                if bands
                else ""
            )
            org_html = (
                f'<p class="event_orgas_bands"><b class="gris">Organizzazione:</b> {organisation}</p>'
                if organisation
                else ""
            )
            details_html = f'<p style="margin: 4px 0;">{details}</p>' if details else ""
            price_html = (
                f'<p class="event_orgas_bands"><b class="gris">Prezzo:</b> {price}</p>'
                if price
                else ""
            )

            content_html = (
                f'<h4 style="font-size: 16px;">{html.escape(date_display)}</h4>\n'
                f"<h5>{title_html}</h5>\n"
                '<div class="geopopup-item">\n'
                '  <div class="event_content">\n'
                f'    <p class="event_orgas_bands"><b class="gris">Luogo:</b> {location}</p>\n'
                f"    {bands_html}\n"
                f"    {org_html}\n"
                f"    {details_html}\n"
                f"    {price_html}\n"
                '    <p style="margin-top: 8px;">\n'
                '      <span class="badge badge-event_types">Balfolk</span>\n'
                '      <span class="badge badge-event_types" style="background:#e0f2fe;color:#0369a1;">Folkdance.page</span>\n'
                f"      {workshop_badge}\n"
                "    </p>\n"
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
                    end_date=iso_end or iso_start,
                )
            )

        self.logger.info("Fetched %d events from %s.", len(results), self.source_name)
        return results


if __name__ == "__main__":
    raise SystemExit(FolkdanceScraper.run_cli())
