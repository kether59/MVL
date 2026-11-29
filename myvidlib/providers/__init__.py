"""Connecteurs de métadonnées MyVidLib."""

from .base import MediaDetails, MetadataProvider, SearchResult
from .animeka import AnimekaProvider
from .animesama import AnimeSamaProvider
from .imdb import IMDBProvider
from .tmdb import TMDBProvider
from .tvdb import TVDBProvider

__all__ = [
    "MetadataProvider",
    "SearchResult",
    "MediaDetails",
    "AnimekaProvider",
    "AnimeSamaProvider",
    "TMDBProvider",
    "TVDBProvider",
    "IMDBProvider",
]
