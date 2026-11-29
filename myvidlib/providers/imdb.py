"""Connecteur IMDb via OMDb API (données issues d'IMDb).

Clé gratuite : https://www.omdbapi.com/apikey.aspx
Respect : requêtes on-demand, cache local, rate-limit léger.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from myvidlib.config import get_settings
from myvidlib.providers.base import MediaDetails, MetadataProvider, SearchResult
from myvidlib.utils.logging import get_logger

logger = get_logger("providers.imdb")

OMDB_URL = "https://www.omdbapi.com/"
MIN_REQUEST_INTERVAL = 0.3


@dataclass
class _CacheEntry:
    data: Any
    fetched_at: datetime
    ttl_seconds: int = 86400

    def is_fresh(self) -> bool:
        age = (datetime.now(timezone.utc) - self.fetched_at).total_seconds()
        return age < self.ttl_seconds


class IMDBProvider(MetadataProvider):
    """Métadonnées IMDb via OMDb."""

    name = "imdb"

    def __init__(self, api_key: Optional[str] = None, enabled: Optional[bool] = None) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else getattr(settings, "omdb_api_key", "") or "") or ""
        if not self.api_key:
            key_file = settings.app_data_dir / ".omdb_key"
            if key_file.is_file():
                try:
                    self.api_key = key_file.read_text(encoding="utf-8").strip()
                except Exception:
                    pass
        self.enabled = enabled if enabled is not None else bool(getattr(settings, "omdb_enabled", False))
        if self.api_key:
            self.enabled = True
        self._last_request = 0.0
        self._cache: dict[str, _CacheEntry] = {}
        self._client = httpx.Client(timeout=20.0, headers={"User-Agent": "MyVidLib/0.1.0"})
        if self.api_key:
            logger.info("IMDb/OMDb provider prêt (clé %d chars)", len(self.api_key))
        else:
            logger.warning("IMDb/OMDb SANS clé API — métadonnées IMDb indisponibles")

    def is_available(self) -> bool:
        return bool(self.enabled and self.api_key)

    def search_media(self, query: str, media_type: Optional[str] = None) -> list[SearchResult]:
        if not self.is_available() or not query.strip():
            return []
        cache_key = f"search:{media_type}:{query.lower().strip()}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        params: dict[str, Any] = {"apikey": self.api_key, "s": query.strip(), "page": 1}
        if media_type == "movie":
            params["type"] = "movie"
        elif media_type in ("series", "tv"):
            params["type"] = "series"

        data = self._get(params)
        results: list[SearchResult] = []
        if not data or data.get("Response") == "False":
            logger.info("OMDb search %r → 0 (%s)", query, (data or {}).get("Error"))
            self._set_cache(cache_key, results, ttl=1800)
            return results

        for item in data.get("Search") or []:
            year = None
            y = (item.get("Year") or "")[:4]
            if y.isdigit():
                year = int(y)
            imdb_id = item.get("imdbID") or ""
            omdb_type = (item.get("Type") or "movie").lower()
            mt = "series" if omdb_type == "series" else "movie"
            poster = item.get("Poster")
            if poster == "N/A":
                poster = None
            results.append(
                SearchResult(
                    provider=self.name,
                    external_id=imdb_id,
                    title=item.get("Title") or "",
                    year=year,
                    media_type=mt,
                    poster_url=poster,
                    extra={"omdb_type": omdb_type},
                )
            )
        logger.info("OMDb search %r → %d résultat(s)", query, len(results))
        self._set_cache(cache_key, results, ttl=3600)
        return results

    def get_media_details(self, external_id: str, media_type: str = "movie") -> Optional[MediaDetails]:
        if not self.is_available() or not external_id:
            return None
        cache_key = f"detail:{external_id}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        data = self._get({"apikey": self.api_key, "i": external_id, "plot": "full"})
        if not data or data.get("Response") == "False":
            return None

        year = None
        y = (data.get("Year") or "")[:4]
        if y.isdigit():
            year = int(y)

        runtime = None
        rt = (data.get("Runtime") or "").replace(" min", "").strip()
        if rt.isdigit():
            runtime = int(rt)

        rating = None
        try:
            if data.get("imdbRating") and data["imdbRating"] != "N/A":
                rating = float(data["imdbRating"])
        except ValueError:
            pass

        genres = []
        if data.get("Genre") and data["Genre"] != "N/A":
            genres = [g.strip() for g in data["Genre"].split(",") if g.strip()]

        poster = data.get("Poster")
        if poster == "N/A":
            poster = None

        omdb_type = (data.get("Type") or "movie").lower()
        mt = "series" if omdb_type == "series" else "movie"

        details = MediaDetails(
            provider=self.name,
            external_id=external_id,
            title=data.get("Title") or "",
            original_title=None,
            year=year,
            synopsis=data.get("Plot") if data.get("Plot") != "N/A" else None,
            genres=genres,
            poster_url=poster,
            rating=rating,
            runtime=runtime,
            status=None,
            extra={
                "imdb_id": external_id,
                "imdb_votes": data.get("imdbVotes"),
                "rated": data.get("Rated"),
                "director": data.get("Director") if data.get("Director") != "N/A" else None,
                "actors": data.get("Actors") if data.get("Actors") != "N/A" else None,
                "country": data.get("Country"),
                "language": data.get("Language"),
                "awards": data.get("Awards") if data.get("Awards") != "N/A" else None,
                "metascore": data.get("Metascore") if data.get("Metascore") != "N/A" else None,
                "total_seasons": data.get("totalSeasons"),
                "media_type": mt,
                "source_url": f"https://www.imdb.com/title/{external_id}/",
                "attribution": "Données via OMDb / IMDb",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self._set_cache(cache_key, details, ttl=86400 * 7)
        return details

    def get_seasons(self, external_id: str) -> list[dict[str, Any]]:
        details = self.get_media_details(external_id, media_type="series")
        if not details:
            return []
        total = details.extra.get("total_seasons")
        if not total or not str(total).isdigit():
            return []
        n = int(total)
        return [{"number": i, "name": f"Saison {i}", "episode_count": None} for i in range(1, n + 1)]

    def get_episodes(self, external_id: str, season_number: int = 1) -> list[dict[str, Any]]:
        if not self.is_available():
            return []
        data = self._get({"apikey": self.api_key, "i": external_id, "Season": season_number})
        if not data or data.get("Response") == "False":
            return []
        episodes = []
        for ep in data.get("Episodes") or []:
            num = ep.get("Episode")
            try:
                num_i = int(num)
            except (TypeError, ValueError):
                continue
            rating = None
            try:
                if ep.get("imdbRating") and ep["imdbRating"] != "N/A":
                    rating = float(ep["imdbRating"])
            except ValueError:
                pass
            episodes.append(
                {
                    "number": num_i,
                    "title": ep.get("Title"),
                    "air_date": ep.get("Released"),
                    "season": season_number,
                    "imdb_id": ep.get("imdbID"),
                    "rating": rating,
                }
            )
        return episodes

    def get_source_url(self, external_id: str, media_type: str = "movie") -> Optional[str]:
        if external_id:
            return f"https://www.imdb.com/title/{external_id}/"
        return None

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
        self._last_request = time.monotonic()

    def _get(self, params: dict) -> Optional[dict]:
        self._throttle()
        safe = {k: v for k, v in params.items() if k != "apikey"}
        logger.info("OMDb GET %s", safe)
        try:
            resp = self._client.get(OMDB_URL, params=params)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            logger.warning("OMDb HTTP error: %s", exc)
            return None

    def _get_cache(self, key: str) -> Any:
        entry = self._cache.get(key)
        if entry and entry.is_fresh():
            return entry.data
        return None

    def _set_cache(self, key: str, data: Any, ttl: int = 86400) -> None:
        self._cache[key] = _CacheEntry(data=data, fetched_at=datetime.now(timezone.utc), ttl_seconds=ttl)

    def close(self) -> None:
        self._client.close()
