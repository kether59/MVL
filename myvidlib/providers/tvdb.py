"""Connecteur TheTVDB (API v4) — séries TV / animés."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from myvidlib.config import get_settings
from myvidlib.providers.base import MediaDetails, MetadataProvider, SearchResult
from myvidlib.utils.logging import get_logger

logger = get_logger("providers.tvdb")

BASE = "https://api4.thetvdb.com/v4"


class TVDBProvider(MetadataProvider):
    name = "tvdb"

    def __init__(self, api_key: Optional[str] = None) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else getattr(settings, "tvdb_api_key", "")) or ""
        if not self.api_key:
            key_file = settings.app_data_dir / ".tvdb_key"
            if key_file.is_file():
                try:
                    self.api_key = key_file.read_text(encoding="utf-8").strip()
                except Exception:
                    pass
        self.enabled = bool(self.api_key)
        self._token: Optional[str] = None
        self._token_at = 0.0
        self._client = httpx.Client(timeout=25.0, headers={"User-Agent": "MyVidLib/0.7"})
        if self.api_key:
            logger.info("TVDB provider prêt (clé %d chars)", len(self.api_key))
        else:
            logger.warning("TVDB SANS clé API")

    def is_available(self) -> bool:
        return bool(self.enabled and self.api_key)

    def _login(self) -> Optional[str]:
        if self._token and (time.time() - self._token_at) < 3600 * 20:
            return self._token
        try:
            r = self._client.post(f"{BASE}/login", json={"apikey": self.api_key})
            r.raise_for_status()
            data = r.json()
            self._token = data.get("data", {}).get("token")
            self._token_at = time.time()
            return self._token
        except Exception as exc:
            logger.warning("TVDB login failed: %s", exc)
            return None

    def _get(self, path: str, params: Optional[dict] = None) -> Optional[dict]:
        token = self._login()
        if not token:
            return None
        try:
            logger.info("TVDB GET %s params=%s", path, params)
            r = self._client.get(
                f"{BASE}{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            logger.warning("TVDB error %s: %s", path, exc)
            return None

    def search_media(self, query: str, media_type: Optional[str] = None) -> list[SearchResult]:
        if not self.is_available() or not query.strip():
            return []
        # search/series
        data = self._get("/search", {"query": query.strip(), "type": "series"})
        results: list[SearchResult] = []
        if not data:
            return results
        for item in data.get("data") or []:
            year = None
            y = (item.get("year") or "")[:4]
            if str(y).isdigit():
                year = int(y)
            tvdb_id = str(item.get("tvdb_id") or item.get("id") or "")
            if not tvdb_id:
                continue
            poster = None
            if item.get("image_url"):
                poster = item["image_url"]
            elif item.get("thumbnail"):
                poster = item["thumbnail"]
            results.append(
                SearchResult(
                    provider=self.name,
                    external_id=tvdb_id,
                    title=item.get("name") or item.get("translations", {}).get("fra") or "",
                    year=year,
                    media_type="series",
                    poster_url=poster,
                    overview=item.get("overview"),
                    extra={"slug": item.get("slug")},
                )
            )
        logger.info("TVDB search %r → %d", query, len(results))
        return results[:15]

    def get_media_details(self, external_id: str, media_type: str = "series") -> Optional[MediaDetails]:
        if not self.is_available():
            return None
        data = self._get(f"/series/{external_id}/extended")
        if not data or not data.get("data"):
            data = self._get(f"/series/{external_id}")
        if not data or not data.get("data"):
            return None
        d = data["data"]
        year = None
        if d.get("year"):
            try:
                year = int(str(d["year"])[:4])
            except ValueError:
                pass
        poster = None
        if d.get("image"):
            poster = d["image"] if str(d["image"]).startswith("http") else f"https://artworks.thetvdb.com{d['image']}"
        genres = []
        for g in d.get("genres") or []:
            if isinstance(g, dict):
                genres.append(g.get("name") or "")
            else:
                genres.append(str(g))
        return MediaDetails(
            provider=self.name,
            external_id=str(external_id),
            title=d.get("name") or "",
            original_title=d.get("originalName") or d.get("name"),
            year=year,
            synopsis=d.get("overview"),
            genres=[g for g in genres if g],
            poster_url=poster,
            rating=None,
            status=d.get("status", {}).get("name") if isinstance(d.get("status"), dict) else d.get("status"),
            extra={
                "source_url": f"https://www.thetvdb.com/series/{d.get('slug') or external_id}",
                "tvdb_id": external_id,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def get_seasons(self, external_id: str) -> list[dict[str, Any]]:
        data = self._get(f"/series/{external_id}/extended")
        if not data or not data.get("data"):
            return []
        seasons = []
        for s in data["data"].get("seasons") or []:
            num = s.get("number")
            if num is None:
                continue
            seasons.append(
                {
                    "number": int(num),
                    "name": s.get("name") or f"Saison {num}",
                    "episode_count": None,
                }
            )
        return seasons

    def get_episodes(self, external_id: str, season_number: int = 1) -> list[dict[str, Any]]:
        data = self._get(f"/series/{external_id}/episodes/default", {"page": 1})
        episodes = []
        if not data:
            return episodes
        for ep in data.get("data", {}).get("episodes") or data.get("data") or []:
            if not isinstance(ep, dict):
                continue
            if ep.get("seasonNumber") is not None and int(ep["seasonNumber"]) != int(season_number):
                continue
            episodes.append(
                {
                    "number": ep.get("number"),
                    "title": ep.get("name"),
                    "season": ep.get("seasonNumber"),
                    "synopsis": ep.get("overview"),
                }
            )
        return episodes

    def get_source_url(self, external_id: str, media_type: str = "series") -> Optional[str]:
        return f"https://www.thetvdb.com/?search={external_id}"

    def close(self) -> None:
        self._client.close()
