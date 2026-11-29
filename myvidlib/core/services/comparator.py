"""Comparateur d'épisodes : référence provider vs fichiers locaux."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from myvidlib.db.models import Episode, ExternalId, MediaType, Season, Series
from myvidlib.providers.animeka import AnimekaProvider
from myvidlib.providers.tmdb import TMDBProvider
from myvidlib.providers.tvdb import TVDBProvider
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.comparator")


@dataclass
class EpisodeCompareRow:
    season: int
    number: int
    title_ref: Optional[str] = None
    title_local: Optional[str] = None
    has_local: bool = False
    has_ref: bool = False
    file_name: Optional[str] = None
    status: str = "missing"  # local_only | ref_only | matched | missing


@dataclass
class SeasonCompareResult:
    season: int
    rows: list[EpisodeCompareRow] = field(default_factory=list)
    local_count: int = 0
    ref_count: int = 0
    matched: int = 0
    missing: int = 0
    extra_local: int = 0


@dataclass
class SeriesCompareResult:
    series_id: int
    title: str
    seasons: list[SeasonCompareResult] = field(default_factory=list)
    provider: Optional[str] = None


class EpisodeComparator:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.tmdb = TMDBProvider()
        self.animeka = AnimekaProvider()
        self.tvdb = TVDBProvider()

    def compare_series(self, series_id: int, fetch_remote: bool = True) -> SeriesCompareResult:
        series = self.session.scalar(
            select(Series)
            .where(Series.id == series_id)
            .options(selectinload(Series.seasons).selectinload(Season.episodes).selectinload(Episode.file))
        )
        if not series:
            return SeriesCompareResult(series_id=series_id, title="?")

        result = SeriesCompareResult(series_id=series_id, title=series.title)
        # Local map (season, ep) -> episode
        local_map: dict[tuple[int, int], Episode] = {}
        for season in series.seasons:
            for ep in season.episodes:
                local_map[(season.number, ep.number)] = ep

        remote_map: dict[tuple[int, int], dict] = {}
        provider_name = None
        if fetch_remote:
            ext = self.session.scalar(
                select(ExternalId).where(
                    ExternalId.media_type == MediaType.SERIES,
                    ExternalId.media_id == series_id,
                )
            )
            if ext:
                provider_name = ext.provider.value
                result.provider = provider_name
                try:
                    if provider_name == "tmdb" and self.tmdb.is_available():
                        for season in series.seasons or [type("S", (), {"number": 1})()]:
                            sn = season.number if hasattr(season, "number") else 1
                            for re in self.tmdb.get_episodes(ext.external_id, sn):
                                num = re.get("number")
                                if num is None:
                                    continue
                                remote_map[(sn, int(num))] = re
                        # also try seasons from provider
                        for sm in self.tmdb.get_seasons(ext.external_id) or []:
                            sn = int(sm.get("number") or 0)
                            if sn <= 0:
                                continue
                            for re in self.tmdb.get_episodes(ext.external_id, sn):
                                num = re.get("number")
                                if num is None:
                                    continue
                                remote_map[(sn, int(num))] = re
                    elif provider_name == "tvdb" and self.tvdb.is_available():
                        for sn in sorted({s.number for s in series.seasons} or {1}):
                            for re in self.tvdb.get_episodes(ext.external_id, sn):
                                num = re.get("number")
                                if num is None:
                                    continue
                                remote_map[(int(re.get("season") or sn), int(num))] = re
                    elif provider_name == "animeka" and self.animeka.is_available():
                        for re in self.animeka.get_episodes(ext.external_id):
                            num = re.get("number")
                            if num is None:
                                continue
                            remote_map[(1, int(num))] = re
                except Exception as exc:
                    logger.warning("Comparateur remote error: %s", exc)

        keys = sorted(set(local_map.keys()) | set(remote_map.keys()))
        by_season: dict[int, list[EpisodeCompareRow]] = {}
        for sn, en in keys:
            loc = local_map.get((sn, en))
            ref = remote_map.get((sn, en))
            row = EpisodeCompareRow(
                season=sn,
                number=en,
                title_ref=(ref or {}).get("title") if ref else None,
                title_local=loc.title if loc else None,
                has_local=bool(loc and loc.file_id),
                has_ref=ref is not None or (loc is not None and not fetch_remote),
                file_name=(loc.file.filename if loc and loc.file else None),
            )
            if row.has_local and (row.has_ref or not remote_map):
                row.status = "matched"
            elif row.has_local and not row.has_ref:
                row.status = "local_only"
            elif not row.has_local and row.has_ref:
                row.status = "ref_only"
            else:
                row.status = "missing"
            by_season.setdefault(sn, []).append(row)

        for sn, rows in sorted(by_season.items()):
            sc = SeasonCompareResult(season=sn, rows=rows)
            sc.local_count = sum(1 for r in rows if r.has_local)
            sc.ref_count = sum(1 for r in rows if r.has_ref)
            sc.matched = sum(1 for r in rows if r.status == "matched")
            sc.missing = sum(1 for r in rows if r.status == "ref_only")
            sc.extra_local = sum(1 for r in rows if r.status == "local_only")
            result.seasons.append(sc)

        return result
