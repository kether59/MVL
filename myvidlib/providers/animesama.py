"""Connecteur Anime-Sama (https://anime-sama.to) — catalogue animés FR."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import quote_plus, urljoin

import httpx
from bs4 import BeautifulSoup

from myvidlib.config import get_settings
from myvidlib.providers.base import MediaDetails, MetadataProvider, SearchResult
from myvidlib.utils.logging import get_logger

logger = get_logger("providers.animesama")

BASE = "https://anime-sama.to"


class AnimeSamaProvider(MetadataProvider):
    name = "animesama"

    def __init__(self, enabled: Optional[bool] = None) -> None:
        settings = get_settings()
        self.enabled = enabled if enabled is not None else bool(getattr(settings, "animesama_enabled", True))
        self._client = httpx.Client(
            timeout=25.0,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MyVidLib/0.7",
                "Accept-Language": "fr-FR,fr;q=0.9",
            },
            follow_redirects=True,
        )
        logger.info("Anime-Sama provider %s", "actif" if self.enabled else "désactivé")

    def is_available(self) -> bool:
        return self.enabled

    def search_media(self, query: str, media_type: Optional[str] = None) -> list[SearchResult]:
        if not self.is_available() or not query.strip():
            return []
        results: list[SearchResult] = []
        try:
            # catalogue / search endpoints varient ; tentative page recherche
            url = f"{BASE}/catalogue/?search={quote_plus(query.strip())}"
            logger.info("Anime-Sama SEARCH %r", query)
            r = self._client.get(url)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "lxml")
            # cartes anime
            for a in soup.select("a[href*='/catalogue/']"):
                href = a.get("href") or ""
                if href.count("/") < 3:
                    continue
                title = a.get_text(" ", strip=True)
                if not title or len(title) < 2:
                    continue
                # slug
                m = re.search(r"/catalogue/([^/]+)/?", href)
                if not m:
                    continue
                slug = m.group(1)
                if slug in ("", "page") or slug.startswith("?"):
                    continue
                img = None
                imgtag = a.find("img")
                if imgtag and imgtag.get("src"):
                    img = urljoin(BASE, imgtag["src"])
                results.append(
                    SearchResult(
                        provider=self.name,
                        external_id=slug,
                        title=title[:200],
                        year=None,
                        media_type="series",
                        poster_url=img,
                        extra={"url": urljoin(BASE, href)},
                    )
                )
            # dédoublonnage
            seen = set()
            uniq = []
            for r0 in results:
                if r0.external_id in seen:
                    continue
                seen.add(r0.external_id)
                uniq.append(r0)
            results = uniq[:20]
            logger.info("Anime-Sama SEARCH %r → %d", query, len(results))
        except Exception as exc:
            logger.warning("Anime-Sama search error: %s", exc)
        return results

    def get_media_details(self, external_id: str, media_type: str = "series") -> Optional[MediaDetails]:
        if not self.is_available():
            return None
        url = f"{BASE}/catalogue/{external_id}/"
        try:
            r = self._client.get(url)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "lxml")
            title = soup.find("h1")
            title_txt = title.get_text(strip=True) if title else external_id.replace("-", " ").title()
            synopsis = None
            for sel in (".synopsis", "#synopsis", "p"):
                node = soup.select_one(sel)
                if node and len(node.get_text(strip=True)) > 40:
                    synopsis = node.get_text(" ", strip=True)[:2000]
                    break
            poster = None
            img = soup.select_one("img[src*='affiche'], .affiche img, img.poster")
            if img and img.get("src"):
                poster = urljoin(BASE, img["src"])
            return MediaDetails(
                provider=self.name,
                external_id=external_id,
                title=title_txt,
                synopsis=synopsis,
                poster_url=poster,
                extra={
                    "source_url": url,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        except Exception as exc:
            logger.warning("Anime-Sama details error: %s", exc)
            return None

    def get_seasons(self, external_id: str) -> list[dict[str, Any]]:
        return [{"number": 1, "name": "Saison 1"}]

    def get_episodes(self, external_id: str, season_number: int = 1) -> list[dict[str, Any]]:
        return []

    def get_source_url(self, external_id: str, media_type: str = "series") -> Optional[str]:
        return f"{BASE}/catalogue/{external_id}/"

    def close(self) -> None:
        self._client.close()
