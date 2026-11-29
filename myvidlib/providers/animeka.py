"""Connecteur Animeka (https://www.animeka.com/).

Respect de la licence CC BY-SA 2.5 :
- Attribution obligatoire de la source « Animeka »
- Conservation de l'URL d'origine et de la date de récupération
- Pas de scraping massif : requêtes on-demand uniquement
- Rate-limiting et User-Agent identifié
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from myvidlib.providers.base import MediaDetails, MetadataProvider, SearchResult
from myvidlib.utils.logging import get_logger

logger = get_logger("providers.animeka")

BASE_URL = "https://www.animeka.com"
SEARCH_URL = f"{BASE_URL}/search/index.html"
DETAIL_PATH = "/animes/detail/{slug}.html"
EPISODES_PATH = "/animes/epis/id_{anime_id}_{page}.html"

MIN_REQUEST_INTERVAL = 1.2
USER_AGENT = "MyVidLib/0.1.0 (personal media library; +https://github.com/myvidlib)"


@dataclass
class AnimekaCacheEntry:
    data: Any
    fetched_at: datetime
    ttl_seconds: int = 86400

    def is_fresh(self) -> bool:
        age = (datetime.now(timezone.utc) - self.fetched_at).total_seconds()
        return age < self.ttl_seconds


class AnimekaProvider(MetadataProvider):
    """Fournisseur de métadonnées Animeka (prioritaire pour les animés francophones)."""

    name = "animeka"

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._last_request: float = 0.0
        self._cache: dict[str, AnimekaCacheEntry] = {}
        self._client = httpx.Client(
            timeout=25.0,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "fr-FR,fr;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
            follow_redirects=True,
        )

    def is_available(self) -> bool:
        return self.enabled

    def search_media(self, query: str, media_type: Optional[str] = None) -> list[SearchResult]:
        if not self.is_available() or not query.strip():
            return []

        cache_key = f"search:{query.lower().strip()}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        results: list[SearchResult] = []
        try:
            results = self._search_post(query)
        except Exception as exc:
            logger.warning("Recherche Animeka échouée pour %r : %s", query, exc)

        self._set_cache(cache_key, results, ttl=3600)
        return results

    def get_media_details(self, external_id: str, media_type: str = "series") -> Optional[MediaDetails]:
        if not self.is_available() or not external_id:
            return None

        cache_key = f"detail:{external_id}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        url = urljoin(BASE_URL, DETAIL_PATH.format(slug=external_id))
        html = self._get(url)
        if not html:
            return None

        details = self._parse_detail_page(html, external_id, url)
        if details:
            self._set_cache(cache_key, details, ttl=86400 * 7)
        return details

    def get_seasons(self, external_id: str) -> list[dict[str, Any]]:
        details = self.get_media_details(external_id)
        if not details:
            return []
        count = details.extra.get("episode_count")
        return [{"number": 1, "name": "Saison 1", "episode_count": count}]

    def get_episodes(self, external_id: str, season_number: int = 1) -> list[dict[str, Any]]:
        details = self.get_media_details(external_id)
        if not details:
            return []

        anime_id = details.extra.get("animeka_id")
        if not anime_id:
            return []

        cache_key = f"episodes:{anime_id}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        episodes = self._fetch_episodes(str(anime_id))
        self._set_cache(cache_key, episodes, ttl=86400 * 3)
        return episodes

    def get_source_url(self, external_id: str, media_type: str = "series") -> Optional[str]:
        return urljoin(BASE_URL, DETAIL_PATH.format(slug=external_id))

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
        self._last_request = time.monotonic()

    def _decode(self, resp: httpx.Response) -> str:
        try:
            return resp.content.decode("iso-8859-1")
        except Exception:
            return resp.text

    def _get(self, url: str) -> Optional[str]:
        self._throttle()
        try:
            resp = self._client.get(url)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return self._decode(resp)
        except httpx.HTTPError as exc:
            logger.warning("HTTP error Animeka %s : %s", url, exc)
            return None

    def _get_cache(self, key: str) -> Any:
        entry = self._cache.get(key)
        if entry and entry.is_fresh():
            return entry.data
        return None

    def _set_cache(self, key: str, data: Any, ttl: int = 86400) -> None:
        self._cache[key] = AnimekaCacheEntry(
            data=data,
            fetched_at=datetime.now(timezone.utc),
            ttl_seconds=ttl,
        )

    def _search_post(self, query: str) -> list[SearchResult]:
        self._throttle()
        logger.info("Animeka SEARCH query=%r", query)
        try:
            resp = self._client.post(SEARCH_URL, data={"type": "animes", "req": query})
            resp.raise_for_status()
            html = self._decode(resp)
        except httpx.HTTPError as exc:
            logger.warning("Recherche POST Animeka : %s", exc)
            return []
        results = self._parse_search_results(html)
        logger.info("Animeka SEARCH %r → %d résultat(s)", query, len(results))
        for r in results[:5]:
            logger.info("  - %s | %s (%s)", r.external_id, r.title, r.year)
        return results

    def _parse_search_results(self, html: str) -> list[SearchResult]:
        soup = BeautifulSoup(html, "lxml")
        results: list[SearchResult] = []
        seen: set[str] = set()

        for a in soup.select("td.animestitle a[href*='/animes/detail/'], a[href*='/animes/detail/']"):
            href = a.get("href") or ""
            m = re.search(r"/animes/detail/([^/]+)\.html", href)
            if not m:
                continue
            slug = m.group(1)
            if slug in seen:
                continue
            title = a.get_text(strip=True)
            if not title or len(title) < 2:
                continue
            if title.lower() in ("détails", "details"):
                continue

            year = None
            parent_text = a.parent.get_text(" ", strip=True) if a.parent else ""
            ym = re.search(r"\((\d{4})\)", parent_text)
            if ym:
                year = int(ym.group(1))

            seen.add(slug)
            results.append(
                SearchResult(
                    provider=self.name,
                    external_id=slug,
                    title=title,
                    year=year,
                    media_type="series",
                    extra={"source_url": urljoin(BASE_URL, href)},
                )
            )
            if len(results) >= 20:
                break
        return results

    def _parse_detail_page(self, html: str, slug: str, url: str) -> Optional[MediaDetails]:
        soup = BeautifulSoup(html, "lxml")

        page_title = (soup.title.string or "").strip().lower() if soup.title else ""
        if "erreur" in page_title:
            logger.debug("Page erreur Animeka pour slug %s", slug)
            return None

        title_el = soup.select_one("td.animestitle")
        year = None
        if title_el:
            title_raw = title_el.get_text(" ", strip=True)
            ym = re.search(r"\((\d{4})\)\s*$", title_raw)
            if ym:
                year = int(ym.group(1))
                title = title_raw[: ym.start()].strip()
            else:
                title = title_raw
        else:
            if soup.title and soup.title.string:
                title = soup.title.string.split(":")[0].strip()
            else:
                return None

        if not title or title.lower().startswith("aucune anime"):
            return None

        fields: dict[str, str] = {}
        for td in soup.select("td.animestxt"):
            text = td.get_text(" ", strip=True)
            if ":" in text:
                key, _, val = text.partition(":")
                key = key.strip().upper()
                val = val.strip()
                if key and val and key not in fields:
                    fields[key] = val

        original_title = fields.get("TITRE ORIGINAL")
        if not year:
            y = fields.get("ANNÉE DE PRODUCTION") or fields.get("ANNEE DE PRODUCTION")
            if y and y[:4].isdigit():
                year = int(y[:4])

        studio_raw = fields.get("STUDIO", "")
        studio = re.sub(r"[\[\]]", "", studio_raw).strip() or None

        genres_raw = fields.get("GENRES", "")
        genres = [g.strip() for g in re.findall(r"\[([^\]]+)\]", genres_raw)]
        if not genres:
            genres = [g.strip() for g in re.split(r"[,|]", genres_raw) if g.strip()]

        episode_count = None
        for val in fields.values():
            m = re.search(r"(\d+)\s*EPS?", val, re.IGNORECASE)
            if m:
                episode_count = int(m.group(1))
                break
        if episode_count is None:
            full = soup.get_text(" ", strip=True)
            m = re.search(r"(\d+)\s*EPS?\b", full, re.IGNORECASE)
            if m:
                episode_count = int(m.group(1))

        synopsis = None
        for subtitle in soup.select("td.animessubtitle"):
            if "synopsis" in subtitle.get_text(strip=True).lower():
                nxt = subtitle.find_next("td", class_="animestxt")
                if nxt:
                    synopsis = nxt.get_text(" ", strip=True)
                    synopsis = re.sub(r"\s*-\w+-\s*$", "", synopsis).strip()
                break
        if not synopsis:
            text = soup.get_text("\n", strip=True)
            syn_match = re.search(
                r"Synopsis\s*\n(.+?)(?:\nCritiques|\nNote de la rédaction|\nBande annonce|\nLicencié)",
                text,
                re.DOTALL | re.IGNORECASE,
            )
            if syn_match:
                synopsis = re.sub(r"\s+", " ", syn_match.group(1)).strip()
                synopsis = re.sub(r"\s*-\w+-\s*$", "", synopsis).strip()

        animeka_id = None
        id_match = re.search(r"/animes/(?:staff|epis)/id_(\d+)", html)
        if id_match:
            animeka_id = id_match.group(1)

        alt_titles: list[str] = []
        for subtitle in soup.select("td.animessubtitle"):
            if "titres alternatifs" in subtitle.get_text(strip=True).lower():
                nxt = subtitle.find_next("td", class_="animestxt")
                if nxt:
                    raw = nxt.get_text("\n", strip=True)
                    for line in raw.split("\n"):
                        line = line.strip()
                        if line and len(line) > 1:
                            alt_titles.append(line)
                break

        return MediaDetails(
            provider=self.name,
            external_id=slug,
            title=title,
            original_title=original_title,
            year=year,
            synopsis=synopsis,
            genres=genres,
            poster_url=None,
            rating=None,
            runtime=None,
            status=None,
            extra={
                "studio": studio,
                "episode_count": episode_count,
                "animeka_id": animeka_id,
                "alternative_titles": alt_titles,
                "source_url": url,
                "attribution": "Données © Animeka – licence CC BY-SA 2.5",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _fetch_episodes(self, anime_id: str) -> list[dict[str, Any]]:
        url = urljoin(BASE_URL, EPISODES_PATH.format(anime_id=anime_id, page=1))
        html = self._get(url)
        if not html:
            return []

        soup = BeautifulSoup(html, "lxml")
        text = soup.get_text("\n", strip=True)
        episodes: list[dict[str, Any]] = []

        pattern = re.compile(
            r"^(\d+)\s*[-–]\s*(.+?)(?:\s*\(([^)]+)\))?\s*$",
            re.MULTILINE,
        )
        skip = {"début", "précédent", "suivant", "fin", "debut"}
        for m in pattern.finditer(text):
            num = int(m.group(1))
            title_fr = m.group(2).strip()
            title_orig = m.group(3).strip() if m.group(3) else None
            if title_fr.lower() in skip:
                continue
            episodes.append(
                {
                    "number": num,
                    "title": title_fr,
                    "title_original": title_orig,
                    "season": 1,
                }
            )

        seen: set[int] = set()
        unique: list[dict[str, Any]] = []
        for ep in episodes:
            if ep["number"] not in seen:
                seen.add(ep["number"])
                unique.append(ep)
        return sorted(unique, key=lambda e: e["number"])

    def close(self) -> None:
        self._client.close()
