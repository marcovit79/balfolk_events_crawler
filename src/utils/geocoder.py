"""City geocoding cache backed by bundled city_coords.json + Open-Meteo fallback."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, Optional, Tuple
from urllib.parse import quote

import requests

logger = logging.getLogger(__name__)

DEFAULT_COORDS_FILE = Path(__file__).resolve().parent.parent / "data" / "city_coords.json"
OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"

# Common country names & aliases -> ISO-3166-1 alpha-2 codes accepted by Open-Meteo
_COUNTRY_NAME_TO_CODE: Dict[str, str] = {
    "uk": "GB",
    "u.k.": "GB",
    "united kingdom": "GB",
    "great britain": "GB",
    "england": "GB",
    "scotland": "GB",
    "wales": "GB",
    "northern ireland": "GB",
    "usa": "US",
    "u.s.a.": "US",
    "us": "US",
    "u.s.": "US",
    "united states": "US",
    "united states of america": "US",
    "czechia": "CZ",
    "czech republic": "CZ",
    "netherlands": "NL",
    "the netherlands": "NL",
    "holland": "NL",
    "switzerland": "CH",
    "suisse": "CH",
    "schweiz": "CH",
    "svizzera": "CH",
    "germany": "DE",
    "deutschland": "DE",
    "france": "FR",
    "belgium": "BE",
    "belgique": "BE",
    "belgie": "BE",
    "belgië": "BE",
    "italy": "IT",
    "italia": "IT",
    "spain": "ES",
    "espana": "ES",
    "españa": "ES",
    "portugal": "PT",
    "austria": "AT",
    "osterreich": "AT",
    "österreich": "AT",
    "poland": "PL",
    "polska": "PL",
    "canada": "CA",
    "australia": "AU",
    "new zealand": "NZ",
    "ireland": "IE",
    "sweden": "SE",
    "sverige": "SE",
    "norway": "NO",
    "norge": "NO",
    "denmark": "DK",
    "danmark": "DK",
    "finland": "FI",
    "suomi": "FI",
    "lithuania": "LT",
    "lietuva": "LT",
    "luxembourg": "LU",
    "hungary": "HU",
    "slovakia": "SK",
    "slovenia": "SI",
    "croatia": "HR",
    "romania": "RO",
    "greece": "GR",
}


def _resolve_country_code(country: str, country_code: Optional[str] = None) -> Optional[str]:
    """Return an ISO-3166-1 alpha-2 code from an explicit code or country name/alias."""
    if country_code:
        cleaned = country_code.strip().upper()
        if cleaned:
            return cleaned
    normalized = country.strip().lower()
    if normalized in _COUNTRY_NAME_TO_CODE:
        return _COUNTRY_NAME_TO_CODE[normalized]
    if len(normalized) == 2 and normalized.isalpha():
        return normalized.upper()
    return None


class CityGeocoder:
    """Resolves (city, country) pairs to (lat, lng) using a static cache + Open-Meteo API."""

    def __init__(
        self,
        coords_file: Path = DEFAULT_COORDS_FILE,
        session: Optional[requests.Session] = None,
        timeout: float = 5.0,
    ) -> None:
        self._coords_file = coords_file
        self._session = session or requests.Session()
        self._timeout = timeout
        self._cache: Dict[str, Dict[str, float]] = self._load_cache()
        self._failed_keys: set[str] = set()

    def _load_cache(self) -> Dict[str, Dict[str, float]]:
        if not self._coords_file.exists():
            logger.warning("City coordinates cache not found at %s", self._coords_file)
            return {}
        try:
            with self._coords_file.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Failed to load city coords cache %s: %s", self._coords_file, exc)
        return {}

    def get_coordinates(
        self,
        city: str,
        country: str,
        country_code: Optional[str] = None,
        strict_country: Optional[bool] = None,
        language: str = "en",
    ) -> Optional[Tuple[float, float]]:
        key = f"{city}, {country}"
        if key in self._cache:
            entry = self._cache[key]
            return float(entry["lat"]), float(entry["lng"])

        if key in self._failed_keys:
            return None

        effective_code = _resolve_country_code(country, country_code)
        enforce_country = (
            strict_country
            if strict_country is not None
            else bool(country.strip() or effective_code)
        )

        try:
            url = (
                f"{OPEN_METEO_GEOCODING_URL}?name={quote(city)}"
                f"&count=5&language={quote(language)}&format=json"
            )
            if effective_code:
                url += f"&countryCode={quote(effective_code)}"

            response = self._session.get(
                url,
                headers={"User-Agent": "FestivalAggregator/1.0"},
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
            results = payload.get("results")

            if isinstance(results, list) and results:
                country_lower = country.strip().lower()
                code_lower = (effective_code or "").lower()

                def _matches_country(result: dict) -> bool:
                    res_code = str(result.get("country_code", "")).strip().lower()
                    res_country = str(result.get("country", "")).strip().lower()
                    if code_lower and res_code == code_lower:
                        return True
                    if country_lower and res_country and (
                        country_lower == res_country
                        or country_lower in res_country
                        or res_country in country_lower
                    ):
                        return True
                    return False

                matched = next(
                    (r for r in results if _matches_country(r)),
                    None if enforce_country else results[0],
                )
                if matched:
                    lat_val = matched.get("latitude")
                    lng_val = matched.get("longitude")
                    if lat_val is not None and lng_val is not None:
                        lat = round(float(lat_val), 4)
                        lng = round(float(lng_val), 4)
                        self._cache[key] = {"lat": lat, "lng": lng}
                        return lat, lng
        except Exception as exc:
            logger.warning("Dynamic geocoding failed for '%s': %s", key, exc)

        self._failed_keys.add(key)
        return None


def reverse_geocode_coordinates(
    lat: float,
    lng: float,
    session: Optional[requests.Session] = None,
    timeout: float = 4.0,
) -> Optional[str]:
    """Resolve (lat, lng) to a short 'City, Country' label via OpenStreetMap Nominatim."""
    client = session or requests.Session()
    try:
        response = client.get(
            NOMINATIM_REVERSE_URL,
            params={
                "format": "jsonv2",
                "lat": f"{lat:.5f}",
                "lon": f"{lng:.5f}",
                "zoom": 10,
            },
            headers={"User-Agent": "BalfolkEventsCrawler/1.0"},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
        address = payload.get("address") if isinstance(payload, dict) else None
        if not isinstance(address, dict):
            return None

        locality = next(
            (
                str(address[field]).strip()
                for field in (
                    "city",
                    "town",
                    "village",
                    "municipality",
                    "hamlet",
                    "suburb",
                    "county",
                    "state",
                )
                if address.get(field) and str(address[field]).strip()
            ),
            "",
        )
        country = str(address.get("country") or "").strip()
        if locality and country and locality.lower() != country.lower():
            return f"{locality}, {country}"
        return locality or country or None
    except Exception as exc:
        logger.debug("Reverse geocoding failed for (%.4f, %.4f): %s", lat, lng, exc)
        return None
