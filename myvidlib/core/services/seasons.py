"""Gestion et synchronisation des saisons / épisodes."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from myvidlib.db.models import Episode, ExternalId, MediaType, ProviderName, Season, Series
from myvidlib.providers.animeka import AnimekaProvider
from myvidlib.providers.tmdb import TMDBProvider
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.seasons")


class SeasonService:
    def __init__(
        self,
        session: Session,
        tmdb: Optional[TMDBProvider] = None,
        animeka: Optional[AnimekaProvider] = None,
    ) -> None:
        self.session = session
        self.tmdb = tmdb or TMDBProvider()
        self.animeka = animeka or AnimekaProvider()

    def get_series_with_seasons(self, series_id: int) -> Optional[Series]:
        return self.session.scalar(
            select(Series)
            .where(Series.id == series_id)
            .options(
                selectinload(Series.seasons).selectinload(Season.episodes).selectinload(Episode.file),
            )
        )

    def season_stats(self, series_id: int) -> list[dict]:
        series = self.get_series_with_seasons(series_id)
        if not series:
            return []
        stats = []
        for season in sorted(series.seasons, key=lambda s: s.number):
            owned = sum(1 for e in season.episodes if e.file_id)
            total = max(season.episode_count or 0, len(season.episodes))
            stats.append(
                {
                    "id": season.id,
                    "number": season.number,
                    "name": season.name or f"Saison {season.number}",
                    "owned": owned,
                    "total": total,
                    "episode_count": season.episode_count,
                    "poster_path": season.poster_path,
                }
            )
        return stats

    def ensure_season(self, series_id: int, number: int, name: Optional[str] = None) -> Season:
        season = self.session.scalar(
            select(Season).where(Season.series_id == series_id, Season.number == number)
        )
        if season is None:
            season = Season(
                series_id=series_id,
                number=number,
                name=name or f"Saison {number}",
            )
            self.session.add(season)
            self.session.flush()
        elif name and not season.name:
            season.name = name
        return season

    def sync_from_provider(self, series_id: int) -> dict:
        """
        Synchronise saisons + titres d'épisodes depuis TMDB ou Animeka
        sans écraser les liaisons fichiers existantes.
        """
        series = self.session.get(Series, series_id)
        if not series:
            return {"ok": False, "message": "Série introuvable"}

        ext = self.session.scalar(
            select(ExternalId).where(
                ExternalId.media_type == MediaType.SERIES,
                ExternalId.media_id == series_id,
            )
        )
        if not ext:
            return {"ok": False, "message": "Aucun identifiant externe (TMDB/Animeka)"}

        created_seasons = 0
        created_eps = 0
        updated_eps = 0

        if ext.provider == ProviderName.TMDB and self.tmdb.is_available():
            details = self.tmdb.get_media_details(ext.external_id, media_type="tv")
            seasons_meta = (details.seasons if details else None) or self.tmdb.get_seasons(ext.external_id)
            for sm in seasons_meta:
                num = sm.get("number")
                if num is None or int(num) < 0:
                    continue
                num = int(num)
                if num == 0:
                    # specials : on les garde
                    pass
                season = self.ensure_season(series_id, num, sm.get("name"))
                if sm.get("episode_count"):
                    season.episode_count = int(sm["episode_count"])
                if sm.get("poster_path") and not season.poster_path:
                    season.poster_path = sm["poster_path"]
                if sm.get("overview") and not season.synopsis:
                    season.synopsis = sm["overview"]
                created_seasons += 1

                remote_eps = self.tmdb.get_episodes(ext.external_id, num)
                for re in remote_eps:
                    ep_num = re.get("number")
                    if ep_num is None:
                        continue
                    ep_num = int(ep_num)
                    episode = self.session.scalar(
                        select(Episode).where(Episode.season_id == season.id, Episode.number == ep_num)
                    )
                    if episode is None:
                        episode = Episode(
                            series_id=series_id,
                            season_id=season.id,
                            number=ep_num,
                            title=re.get("title"),
                            synopsis=re.get("synopsis"),
                            duration=float(re["duration"]) if re.get("duration") else None,
                            thumbnail_path=re.get("still_path"),
                        )
                        self.session.add(episode)
                        created_eps += 1
                    else:
                        if not episode.title and re.get("title"):
                            episode.title = re["title"]
                            updated_eps += 1
                        if not episode.synopsis and re.get("synopsis"):
                            episode.synopsis = re["synopsis"]

            if details and details.extra.get("number_of_seasons"):
                series.total_seasons = int(details.extra["number_of_seasons"])
            if details and details.extra.get("number_of_episodes"):
                series.total_episodes_ref = int(details.extra["number_of_episodes"])

        elif ext.provider == ProviderName.ANIMEKA and self.animeka.is_available():
            # Animeka = souvent une fiche = une saison (ou liste plate)
            # On récupère les épisodes sur la saison 1 par défaut, ou la saison
            # si le slug contient s2 / saison 2
            season_num = 1
            slug = ext.external_id.lower()
            import re as _re
            m = _re.search(r"(?:saison|season|[-_]s)(\d+)", slug)
            if m:
                season_num = int(m.group(1))
            season = self.ensure_season(series_id, season_num)
            created_seasons += 1
            remote_eps = self.animeka.get_episodes(ext.external_id)
            season.episode_count = max(season.episode_count, len(remote_eps))
            for re in remote_eps:
                ep_num = re.get("number")
                if ep_num is None:
                    continue
                ep_num = int(ep_num)
                episode = self.session.scalar(
                    select(Episode).where(Episode.season_id == season.id, Episode.number == ep_num)
                )
                if episode is None:
                    episode = Episode(
                        series_id=series_id,
                        season_id=season.id,
                        number=ep_num,
                        title=re.get("title"),
                    )
                    self.session.add(episode)
                    created_eps += 1
                elif not episode.title and re.get("title"):
                    episode.title = re["title"]
                    updated_eps += 1
            if not series.total_episodes_ref:
                series.total_episodes_ref = len(remote_eps)
            series.total_seasons = max(series.total_seasons, season_num)

        else:
            return {"ok": False, "message": f"Provider {ext.provider.value} indisponible"}

        # Compteurs
        owned = self.session.scalars(
            select(Episode).where(Episode.series_id == series_id, Episode.file_id.is_not(None))
        ).all()
        series.total_episodes_owned = len(owned)
        series.total_seasons = max(
            series.total_seasons,
            len(list(self.session.scalars(select(Season).where(Season.series_id == series_id)).all())),
        )
        self.session.commit()
        logger.info(
            "Sync saisons série %s : seasons~%s eps+%s upd=%s",
            series.title,
            created_seasons,
            created_eps,
            updated_eps,
        )
        return {
            "ok": True,
            "message": f"Saisons synchronisées (+{created_eps} épisodes, {updated_eps} mis à jour)",
            "created_episodes": created_eps,
            "updated_episodes": updated_eps,
        }

    def add_season(self, series_id: int, number: int, name: Optional[str] = None) -> Season:
        season = self.ensure_season(series_id, number, name)
        series = self.session.get(Series, series_id)
        if series:
            series.total_seasons = max(series.total_seasons, number)
        self.session.commit()
        return season
