"""Interface commune des fournisseurs de métadonnées."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class SearchResult:
    """Résultat de recherche générique."""
    provider: str
    external_id: str
    title: str
    original_title: Optional[str] = None
    year: Optional[int] = None
    media_type: str = "movie"  # movie | series
    poster_url: Optional[str] = None
    overview: Optional[str] = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class MediaDetails:
    """Fiche détaillée d'une œuvre."""
    provider: str
    external_id: str
    title: str
    original_title: Optional[str] = None
    year: Optional[int] = None
    synopsis: Optional[str] = None
    genres: list[str] = field(default_factory=list)
    poster_url: Optional[str] = None
    backdrop_url: Optional[str] = None
    rating: Optional[float] = None
    runtime: Optional[int] = None
    status: Optional[str] = None
    seasons: list[dict[str, Any]] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


class MetadataProvider(ABC):
    """Interface que chaque connecteur doit implémenter."""

    name: str = "base"

    @abstractmethod
    def search_media(self, query: str, media_type: Optional[str] = None) -> list[SearchResult]:
        """Recherche une œuvre par titre."""
        ...

    @abstractmethod
    def get_media_details(self, external_id: str, media_type: str = "movie") -> Optional[MediaDetails]:
        """Récupère la fiche complète."""
        ...

    def get_seasons(self, external_id: str) -> list[dict[str, Any]]:
        """Récupère les saisons d'une série (optionnel)."""
        return []

    def get_episodes(self, external_id: str, season_number: int) -> list[dict[str, Any]]:
        """Récupère les épisodes d'une saison (optionnel)."""
        return []

    def get_external_id(self, media_id: int, media_type: str) -> Optional[str]:
        """Retourne l'identifiant externe connu pour un média interne."""
        return None

    def get_source_url(self, external_id: str, media_type: str = "movie") -> Optional[str]:
        """Retourne l'URL de la fiche source."""
        return None

    def is_available(self) -> bool:
        """Indique si le provider est configuré et joignable."""
        return False
