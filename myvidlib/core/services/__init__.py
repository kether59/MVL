"""Services métier MyVidLib."""

from .library_service import LibraryService
from .matching import MatchingService, parse_filename
from .identification import IdentificationService, IdentifyResult, IdentifyCandidate
from .seasons import SeasonService
from .users import UserService
from .comparator import EpisodeComparator, SeriesCompareResult

__all__ = [
    "LibraryService",
    "MatchingService",
    "parse_filename",
    "IdentificationService",
    "IdentifyResult",
    "IdentifyCandidate",
    "SeasonService",
    "UserService",
    "EpisodeComparator",
    "SeriesCompareResult",
]
