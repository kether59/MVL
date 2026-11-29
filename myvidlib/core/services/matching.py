"""Service de matching fichiers locaux ↔ métadonnées fournisseurs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from myvidlib.providers.base import MediaDetails, SearchResult
from myvidlib.providers.animeka import AnimekaProvider
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.matching")


@dataclass
class ParsedFilename:
    """Résultat du parsing d'un nom de fichier vidéo."""

    raw: str
    title: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    year: Optional[int] = None
    is_series: bool = False
    is_movie: bool = False
    confidence: float = 0.0


SEASON_EP_PATTERNS = [
    re.compile(
        r"[Ss]aison\s*(\d{1,2})\s*[_\-.]?\s*[ÉEe]pisode\s*(\d{1,3})",
        re.IGNORECASE,
    ),
    re.compile(r"[Ss](\d{1,2})\s*[Ee](\d{1,3})"),
    re.compile(r"(?<!\d)(\d{1,2})\s*[xX]\s*(\d{1,3})(?!\d)"),
    re.compile(r"(?:^|[\s._\-])[ÉEe]p(?:isode)?\.?\s*(\d{1,3})\b"),
]

YEAR_PATTERN = re.compile(r"\b(19[5-9]\d|20[0-2]\d)\b")

NOISE = re.compile(
    r"\b("
    r"VOSTFR|VOST|VFQ|VFF|VOVFST|TRUEFR|TRUEFRENCH|FRENCH|MULTI|VF|"
    r"WEB[- ]?DL|WEBRip|HDTV|BluRay|BDRip|BRRip|DVDRip|"
    r"x264|h264|x265|h265|HEVC|AVC|AAC|AC3|DTS|10bit|"
    r"1080p|720p|480p|2160p|4K|UHD|HDR|DV|"
    r"COMPLETE|INTEGRALE|BATCH|SPECIAL|REPACK|PROPER|UNCENSORED|NC|"
    r"mHDgz|musidingue|Fw|TyHD|LOST"
    r")\b",
    re.IGNORECASE,
)

# Tags techniques collés (AC3-xxx, X264-xxx)
TECH_TAIL = re.compile(
    r"[\s._-]*(?:x264|h264|x265|h265|ac3|aac|dts|webrip|web-?dl)[\w.-]*$",
    re.IGNORECASE,
)

SEASON_EP_CLEAN = re.compile(
    r"[Ss]aison\s*\d{1,2}\s*[_\-.]?\s*[ÉEe]pisode\s*\d{1,3}"
    r"|[Ss]\d{1,2}\s*[Ee]\d{1,3}"
    r"|\d{1,2}\s*[xX]\s*\d{1,3}"
    r"|[ÉEe]p(?:isode)?\.?\s*\d{1,3}",
    re.IGNORECASE,
)

# Particules de film à préserver dans le titre
MOVIE_PREFIXES = re.compile(r"^(the|le|la|les|un|une|a|an)\s+", re.IGNORECASE)


def parse_filename(filename: str) -> ParsedFilename:
    """Analyse un nom de fichier pour en extraire titre / saison / épisode."""
    name = filename
    if "." in name:
        name = name.rsplit(".", 1)[0]

    result = ParsedFilename(raw=filename)
    season: Optional[int] = None
    episode: Optional[int] = None
    match_span: Optional[tuple[int, int]] = None

    for pat in SEASON_EP_PATTERNS:
        m = pat.search(name)
        if not m:
            continue
        groups = m.groups()
        if len(groups) == 2:
            season = int(groups[0])
            episode = int(groups[1])
        elif len(groups) == 1:
            episode = int(groups[0])
            season = 1
        match_span = m.span()
        break

    if match_span:
        title_part = name[: match_span[0]]
    else:
        title_part = name

    title_part = SEASON_EP_CLEAN.sub(" ", title_part)
    title_part = NOISE.sub(" ", title_part)
    title_part = TECH_TAIL.sub("", title_part)
    # Points / underscores → espaces
    title_part = re.sub(r"[._]+", " ", title_part)
    title_part = re.sub(r"[\[\]()]+", " ", title_part)
    # Codes langue isolés restants
    title_part = re.sub(r"\b(FR|EN|ENG|VO|VF|NC)\b", " ", title_part, flags=re.I)
    title_part = re.sub(r"\s+", " ", title_part).strip(" -_.")

    # Année : extraire et retirer du titre (sauf si début de titre type 2001)
    years = list(YEAR_PATTERN.finditer(title_part))
    if years:
        # Prend la dernière année trouvée (souvent l'année de sortie en fin)
        last = years[-1]
        result.year = int(last.group(1))
        # Retire toutes les années qui ne sont pas en position 0
        parts = []
        last_end = 0
        for ym in years:
            if ym.start() == 0:
                parts.append(title_part[last_end:ym.end()])
                last_end = ym.end()
            else:
                parts.append(title_part[last_end:ym.start()])
                last_end = ym.end()
        parts.append(title_part[last_end:])
        title_part = " ".join(p.strip() for p in parts if p.strip())
        title_part = re.sub(r"\s+", " ", title_part).strip(" -_.")

    # Retire un numéro de film isolé type "The Hobbit 1" → garde "The Hobbit" + sous-titre
    # mais conserve le sous-titre entre parenthèses déjà fusionné
    title_part = re.sub(r"\s+\d{1,2}\s+$", "", title_part).strip()

    result.title = title_part or None
    result.season = season
    result.episode = episode
    result.is_series = season is not None or episode is not None
    result.is_movie = not result.is_series and result.title is not None
    result.confidence = 0.7 if result.title else 0.2
    if result.is_series and season is not None and episode is not None:
        result.confidence = 0.85

    return result


def score_match(parsed: ParsedFilename, result: SearchResult) -> float:
    """Score de similarité entre un fichier parsé et un résultat provider."""
    if not parsed.title or not result.title:
        return 0.0

    t1 = parsed.title.lower().strip()
    t2 = result.title.lower().strip()
    o2 = (result.original_title or "").lower().strip()
    slug = (result.external_id or "").lower().replace("-", " ")
    blob = f"{t2} {o2} {slug}"

    # Correspondance exacte
    if t1 == t2 or (o2 and t1 == o2):
        score = 1.0
    elif t1 in t2 or t2 in t1 or (o2 and (t1 in o2 or o2 in t1)):
        score = 0.88
    else:
        stop = {
            "the", "le", "la", "les", "a", "an", "un", "une", "of", "de", "du", "des",
            "and", "or", "is", "to", "in", "on", "for", "with", "no", "nc",
            "season", "saison", "episode", "film", "movie", "tv",
        }
        tokens1 = [x for x in re.findall(r"[a-z0-9]+", t1) if x not in stop and len(x) > 1]
        tokens2 = [x for x in re.findall(r"[a-z0-9]+", blob) if x not in stop and len(x) > 1]
        set1, set2 = set(tokens1), set(tokens2)
        if not set1 or not set2:
            score = 0.0
        else:
            inter = set1 & set2
            # Jaccard
            jacc = len(inter) / max(len(set1 | set2), 1)
            # Couverture des tokens fichier dans le résultat
            cover = len(inter) / max(len(set1), 1)
            # Bonus si le début du titre (1-3 tokens significatifs) matche
            head = tokens1[:3]
            head_hits = sum(1 for h in head if h in set2)
            head_bonus = 0.15 * (head_hits / max(len(head), 1))
            score = min(0.95, max(jacc * 0.7 + cover * 0.5, cover * 0.85) + head_bonus)
            # Si le premier mot fort matche (souvent le nom court anime)
            if tokens1 and tokens1[0] in set2 and len(tokens1[0]) >= 4:
                score = max(score, 0.55)

    # Bonus année
    if parsed.year and result.year:
        if parsed.year == result.year:
            score = min(1.0, score + 0.08)
        elif abs(parsed.year - result.year) <= 1:
            score = min(1.0, score + 0.03)
        else:
            score = max(0.0, score - 0.12)

    # Bonus saison spécifique dans le titre provider
    if parsed.season and parsed.is_series:
        season_hint = f"saison {parsed.season}"
        if season_hint in blob or f"s{parsed.season}" in blob.replace(" ", ""):
            score = min(1.0, score + 0.05)
        elif parsed.season > 1 and "saison 1" in blob and season_hint not in blob:
            score = max(0.0, score - 0.08)

    return round(max(0.0, min(1.0, score)), 3)



class MatchingService:
    """Orchestre la recherche de correspondances auprès des providers."""

    def __init__(self, animeka: Optional[AnimekaProvider] = None) -> None:
        self.animeka = animeka or AnimekaProvider(enabled=True)

    def match_anime(self, filename: str) -> list[SearchResult]:
        parsed = parse_filename(filename)
        if not parsed.title:
            return []

        logger.info(
            "Matching Animeka pour %r → titre=%r S%sE%s",
            filename,
            parsed.title,
            parsed.season,
            parsed.episode,
        )
        # Enrichit la requête avec le numéro de saison si > 1
        query = parsed.title
        if parsed.season and parsed.season > 1:
            results = self.animeka.search_media(f"{parsed.title} saison {parsed.season}")
            results += self.animeka.search_media(parsed.title)
        else:
            results = self.animeka.search_media(query)

        # Déduplique par external_id
        seen: set[str] = set()
        unique: list[SearchResult] = []
        for r in results:
            if r.external_id not in seen:
                seen.add(r.external_id)
                unique.append(r)

        scored: list[tuple[float, SearchResult]] = []
        for r in unique:
            s = score_match(parsed, r)
            if s > 0.25:
                scored.append((s, r))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in scored[:8]]

    def get_anime_details(self, slug: str) -> Optional[MediaDetails]:
        return self.animeka.get_media_details(slug)

    def get_anime_episodes(self, slug: str) -> list[dict]:
        return self.animeka.get_episodes(slug)

    @staticmethod
    def _score(parsed: ParsedFilename, result: SearchResult) -> float:
        return score_match(parsed, result)
