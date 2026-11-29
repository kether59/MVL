"""Repository pour les dossiers sources (MediaRoot)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from myvidlib.db.models import MediaRoot


class MediaRootRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, root_id: int) -> Optional[MediaRoot]:
        return self.session.get(MediaRoot, root_id)

    def get_by_path(self, path: str) -> Optional[MediaRoot]:
        return self.session.scalar(
            select(MediaRoot).where(MediaRoot.path == path)
        )

    def list_all(self, enabled_only: bool = False) -> Sequence[MediaRoot]:
        stmt = select(MediaRoot).order_by(MediaRoot.path)
        if enabled_only:
            stmt = stmt.where(MediaRoot.enabled.is_(True))
        return self.session.scalars(stmt).all()

    def add(
        self,
        path: str | Path,
        label: Optional[str] = None,
        is_network: bool = False,
        is_removable: bool = False,
    ) -> MediaRoot:
        path_str = str(Path(path).resolve()) if not str(path).startswith("\\\\") else str(path)
        existing = self.get_by_path(path_str)
        if existing:
            return existing

        root = MediaRoot(
            path=path_str,
            label=label or Path(path_str).name,
            enabled=True,
            is_network=is_network or path_str.startswith("\\\\"),
            is_removable=is_removable,
        )
        self.session.add(root)
        self.session.flush()
        return root

    def remove(self, root_id: int) -> bool:
        root = self.get_by_id(root_id)
        if root is None:
            return False
        self.session.delete(root)
        return True

    def set_enabled(self, root_id: int, enabled: bool) -> bool:
        root = self.get_by_id(root_id)
        if root is None:
            return False
        root.enabled = enabled
        return True
