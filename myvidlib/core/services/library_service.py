"""Service de gestion de la bibliothèque multimédia."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional, Sequence

from sqlalchemy.orm import Session

from myvidlib.core.scanners import LibraryScanner, ScanResult
from myvidlib.db.models import MediaFile, MediaRoot
from myvidlib.db.repositories import MediaFileRepository, MediaRootRepository
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.library")

ProgressCallback = Callable[[int, int, str], None]


class LibraryService:
    """Façade métier pour la gestion des racines et le scan."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.roots = MediaRootRepository(session)
        self.files = MediaFileRepository(session)

    # --- Racines -----------------------------------------------------------

    def add_root(
        self,
        path: str | Path,
        label: Optional[str] = None,
        is_network: bool = False,
        is_removable: bool = False,
    ) -> MediaRoot:
        root = self.roots.add(path, label=label, is_network=is_network, is_removable=is_removable)
        self.session.commit()
        logger.info("Racine ajoutée : %s", root.path)
        return root

    def remove_root(self, root_id: int) -> bool:
        ok = self.roots.remove(root_id)
        if ok:
            self.session.commit()
            logger.info("Racine supprimée : id=%s", root_id)
        return ok

    def list_roots(self, enabled_only: bool = False) -> Sequence[MediaRoot]:
        return self.roots.list_all(enabled_only=enabled_only)

    def get_root(self, root_id: int) -> Optional[MediaRoot]:
        return self.roots.get_by_id(root_id)

    # --- Scan --------------------------------------------------------------

    def scan_root(
        self,
        root_id: int,
        progress_callback: Optional[ProgressCallback] = None,
        extract_info: bool = True,
    ) -> Optional[ScanResult]:
        root = self.roots.get_by_id(root_id)
        if root is None:
            logger.error("Racine introuvable : id=%s", root_id)
            return None

        scanner = LibraryScanner(self.session)
        return scanner.scan_root(root, progress_callback=progress_callback, extract_info=extract_info)

    def scan_all(
        self,
        progress_callback: Optional[ProgressCallback] = None,
        extract_info: bool = True,
    ) -> list[ScanResult]:
        results: list[ScanResult] = []
        for root in self.roots.list_all(enabled_only=True):
            result = self.scan_root(root.id, progress_callback=progress_callback, extract_info=extract_info)
            if result:
                results.append(result)
        return results

    # --- Fichiers ----------------------------------------------------------

    def list_files(
        self,
        root_id: Optional[int] = None,
        limit: Optional[int] = 100,
        offset: int = 0,
    ) -> Sequence[MediaFile]:
        if root_id is not None:
            return self.files.list_by_root(root_id, limit=limit, offset=offset)
        return self.files.list_all(limit=limit, offset=offset)

    def count_files(self) -> int:
        return self.files.count()

    def get_file(self, file_id: int) -> Optional[MediaFile]:
        return self.files.get_by_id(file_id)
