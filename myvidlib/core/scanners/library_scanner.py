"""Scanner récursif des dossiers sources de la bibliothèque."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import xxhash
from sqlalchemy import select
from sqlalchemy.orm import Session

from myvidlib.config import get_settings
from myvidlib.core.media_info import extract_media_info
from myvidlib.db.models import MediaFile, MediaFileStatus, MediaRoot, ScanHistory
from myvidlib.utils.logging import get_logger

logger = get_logger("core.scanners")


@dataclass
class ScanResult:
    """Résultat d'un scan."""

    root_id: int
    root_path: str
    files_added: int = 0
    files_updated: int = 0
    files_missing: int = 0
    files_unchanged: int = 0
    errors: list[str] = field(default_factory=list)
    duration_seconds: float = 0.0
    cancelled: bool = False


ProgressCallback = Callable[[int, int, str], None]  # current, total, message
CancelCheck = Callable[[], bool]


class LibraryScanner:
    """Scanner de bibliothèque multimédia."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.settings = get_settings()
        self._cancelled = False

    def cancel(self) -> None:
        """Demande l'annulation du scan en cours."""
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def scan_root(
        self,
        root: MediaRoot,
        progress_callback: Optional[ProgressCallback] = None,
        extract_info: bool = True,
    ) -> ScanResult:
        """
        Scanne un dossier racine de façon récursive.

        - Détecte les nouveaux fichiers
        - Met à jour les fichiers existants (taille, hash, last_seen)
        - Marque comme missing les fichiers absents
        """
        self._cancelled = False
        started = datetime.now(timezone.utc)
        result = ScanResult(root_id=root.id, root_path=root.path)

        root_path = Path(root.path)
        if not root_path.is_dir():
            msg = f"Dossier racine inaccessible : {root.path}"
            logger.error(msg)
            result.errors.append(msg)
            self._record_scan_history(root, result, started, status="error")
            return result

        # Historique
        history = ScanHistory(
            root_id=root.id,
            started_at=started,
            status="running",
        )
        self.session.add(history)
        self.session.flush()

        # Collecte des fichiers vidéo
        video_files = self._collect_video_files(root_path)
        total = len(video_files)
        logger.info("Scan de %s : %d fichiers vidéo trouvés", root.path, total)

        # Index des fichiers déjà connus (absolute_path -> MediaFile)
        existing = {
            mf.absolute_path: mf
            for mf in self.session.scalars(
                select(MediaFile).where(MediaFile.root_id == root.id)
            ).all()
        }
        seen_paths: set[str] = set()

        for idx, file_path in enumerate(video_files, start=1):
            if self._cancelled:
                result.cancelled = True
                break

            abs_path = str(file_path.resolve())
            seen_paths.add(abs_path)

            if progress_callback:
                progress_callback(idx, total, file_path.name)

            try:
                if abs_path in existing:
                    # Mise à jour
                    mf = existing[abs_path]
                    updated = self._update_existing_file(mf, file_path, extract_info)
                    if updated:
                        result.files_updated += 1
                    else:
                        result.files_unchanged += 1
                else:
                    # Nouveau fichier
                    mf = self._create_media_file(root, file_path, extract_info)
                    self.session.add(mf)
                    result.files_added += 1
            except Exception as exc:
                msg = f"Erreur sur {file_path.name} : {exc}"
                logger.exception(msg)
                result.errors.append(msg)

        # Fichiers manquants : marquer ou purger selon config
        purge = bool(getattr(self.settings, "purge_missing_files", True))
        for abs_path, mf in existing.items():
            if abs_path not in seen_paths:
                result.files_missing += 1
                if purge:
                    # Ne conserve pas les fichiers absents du disque
                    logger.info("Purge fichier absent : %s", abs_path)
                    self.session.delete(mf)
                elif mf.status != MediaFileStatus.MISSING:
                    mf.status = MediaFileStatus.MISSING

        # Finalisation
        root.last_scan = datetime.now(timezone.utc)
        finished = datetime.now(timezone.utc)
        result.duration_seconds = (finished - started).total_seconds()

        status = "cancelled" if result.cancelled else "completed"
        history.finished_at = finished
        history.files_added = result.files_added
        history.files_updated = result.files_updated
        history.files_missing = result.files_missing
        history.status = status
        if result.errors:
            history.message = "\n".join(result.errors[:20])

        self.session.commit()
        logger.info(
            "Scan terminé (%s) : +%d ~%d !%d en %.1fs",
            status,
            result.files_added,
            result.files_updated,
            result.files_missing,
            result.duration_seconds,
        )
        return result

    def _collect_video_files(self, root: Path) -> list[Path]:
        """Collecte récursivement tous les fichiers vidéo."""
        extensions = {ext.lower() for ext in self.settings.video_extensions}
        files: list[Path] = []
        try:
            for path in root.rglob("*"):
                if self._cancelled:
                    break
                if path.is_file() and path.suffix.lower() in extensions:
                    files.append(path)
        except PermissionError as exc:
            logger.warning("Permission refusée sur %s : %s", root, exc)
        return sorted(files)

    def _create_media_file(
        self,
        root: MediaRoot,
        file_path: Path,
        extract_info: bool,
    ) -> MediaFile:
        """Crée un nouvel enregistrement MediaFile."""
        abs_path = str(file_path.resolve())
        rel_path = str(file_path.relative_to(Path(root.path)))

        size = 0
        try:
            size = file_path.stat().st_size
        except OSError:
            pass

        file_hash = self._compute_hash(file_path)

        duration = width = height = fps = None
        video_codec = audio_codecs = subtitle_tracks = None

        if extract_info:
            info = extract_media_info(file_path)
            duration = info.duration
            width = info.width
            height = info.height
            fps = info.fps
            video_codec = info.video_codec
            audio_codecs = info.audio_codecs_str
            subtitle_tracks = info.subtitle_tracks_str
            if info.size:
                size = info.size

        return MediaFile(
            root_id=root.id,
            relative_path=rel_path,
            absolute_path=abs_path,
            filename=file_path.name,
            size=size,
            file_hash=file_hash,
            duration=duration,
            width=width,
            height=height,
            video_codec=video_codec,
            audio_codecs=audio_codecs,
            subtitle_tracks=subtitle_tracks,
            fps=fps,
            status=MediaFileStatus.PRESENT,
        )

    def _update_existing_file(
        self,
        mf: MediaFile,
        file_path: Path,
        extract_info: bool,
    ) -> bool:
        """Met à jour un fichier existant. Retourne True si modifié."""
        updated = False
        now = datetime.now(timezone.utc)

        try:
            size = file_path.stat().st_size
        except OSError:
            size = mf.size

        if size != mf.size:
            mf.size = size
            mf.file_hash = self._compute_hash(file_path)
            updated = True

        mf.last_seen = now
        if mf.status != MediaFileStatus.PRESENT:
            mf.status = MediaFileStatus.PRESENT
            updated = True

        # Ré-extraction optionnelle si durée manquante
        if extract_info and mf.duration is None:
            info = extract_media_info(file_path)
            if info.duration is not None:
                mf.duration = info.duration
                mf.width = info.width
                mf.height = info.height
                mf.video_codec = info.video_codec
                mf.audio_codecs = info.audio_codecs_str
                mf.subtitle_tracks = info.subtitle_tracks_str
                mf.fps = info.fps
                updated = True

        return updated

    def _compute_hash(self, file_path: Path) -> Optional[str]:
        """Calcule un hash rapide (xxhash64 du début + fin + taille)."""
        try:
            size = file_path.stat().st_size
            chunk = self.settings.hash_chunk_size
            hasher = xxhash.xxh64()

            with file_path.open("rb") as f:
                # Début
                data = f.read(chunk)
                hasher.update(data)

                if size > chunk * 2:
                    # Fin
                    f.seek(max(0, size - chunk))
                    data = f.read(chunk)
                    hasher.update(data)

            # Inclut la taille pour distinguer les fichiers tronqués
            hasher.update(str(size).encode())
            return hasher.hexdigest()
        except OSError as exc:
            logger.debug("Impossible de hasher %s : %s", file_path, exc)
            return None

    def _record_scan_history(
        self,
        root: MediaRoot,
        result: ScanResult,
        started: datetime,
        status: str,
    ) -> None:
        history = ScanHistory(
            root_id=root.id,
            started_at=started,
            finished_at=datetime.now(timezone.utc),
            files_added=result.files_added,
            files_updated=result.files_updated,
            files_missing=result.files_missing,
            status=status,
            message="\n".join(result.errors[:10]) if result.errors else None,
        )
        self.session.add(history)
        self.session.commit()
