"""Identification des fichiers et association aux métadonnées (Animeka / TMDB)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from myvidlib.core.services.matching import MatchingService, ParsedFilename, parse_filename, score_match
from myvidlib.db.models import (
    Episode,
    ExternalId,
    MediaFile,
    MediaLink,
    MediaType,
    Movie,
    ProviderName,
    Season,
    Series,
    SeriesStatus,
    SeriesType,
)
from myvidlib.providers.animeka import AnimekaProvider
from myvidlib.providers.base import MediaDetails, SearchResult
from myvidlib.providers.imdb import IMDBProvider
from myvidlib.providers.tmdb import TMDBProvider
from myvidlib.providers.tvdb import TVDBProvider
from myvidlib.providers.animesama import AnimeSamaProvider
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.identification")

# Seuil en dessous duquel on propose le fallback / confirmation manuelle
AUTO_ACCEPT_SCORE = 0.75
FALLBACK_MIN_SCORE = 0.35
DISPLAY_MIN_SCORE = 0.12  # affiché pour validation manuelle


@dataclass
class IdentifyCandidate:
    result: SearchResult
    score: float
    provider: str
    details: Optional[MediaDetails] = None


@dataclass
class IdentifyResult:
    file_id: int
    filename: str
    parsed: ParsedFilename
    candidates: list[IdentifyCandidate] = field(default_factory=list)
    auto_selected: Optional[IdentifyCandidate] = None
    applied: bool = False
    message: str = ""


class IdentificationService:
    """
    Routage des providers :
    - Fichier série/animé (SxxExx) → Animeka d'abord, TMDB en fallback
    - Film (pas de S/E) → TMDB
    - Score insuffisant → liste de candidats pour validation manuelle
    """

    def __init__(
        self,
        session: Session,
        animeka: Optional[AnimekaProvider] = None,
        tmdb: Optional[TMDBProvider] = None,
        imdb: Optional[IMDBProvider] = None,
    ) -> None:
        self.session = session
        self.animeka = animeka or AnimekaProvider()
        self.tmdb = tmdb or TMDBProvider()
        self.imdb = imdb or IMDBProvider()
        self.tvdb = TVDBProvider()
        self.animesama = AnimeSamaProvider()
        self.matching = MatchingService(animeka=self.animeka)

    def identify_unmatched(
        self,
        *,
        min_score: float = 1.0,
        limit: Optional[int] = None,
        progress_callback=None,
    ) -> dict:
        """
        Identifie automatiquement les fichiers non encore associés.
        N'applique que si le meilleur score >= min_score (défaut 1.0).
        """
        from myvidlib.db.models import Episode, Movie
        from sqlalchemy import select

        files = list(
            self.session.scalars(select(MediaFile).order_by(MediaFile.id)).all()
        )
        # Filtre déjà identifiés
        movie_ids = {
            m.file_id
            for m in self.session.scalars(select(Movie).where(Movie.file_id.is_not(None))).all()
        }
        ep_ids = {
            e.file_id
            for e in self.session.scalars(select(Episode).where(Episode.file_id.is_not(None))).all()
        }
        pending = [f for f in files if f.id not in movie_ids and f.id not in ep_ids]
        if limit is not None:
            pending = pending[:limit]

        stats = {
            "total": len(pending),
            "auto_applied": 0,
            "needs_review": 0,
            "no_match": 0,
            "errors": 0,
            "applied": [],
            "review": [],
        }

        for idx, mf in enumerate(pending, start=1):
            if progress_callback:
                progress_callback(idx, len(pending), mf.filename)
            try:
                result = self.identify_file(mf.id, auto_apply=False)
                if not result.candidates:
                    stats["no_match"] += 1
                    continue
                best = result.candidates[0]
                if best.score >= min_score:
                    ok = self.apply_match(mf, best, result.parsed)
                    if ok:
                        stats["auto_applied"] += 1
                        stats["applied"].append(
                            {
                                "file": mf.filename,
                                "title": best.result.title,
                                "provider": best.provider,
                                "score": best.score,
                            }
                        )
                    else:
                        stats["errors"] += 1
                else:
                    stats["needs_review"] += 1
                    stats["review"].append(
                        {
                            "file": mf.filename,
                            "best": best.result.title,
                            "score": best.score,
                            "provider": best.provider,
                        }
                    )
            except Exception as exc:
                logger.exception("Batch identify error on %s: %s", mf.filename, exc)
                stats["errors"] += 1

        logger.info(
            "Batch identify done: auto=%s review=%s none=%s errors=%s / %s",
            stats["auto_applied"],
            stats["needs_review"],
            stats["no_match"],
            stats["errors"],
            stats["total"],
        )
        return stats

    def identify_file(
        self,
        file_id: int,
        auto_apply: bool = False,
        prefer_provider: Optional[str] = None,
    ) -> IdentifyResult:
        mf = self.session.get(MediaFile, file_id)
        if mf is None:
            return IdentifyResult(file_id=file_id, filename="", parsed=ParsedFilename(raw=""), message="Fichier introuvable")

        parsed = parse_filename(mf.filename)
        result = IdentifyResult(file_id=file_id, filename=mf.filename, parsed=parsed)

        logger.info(
            "Identify file_id=%s name=%r → title=%r year=%s S%sE%s movie=%s series=%s | tmdb=%s animeka=%s",
            file_id,
            mf.filename,
            parsed.title,
            parsed.year,
            parsed.season,
            parsed.episode,
            parsed.is_movie,
            parsed.is_series,
            self.tmdb.is_available(),
            self.animeka.is_available(),
        )

        if not parsed.title:
            result.message = "Impossible d'extraire un titre du nom de fichier"
            return result

        candidates = self._collect_candidates(parsed, prefer_provider)
        logger.info("Identify candidats: %d", len(candidates))
        for c in candidates[:5]:
            logger.info("  [%s] %.2f %s (%s)", c.provider, c.score, c.result.title, c.result.external_id)
        result.candidates = candidates

        if not candidates:
            tmdb_ok = self.tmdb.is_available()
            if parsed.is_movie and not tmdb_ok:
                result.message = (
                    "Aucune correspondance — TMDB non configuré.\n"
                    "Ouvre Paramètres et ajoute une clé API TMDB (gratuite),\n"
                    "ou colle un lien direct vers la fiche (bouton ci-dessous)."
                )
            elif not tmdb_ok and not self.animeka.is_available():
                result.message = "Aucun provider disponible (TMDB sans clé, Animeka indisponible)"
            else:
                result.message = "Aucune correspondance trouvée (Animeka / TMDB). Tu peux coller un lien direct."
            return result

        best = candidates[0]
        if best.score >= AUTO_ACCEPT_SCORE:
            result.auto_selected = best
            if auto_apply:
                ok = self.apply_match(mf, best, parsed)
                result.applied = ok
                result.message = "Identifié automatiquement" if ok else "Échec d'association"
            else:
                result.message = f"Meilleure proposition : {best.result.title} ({best.provider}, score={best.score:.2f})"
        else:
            result.message = f"{len(candidates)} proposition(s) – validation manuelle recommandée"

        return result

    def apply_match(
        self,
        mf: MediaFile,
        candidate: IdentifyCandidate,
        parsed: Optional[ParsedFilename] = None,
    ) -> bool:
        """Associe un MediaFile à une œuvre (film ou épisode de série)."""
        if parsed is None:
            parsed = parse_filename(mf.filename)

        # Enrichir les détails si besoin
        details = candidate.details
        if details is None:
            details = self._fetch_details(candidate.result)
            candidate.details = details
        if details is None:
            logger.warning("Impossible de récupérer les détails pour %s", candidate.result.external_id)
            return False

        try:
            if candidate.result.media_type == "movie" or (parsed.is_movie and candidate.result.media_type != "series"):
                self._link_movie(mf, details, candidate)
            else:
                self._link_episode(mf, details, candidate, parsed)
            self.session.commit()
            logger.info(
                "Fichier %s associé à %s:%s (%s)",
                mf.filename,
                candidate.provider,
                candidate.result.external_id,
                details.title,
            )
            return True
        except Exception as exc:
            self.session.rollback()
            logger.exception("Échec association : %s", exc)
            return False


    def identify_from_url(self, file_id: int, url: str) -> IdentifyResult:
        """Associe un fichier via une URL TMDB ou Animeka collée manuellement."""
        import re
        mf = self.session.get(MediaFile, file_id)
        if mf is None:
            return IdentifyResult(file_id=file_id, filename="", parsed=ParsedFilename(raw=""), message="Fichier introuvable")

        parsed = parse_filename(mf.filename)
        result = IdentifyResult(file_id=file_id, filename=mf.filename, parsed=parsed)
        url = url.strip()

        # TMDB movie: https://www.themoviedb.org/movie/49051-...
        m = re.search(r"themoviedb\.org/movie/(\d+)", url, re.I)
        if m:
            ext_id = m.group(1)
            details = self.tmdb.get_media_details(ext_id, media_type="movie") if self.tmdb.is_available() else None
            if details is None and not self.tmdb.is_available():
                result.message = "TMDB non configuré (clé API manquante dans Paramètres)"
                return result
            if details is None:
                result.message = f"Fiche TMDB movie/{ext_id} introuvable"
                return result
            candidate = IdentifyCandidate(
                result=SearchResult(
                    provider="tmdb",
                    external_id=ext_id,
                    title=details.title,
                    original_title=details.original_title,
                    year=details.year,
                    media_type="movie",
                    poster_url=details.poster_url,
                    overview=details.synopsis,
                ),
                score=1.0,
                provider="tmdb",
                details=details,
            )
            ok = self.apply_match(mf, candidate, parsed)
            result.applied = ok
            result.auto_selected = candidate
            result.candidates = [candidate]
            result.message = "Associé via lien TMDB" if ok else "Échec association TMDB"
            return result

        # TMDB tv
        m = re.search(r"themoviedb\.org/tv/(\d+)", url, re.I)
        if m:
            ext_id = m.group(1)
            if not self.tmdb.is_available():
                result.message = "TMDB non configuré (clé API manquante dans Paramètres)"
                return result
            details = self.tmdb.get_media_details(ext_id, media_type="tv")
            if details is None:
                result.message = f"Fiche TMDB tv/{ext_id} introuvable"
                return result
            candidate = IdentifyCandidate(
                result=SearchResult(
                    provider="tmdb",
                    external_id=ext_id,
                    title=details.title,
                    original_title=details.original_title,
                    year=details.year,
                    media_type="series",
                    poster_url=details.poster_url,
                    overview=details.synopsis,
                ),
                score=1.0,
                provider="tmdb",
                details=details,
            )
            ok = self.apply_match(mf, candidate, parsed)
            result.applied = ok
            result.auto_selected = candidate
            result.candidates = [candidate]
            result.message = "Associé via lien TMDB série" if ok else "Échec association"
            return result

        # Animeka
        m = re.search(r"animeka\.com/animes/detail/([^/]+?)(?:\.html)?/?$", url, re.I)
        if m:
            slug = m.group(1)
            details = self.animeka.get_media_details(slug)
            if details is None:
                result.message = f"Fiche Animeka introuvable : {slug}"
                return result
            candidate = IdentifyCandidate(
                result=SearchResult(
                    provider="animeka",
                    external_id=slug,
                    title=details.title,
                    original_title=details.original_title,
                    year=details.year,
                    media_type="series",
                    overview=details.synopsis,
                ),
                score=1.0,
                provider="animeka",
                details=details,
            )
            ok = self.apply_match(mf, candidate, parsed)
            result.applied = ok
            result.auto_selected = candidate
            result.candidates = [candidate]
            result.message = "Associé via lien Animeka" if ok else "Échec association Animeka"
            return result

        
        # IMDb
        m = re.search(r"imdb\.com/title/(tt\d+)", url, re.I)
        if m:
            ext_id = m.group(1)
            if not self.imdb.is_available():
                result.message = "OMDb/IMDb non configuré (clé API manquante dans Paramètres)"
                return result
            details = self.imdb.get_media_details(ext_id)
            if details is None:
                result.message = f"Fiche IMDb {ext_id} introuvable"
                return result
            mt = details.extra.get("media_type") or "movie"
            candidate = IdentifyCandidate(
                result=SearchResult(
                    provider="imdb",
                    external_id=ext_id,
                    title=details.title,
                    year=details.year,
                    media_type=mt,
                    poster_url=details.poster_url,
                    overview=details.synopsis,
                ),
                score=1.0,
                provider="imdb",
                details=details,
            )
            ok = self.apply_match(mf, candidate, parsed)
            result.applied = ok
            result.auto_selected = candidate
            result.candidates = [candidate]
            result.message = "Associé via lien IMDb" if ok else "Échec association IMDb"
            return result


        result.message = (
            "URL non reconnue. Formats acceptés :\n"
            "• https://www.themoviedb.org/movie/49051-...\n"
            "• https://www.themoviedb.org/tv/1396-...\n"
            "• https://www.animeka.com/animes/detail/slug.html\n• https://www.imdb.com/title/tt1234567/"
        )
        return result

    # ------------------------------------------------------------------
    # Collecte des candidats
    # ------------------------------------------------------------------


    def _search_titles(self, title: str) -> list[str]:
        """Variantes de requête pour maximiser les hits providers."""
        import re
        variants = []
        base = (title or "").strip()
        if not base:
            return variants
        variants.append(base)
        # sans parenthèses / crochets
        cleaned = re.sub(r"[\(\[].*?[\)\]]", " ", base)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -")
        if cleaned and cleaned.lower() not in {v.lower() for v in variants}:
            variants.append(cleaned)
        # sans ! ? et ponctuation lourde
        soft = re.sub(r"[!?,:;]+", " ", cleaned or base)
        soft = re.sub(r"\s+", " ", soft).strip()
        if soft and soft.lower() not in {v.lower() for v in variants}:
            variants.append(soft)
        # préfixe court (premiers 2-4 tokens significatifs) — utile animés longs
        stop = {"the", "a", "an", "le", "la", "les", "of", "is", "to"}
        tokens = [x for x in re.findall(r"[A-Za-z0-9]+", soft or base) if x.lower() not in stop]
        if len(tokens) >= 2:
            short = " ".join(tokens[:3])
            if short.lower() not in {v.lower() for v in variants}:
                variants.append(short)
            if tokens[0].lower() not in {v.lower() for v in variants} and len(tokens[0]) >= 4:
                variants.append(tokens[0])
        return variants[:5]

    def _collect_candidates(
        self,
        parsed: ParsedFilename,
        prefer_provider: Optional[str] = None,
    ) -> list[IdentifyCandidate]:
        candidates: list[IdentifyCandidate] = []
        title = parsed.title or ""

        use_animeka = prefer_provider == "animeka" or (
            prefer_provider is None and (parsed.is_series or self._looks_like_anime(title))
        )
        use_tmdb = prefer_provider == "tmdb" or prefer_provider is None

        # 1. Animeka en priorité pour les séries / animés
        if use_animeka and self.animeka.is_available():
            queries = [title]
            if parsed.season and parsed.season > 1:
                queries.insert(0, f"{title} saison {parsed.season}")
            seen_ids: set[str] = set()
            for q in queries:
                for r in self.animeka.search_media(q, media_type="series"):
                    if r.external_id in seen_ids:
                        continue
                    seen_ids.add(r.external_id)
                    score = score_match(parsed, r)
                    if score >= DISPLAY_MIN_SCORE:
                        candidates.append(IdentifyCandidate(result=r, score=score, provider="animeka"))

        best_animeka = max((c.score for c in candidates if c.provider == "animeka"), default=0.0)

        # 2. TMDB si film, ou fallback si Animeka faible / absent
        need_tmdb = use_tmdb and self.tmdb.is_available() and (
            prefer_provider == "tmdb"
            or parsed.is_movie
            or best_animeka < AUTO_ACCEPT_SCORE
            or not any(c.provider == "animeka" for c in candidates)
        )
        if need_tmdb:
            if parsed.is_movie and not parsed.is_series:
                media_type = "movie"
            elif parsed.is_series:
                media_type = "tv"
            else:
                media_type = None
            tmdb_queries = [title]
            if parsed.season and parsed.season > 1:
                tmdb_queries.insert(0, f"{title} season {parsed.season}")
            seen_tmdb: set[str] = set()
            for q in tmdb_queries:
                for r in self.tmdb.search_media(q, media_type=media_type):
                    key = f"{r.media_type}:{r.external_id}"
                    if key in seen_tmdb:
                        continue
                    seen_tmdb.add(key)
                    score = score_match(parsed, r)
                    if best_animeka >= AUTO_ACCEPT_SCORE and r.media_type == "series":
                        score *= 0.85
                    if score >= DISPLAY_MIN_SCORE:
                        candidates.append(IdentifyCandidate(result=r, score=score, provider="tmdb"))

        # 3. TVDB (séries)
        if self.tvdb.is_available() and (prefer_provider in (None, "tvdb") or parsed.is_series):
            for q in self._search_titles(title):
                for r in self.tvdb.search_media(q, media_type="series"):
                    score = score_match(parsed, r)
                    if score >= DISPLAY_MIN_SCORE:
                        candidates.append(IdentifyCandidate(result=r, score=score, provider="tvdb"))

        # 3b. Anime-Sama (animés FR)
        if self.animesama.is_available() and (prefer_provider in (None, "animesama") or parsed.is_series):
            for q in self._search_titles(title):
                for r in self.animesama.search_media(q, media_type="series"):
                    score = score_match(parsed, r)
                    logger.info("  animesama candidate %r score=%.2f id=%s", r.title, score, r.external_id)
                    if score >= DISPLAY_MIN_SCORE:
                        candidates.append(IdentifyCandidate(result=r, score=score, provider="animesama"))

        # 4. IMDb (OMDb) — complément notes / secours si peu de résultats
        if self.imdb.is_available() and (prefer_provider in (None, "imdb") or len(candidates) < 3):
            mt = "movie" if parsed.is_movie and not parsed.is_series else ("series" if parsed.is_series else None)
            seen_imdb: set[str] = set()
            for r in self.imdb.search_media(title, media_type=mt):
                if r.external_id in seen_imdb:
                    continue
                seen_imdb.add(r.external_id)
                score = score_match(parsed, r)
                # Légère pénalité vs Animeka/TMDB prioritaires pour le match principal
                score *= 0.95
                if score >= DISPLAY_MIN_SCORE:
                    candidates.append(IdentifyCandidate(result=r, score=score, provider="imdb"))

        # Déduplique par provider+id (garde le meilleur score)
        best: dict[tuple[str, str], IdentifyCandidate] = {}
        for c in candidates:
            key = (c.provider, c.result.external_id)
            if key not in best or c.score > best[key].score:
                best[key] = c
        candidates = list(best.values())
        candidates.sort(key=lambda c: (c.score, 1 if c.provider == "animeka" and parsed.is_series else 0), reverse=True)
        return candidates[:15]

    @staticmethod
    def _looks_like_anime(title: str) -> bool:
        # Heuristique légère : mots-clés fréquents
        t = title.lower()
        keywords = ("anime", "naruto", "one piece", "demon", "slave", "kimetsu", "shonen", "isekai")
        return any(k in t for k in keywords)

    def _fetch_details(self, result: SearchResult) -> Optional[MediaDetails]:
        if result.provider == "animeka":
            return self.animeka.get_media_details(result.external_id, media_type="series")
        if result.provider == "tmdb":
            return self.tmdb.get_media_details(
                result.external_id,
                media_type="tv" if result.media_type == "series" else "movie",
            )
        if result.provider == "imdb":
            return self.imdb.get_media_details(
                result.external_id,
                media_type="series" if result.media_type == "series" else "movie",
            )
        if result.provider == "tvdb":
            return self.tvdb.get_media_details(result.external_id, media_type="series")
        if result.provider == "animesama":
            return self.animesama.get_media_details(result.external_id, media_type="series")
        return None

    # ------------------------------------------------------------------
    # Écriture en base
    # ------------------------------------------------------------------

    def _ensure_external_id(
        self,
        media_type: MediaType,
        media_id: int,
        provider: ProviderName,
        external_id: str,
        url: Optional[str] = None,
    ) -> None:
        existing = self.session.scalar(
            select(ExternalId).where(
                ExternalId.provider == provider,
                ExternalId.external_id == external_id,
                ExternalId.media_type == media_type,
            )
        )
        if existing:
            existing.media_id = media_id
            if url:
                existing.url = url
            return
        self.session.add(
            ExternalId(
                media_type=media_type,
                media_id=media_id,
                provider=provider,
                external_id=external_id,
                url=url,
            )
        )


    def _ensure_media_link(
        self,
        mf: MediaFile,
        media_type: MediaType,
        media_id: int,
        *,
        is_primary: bool,
    ) -> None:
        existing = self.session.scalar(
            select(MediaLink).where(
                MediaLink.media_file_id == mf.id,
                MediaLink.media_type == media_type,
                MediaLink.media_id == media_id,
            )
        )
        if existing:
            if is_primary and not existing.is_primary:
                existing.is_primary = True
            return
        self.session.add(
            MediaLink(
                media_file_id=mf.id,
                media_type=media_type,
                media_id=media_id,
                is_primary=is_primary,
            )
        )

    def _link_movie(self, mf: MediaFile, details: MediaDetails, candidate: IdentifyCandidate) -> None:
        provider = {
            "tmdb": ProviderName.TMDB,
            "animeka": ProviderName.ANIMEKA,
            "imdb": ProviderName.IMDB,
            "tvdb": ProviderName.TVDB,
            "animesama": ProviderName.ANIMESAMA,
        }.get(candidate.provider, ProviderName.TMDB)

        # Libère ce fichier s'il était le primaire d'un autre film (changement d'identité)
        from myvidlib.core.services.cleanup import CleanupService
        for other in list(self.session.scalars(select(Movie).where(Movie.file_id == mf.id)).all()):
            other.file_id = None
            # Si plus aucun lien → fiche orpheline, on la retire
            has_link = self.session.scalar(
                select(MediaLink).where(
                    MediaLink.media_type == MediaType.MOVIE,
                    MediaLink.media_id == other.id,
                )
            )
            if has_link is None:
                CleanupService(self.session).delete_movie(other.id)

        # Cherche un film déjà lié à cet external_id
        ext = self.session.scalar(
            select(ExternalId).where(
                ExternalId.provider == provider,
                ExternalId.external_id == details.external_id,
                ExternalId.media_type == MediaType.MOVIE,
            )
        )
        movie: Optional[Movie] = None
        if ext:
            movie = self.session.get(Movie, ext.media_id)

        if movie is None:
            # Nouveau film : file_id seulement si libre
            movie = Movie(
                title=details.title,
                original_title=details.original_title,
                year=details.year,
                synopsis=details.synopsis,
                poster_path=details.poster_url,
                backdrop_path=getattr(details, "backdrop_url", None),
                genres=details.genres,
                duration=float(details.runtime) if details.runtime else (mf.duration or None),
                rating=details.rating,
                file_id=None,
            )
            self.session.add(movie)
            self.session.flush()
            movie.file_id = mf.id
            primary = True
        else:
            # Mise à jour douce (ne pas écraser si déjà rempli)
            if not movie.synopsis and details.synopsis:
                movie.synopsis = details.synopsis
            if not movie.poster_path and details.poster_url:
                movie.poster_path = details.poster_url
            if details.rating and (not movie.rating or candidate.provider == "imdb"):
                movie.rating = details.rating
            if details.extra.get("director") and not movie.director:
                movie.director = details.extra["director"]
            if movie.file_id is None:
                movie.file_id = mf.id
                primary = True
            else:
                primary = movie.file_id == mf.id
        self._ensure_media_link(mf, MediaType.MOVIE, movie.id, is_primary=primary)

        self._ensure_external_id(
            MediaType.MOVIE,
            movie.id,
            provider,
            details.external_id,
            details.extra.get("source_url") if details.extra else None,
        )

    def _link_episode(
        self,
        mf: MediaFile,
        details: MediaDetails,
        candidate: IdentifyCandidate,
        parsed: ParsedFilename,
    ) -> None:
        provider = {
            "tmdb": ProviderName.TMDB,
            "animeka": ProviderName.ANIMEKA,
            "imdb": ProviderName.IMDB,
            "tvdb": ProviderName.TVDB,
            "animesama": ProviderName.ANIMESAMA,
        }.get(candidate.provider, ProviderName.TMDB)
        series_type = SeriesType.ANIME if candidate.provider in ("animeka", "animesama") else SeriesType.TV
        # Heuristique anime via TMDB
        if series_type == SeriesType.TV and details:
            genres_l = [g.lower() for g in (details.genres or [])]
            if any(g in genres_l for g in ("animation", "anime")):
                series_type = SeriesType.ANIME
            orig = (details.original_title or details.title or "").lower()
            # titres souvent japonais / keywords
            if details.extra.get("original_language") == "ja":
                series_type = SeriesType.ANIME

        # Série existante via external_id ?
        ext = self.session.scalar(
            select(ExternalId).where(
                ExternalId.provider == provider,
                ExternalId.external_id == details.external_id,
                ExternalId.media_type == MediaType.SERIES,
            )
        )
        series: Optional[Series] = None
        if ext:
            series = self.session.get(Series, ext.media_id)

        if series is None:
            series = Series(
                title=details.title,
                original_title=details.original_title,
                synopsis=details.synopsis,
                start_year=details.year,
                status=SeriesStatus.UNKNOWN,
                series_type=series_type,
                poster_path=details.poster_url,
                backdrop_path=getattr(details, "backdrop_url", None),
                genres=details.genres,
                total_episodes_ref=details.extra.get("episode_count") or details.extra.get("number_of_episodes") or 0,
                rating=details.rating,
            )
            self.session.add(series)
            self.session.flush()
            self._ensure_external_id(
                MediaType.SERIES,
                series.id,
                provider,
                details.external_id,
                details.extra.get("source_url") if details.extra else None,
            )

        season_num = parsed.season or 1
        episode_num = parsed.episode or 1

        # Saison
        season = self.session.scalar(
            select(Season).where(Season.series_id == series.id, Season.number == season_num)
        )
        if season is None:
            season = Season(series_id=series.id, number=season_num, name=f"Saison {season_num}")
            self.session.add(season)
            self.session.flush()

        # Épisode
        episode = self.session.scalar(
            select(Episode).where(Episode.season_id == season.id, Episode.number == episode_num)
        )
        # Titre d'épisode depuis le provider si possible
        ep_title = None
        try:
            if candidate.provider == "animeka":
                eps = self.animeka.get_episodes(details.external_id)
            else:
                eps = self.tmdb.get_episodes(details.external_id, season_num)
            for e in eps:
                if e.get("number") == episode_num:
                    ep_title = e.get("title")
                    break
        except Exception:
            pass

        # Libère le fichier s'il était lié à un autre épisode
        for other in self.session.scalars(select(Episode).where(Episode.file_id == mf.id)).all():
            other.file_id = None

        if episode is None:
            episode = Episode(
                series_id=series.id,
                season_id=season.id,
                number=episode_num,
                title=ep_title,
                duration=mf.duration,
                file_id=None,
            )
            self.session.add(episode)
            self.session.flush()
            episode.file_id = mf.id
            primary = True
        else:
            if episode.file_id is None or episode.file_id == mf.id:
                episode.file_id = mf.id
                primary = True
            else:
                # autre fichier déjà primaire → ce fichier est secondaire
                primary = False
            if not episode.title and ep_title:
                episode.title = ep_title
        self._ensure_media_link(mf, MediaType.EPISODE, episode.id, is_primary=primary)

        # Poster TMDB si manquant (surtout après match Animeka)
        if not series.poster_path and self.tmdb.is_available():
            try:
                results = self.tmdb.search_media(series.title, media_type="tv")
                for r in results[:3]:
                    if r.poster_url and score_match(
                        ParsedFilename(raw="", title=series.title, is_series=True),
                        r,
                    ) >= 0.5:
                        series.poster_path = r.poster_url
                        if not series.backdrop_path and getattr(r, "extra", None):
                            pass
                        break
            except Exception as exc:
                logger.debug("Enrichissement poster TMDB échoué: %s", exc)

        # Compteurs
        owned = self.session.scalars(
            select(Episode).where(Episode.series_id == series.id, Episode.file_id.is_not(None))
        ).all()
        series.total_episodes_owned = len(owned)
