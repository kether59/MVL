"""Repository pour les fichiers multimédias."""

from __future__ import annotations

from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from myvidlib.db.models import MediaFile, MediaFileStatus


class MediaFileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, file_id: int) -> Optional[MediaFile]:
        return self.session.get(MediaFile, file_id)

    def get_by_path(self, absolute_path: str) -> Optional[MediaFile]:
        return self.session.scalar(
            select(MediaFile).where(MediaFile.absolute_path == absolute_path)
        )

    def list_by_root(
        self,
        root_id: int,
        status: Optional[MediaFileStatus] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> Sequence[MediaFile]:
        stmt = (
            select(MediaFile)
            .where(MediaFile.root_id == root_id)
            .order_by(MediaFile.filename)
        )
        if status is not None:
            stmt = stmt.where(MediaFile.status == status)
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        return self.session.scalars(stmt).all()

    def list_all(
        self,
        status: Optional[MediaFileStatus] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> Sequence[MediaFile]:
        stmt = select(MediaFile).order_by(MediaFile.added_at.desc())
        if status is not None:
            stmt = stmt.where(MediaFile.status == status)
        if limit is not None:
            stmt = stmt.limit(limit).offset(offset)
        return self.session.scalars(stmt).all()

    def count(self, status: Optional[MediaFileStatus] = None) -> int:
        stmt = select(func.count()).select_from(MediaFile)
        if status is not None:
            stmt = stmt.where(MediaFile.status == status)
        return self.session.scalar(stmt) or 0

    def find_duplicates(self) -> Sequence[tuple[str, int]]:
        """Retourne les hash ayant plus d'un fichier."""
        stmt = (
            select(MediaFile.file_hash, func.count())
            .where(MediaFile.file_hash.is_not(None))
            .group_by(MediaFile.file_hash)
            .having(func.count() > 1)
        )
        return self.session.execute(stmt).all()  # type: ignore[return-value]
