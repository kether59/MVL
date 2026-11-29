"""Connecteur TMDB (The Movie Database) – API officielle v3."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from myvidlib.config import get_settings
from myvidlib.providers.base import MediaDetails, MetadataProvider, SearchResult
from myvidlib.utils.logging import get_logger

logger = get_logger("providers.tmdb")

BASE_URL = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p"
MIN_REQUEST_INTERVAL = 0.25


@dataclass
class _CacheEntry:
    data: Any
    fetched_at: datetime
    ttl_seconds: int = 86400

    def is_fresh(self) -> bool:
        age = (datetime.now(timezone.utc) - self.fetched_at).total_seconds()
        return age < self.ttl_seconds


class TMDBProvider(MetadataProvider):
    """Fournisseur TMDB pour films et séries généralistes."""

    name = "tmdb"

    def __init__(self, api_key: Optional[str] = None, enabled: Optional[bool] = None) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.tmdb_api_key) or ""
        if not self.api_key:
            # Clé persistée localement
            key_file = settings.app_data_dir / ".tmdb_key"
            if key_file.is_file():
                try:
                    self.api_key = key_file.read_text(encoding="utf-8").strip()
                except Exception:
                    pass
        self.enabled = enabled if enabled is not None else settings.tmdb_enabled
        if self.api_key:
            self.enabled = True
        self._last_request = 0.0
        self._cache: dict[str, _CacheEntry] = {}
        self._client = httpx.Client(
            timeout=20.0,
            headers={"Accept": "application/json", "User-Agent": "MyVidLib/0.1.0"},
        )
        self.language = "fr-FR"
        if self.api_key:
            logger.info("TMDB provider prêt (clé présente, %d chars)", len(self.api_key))
        else:
            logger.warning("TMDB provider SANS clé API — films impossibles à identifier automatiquement")

    def is_available(self) -> bool:
        return bool(self.enabled and self.api_key)

    def search_media(self, query: str, media_type: Optional[str] = None) -> list[SearchResult]:
        if not self.is_available() or not query.strip():
            return []

        cache_key = f"search:{media_type or 'multi'}:{query.lower().strip()}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        results: list[SearchResult] = []
        try:
            if media_type == "movie":
                results = self._search_movies(query)
            elif media_type in ("series", "tv"):
                results = self._search_tv(query)
            else:
                # Multi : films + séries
                results = self._search_movies(query) + self._search_tv(query)
        except Exception as exc:
            logger.warning("Recherche TMDB échouée pour %r : %s", query, exc)

        self._set_cache(cache_key, results, ttl=3600)
        return results

    def get_media_details(self, external_id: str, media_type: str = "movie") -> Optional[MediaDetails]:
        if not self.is_available():
            return None

        cache_key = f"detail:{media_type}:{external_id}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        if media_type in ("series", "tv"):
            details = self._tv_details(external_id)
        else:
            details = self._movie_details(external_id)

        if details:
            self._set_cache(cache_key, details, ttl=86400 * 7)
        return details

    def get_seasons(self, external_id: str) -> list[dict[str, Any]]:
        details = self.get_media_details(external_id, media_type="tv")
        if not details:
            return []
        return details.seasons or details.extra.get("seasons", [])

    def get_episodes(self, external_id: str, season_number: int = 1) -> list[dict[str, Any]]:
        if not self.is_available():
            return []
        cache_key = f"episodes:{external_id}:{season_number}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        data = self._get(
            f"/tv/{external_id}/season/{season_number}",
            params={"language": self.language},
        )
        if not data:
            return []

        episodes = []
        for ep in data.get("episodes") or []:
            episodes.append(
                {
                    "number": ep.get("episode_number"),
                    "title": ep.get("name"),
                    "title_original": None,
                    "synopsis": ep.get("overview"),
                    "air_date": ep.get("air_date"),
                    "duration": ep.get("runtime"),
                    "season": season_number,
                    "still_path": self._img(ep.get("still_path"), "w300") if ep.get("still_path") else None,
                }
            )
        self._set_cache(cache_key, episodes, ttl=86400 * 3)
        return episodes

    def get_source_url(self, external_id: str, media_type: str = "movie") -> Optional[str]:
        if media_type in ("series", "tv"):
            return f"https://www.themoviedb.org/tv/{external_id}"
        return f"https://www.themoviedb.org/movie/{external_id}"

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
        self._last_request = time.monotonic()

    def _get(self, path: str, params: Optional[dict] = None) -> Optional[dict]:
        self._throttle()
        p = dict(params or {})
        p["api_key"] = self.api_key
        # Log sans exposer la clé
        safe_params = {k: v for k, v in p.items() if k != "api_key"}
        logger.info("TMDB GET %s params=%s", path, safe_params)
        try:
            resp = self._client.get(f"{BASE_URL}{path}", params=p)
            if resp.status_code == 401:
                logger.error("TMDB : clé API invalide ou manquante (HTTP 401)")
                return None
            if resp.status_code == 404:
                logger.info("TMDB 404 %s", path)
                return None
            if resp.status_code != 200:
                logger.warning("TMDB HTTP %s → %s body=%s", path, resp.status_code, resp.text[:300])
                return None
            data = resp.json()
            if "results" in data:
                logger.info("TMDB %s → %s résultat(s)", path, len(data.get("results") or []))
            elif "id" in data:
                logger.info("TMDB %s → id=%s title=%s", path, data.get("id"), data.get("title") or data.get("name"))
            else:
                logger.info("TMDB %s → OK keys=%s", path, list(data.keys())[:8])
            return data
        except httpx.HTTPError as exc:
            logger.warning("TMDB HTTP error %s : %s", path, exc)
            return None

    def _img(self, path: Optional[str], size: str = "w500") -> Optional[str]:
        if not path:
            return None
        return f"{IMAGE_BASE}/{size}{path}"

    def _get_cache(self, key: str) -> Any:
        entry = self._cache.get(key)
        if entry and entry.is_fresh():
            return entry.data
        return None

    def _set_cache(self, key: str, data: Any, ttl: int = 86400) -> None:
        self._cache[key] = _CacheEntry(data=data, fetched_at=datetime.now(timezone.utc), ttl_seconds=ttl)

    def _search_movies(self, query: str) -> list[SearchResult]:
        data = self._get("/search/movie", params={"query": query, "language": self.language, "include_adult": "false"})
        if not data:
            return []
        results = []
        for item in data.get("results") or []:
            year = None
            rd = item.get("release_date") or ""
            if len(rd) >= 4 and rd[:4].isdigit():
                year = int(rd[:4])
            results.append(
                SearchResult(
                    provider=self.name,
                    external_id=str(item["id"]),
                    title=item.get("title") or "",
                    original_title=item.get("original_title"),
                    year=year,
                    media_type="movie",
                    poster_url=self._img(item.get("poster_path")),
                    overview=item.get("overview"),
                    extra={"vote_average": item.get("vote_average")},
                )
            )
        return results

    def _search_tv(self, query: str) -> list[SearchResult]:
        data = self._get("/search/tv", params={"query": query, "language": self.language, "include_adult": "false"})
        if not data:
            return []
        results = []
        for item in data.get("results") or []:
            year = None
            rd = item.get("first_air_date") or ""
            if len(rd) >= 4 and rd[:4].isdigit():
                year = int(rd[:4])
            results.append(
                SearchResult(
                    provider=self.name,
                    external_id=str(item["id"]),
                    title=item.get("name") or "",
                    original_title=item.get("original_name"),
                    year=year,
                    media_type="series",
                    poster_url=self._img(item.get("poster_path")),
                    overview=item.get("overview"),
                    extra={"vote_average": item.get("vote_average")},
                )
            )
        return results

    def _movie_details(self, movie_id: str) -> Optional[MediaDetails]:
        data = self._get(f"/movie/{movie_id}", params={"language": self.language})
        if not data:
            return None
        year = None
        rd = data.get("release_date") or ""
        if len(rd) >= 4 and rd[:4].isdigit():
            year = int(rd[:4])
        genres = [g["name"] for g in (data.get("genres") or [])]
        return MediaDetails(
            provider=self.name,
            external_id=str(data["id"]),
            title=data.get("title") or "",
            original_title=data.get("original_title"),
            year=year,
            synopsis=data.get("overview"),
            genres=genres,
            poster_url=self._img(data.get("poster_path")),
            backdrop_url=self._img(data.get("backdrop_path"), "w1280"),
            rating=data.get("vote_average"),
            runtime=data.get("runtime"),
            status=data.get("status"),
            extra={
                "imdb_id": data.get("imdb_id"),
                "source_url": self.get_source_url(str(data["id"]), "movie"),
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _tv_details(self, tv_id: str) -> Optional[MediaDetails]:
        data = self._get(f"/tv/{tv_id}", params={"language": self.language})
        if not data:
            return None
        year = None
        rd = data.get("first_air_date") or ""
        if len(rd) >= 4 and rd[:4].isdigit():
            year = int(rd[:4])
        genres = [g["name"] for g in (data.get("genres") or [])]
        seasons = []
        for s in data.get("seasons") or []:
            if s.get("season_number", 0) == 0:
                continue  # specials souvent
            seasons.append(
                {
                    "number": s.get("season_number"),
                    "name": s.get("name"),
                    "episode_count": s.get("episode_count"),
                    "poster_path": self._img(s.get("poster_path")),
                    "overview": s.get("overview"),
                }
            )
        return MediaDetails(
            provider=self.name,
            external_id=str(data["id"]),
            title=data.get("name") or "",
            original_title=data.get("original_name"),
            year=year,
            synopsis=data.get("overview"),
            genres=genres,
            poster_url=self._img(data.get("poster_path")),
            backdrop_url=self._img(data.get("backdrop_path"), "w1280"),
            rating=data.get("vote_average"),
            runtime=None,
            status=data.get("status"),
            seasons=seasons,
            extra={
                "number_of_seasons": data.get("number_of_seasons"),
                "number_of_episodes": data.get("number_of_episodes"),
                "original_language": data.get("original_language"),
                "source_url": self.get_source_url(str(data["id"]), "tv"),
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def close(self) -> None:
        self._client.close()
