"""Nettoyage des fiches orphelines (sans fichier lié)."""

from __future__ import annotations

from sqlalchemy import select, or_
from sqlalchemy.orm import Session

from myvidlib.db.models import Episode, ExternalId, Favorite, MediaLink, MediaType, Movie, Series, WatchProgress
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.cleanup")


class CleanupService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def delete_movie(self, movie_id: int) -> bool:
        movie = self.session.get(Movie, movie_id)
        if not movie:
            return False
        self._purge_user_data(MediaType.MOVIE, movie_id)
        self.session.execute(
            MediaLink.__table__.delete().where(
                MediaLink.media_type == MediaType.MOVIE,
                MediaLink.media_id == movie_id,
            )
        )
        self.session.execute(
            ExternalId.__table__.delete().where(
                ExternalId.media_type == MediaType.MOVIE,
                ExternalId.media_id == movie_id,
            )
        )
        self.session.delete(movie)
        self.session.flush()
        logger.info("Film supprimé de la bibliothèque id=%s", movie_id)
        return True

    def delete_series(self, series_id: int) -> bool:
        series = self.session.get(Series, series_id)
        if not series:
            return False
        self._purge_user_data(MediaType.SERIES, series_id)
        self.session.execute(
            ExternalId.__table__.delete().where(
                ExternalId.media_type == MediaType.SERIES,
                ExternalId.media_id == series_id,
            )
        )
        self.session.delete(series)  # cascade seasons/episodes
        self.session.flush()
        logger.info("Série supprimée de la bibliothèque id=%s", series_id)
        return True

    def purge_orphan_movies(self) -> int:
        """Supprime les films sans file_id et sans MediaLink."""
        movies = list(self.session.scalars(select(Movie)).all())
        removed = 0
        for m in movies:
            if m.file_id is not None:
                continue
            links = self.session.scalars(
                select(MediaLink).where(
                    MediaLink.media_type == MediaType.MOVIE,
                    MediaLink.media_id == m.id,
                )
            ).all()
            if links:
                continue
            self.delete_movie(m.id)
            removed += 1
        return removed

    def _purge_user_data(self, media_type: MediaType, media_id: int) -> None:
        self.session.execute(
            Favorite.__table__.delete().where(
                Favorite.media_type == media_type,
                Favorite.media_id == media_id,
            )
        )
        self.session.execute(
            WatchProgress.__table__.delete().where(
                WatchProgress.media_type == media_type,
                WatchProgress.media_id == media_id,
            )
        )
