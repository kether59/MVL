"""Gestion utilisateurs, favoris, visionnage, listes."""

from __future__ import annotations

from myvidlib.utils.security import hash_password, verify_password
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from myvidlib.db.models import (
    Favorite,
    MediaType,
    User,
    UserList,
    UserListItem,
    UserRole,
    WatchedStatus,
    WatchHistory,
    WatchProgress,
)
from myvidlib.utils.logging import get_logger

logger = get_logger("core.services.users")

DEFAULT_USER = "local"

class UserService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def ensure_default_user(self) -> User:
        user = self.session.scalar(select(User).where(User.username == DEFAULT_USER))
        if user is None:
            user = User(
                username=DEFAULT_USER,
                password_hash=hash_password(""),          # ← changé
                role=UserRole.ADMIN,
                display_name="Local",
            )
            self.session.add(user)
            self.session.flush()
        return user

    def list_users(self) -> list[User]:
        return list(self.session.scalars(select(User).where(User.is_active == True)).all())  # noqa: E712

    def create_user(self, username: str, display_name: Optional[str] = None, password: str = "") -> User:
        user = User(
            username=username.strip(),
            password_hash=hash_password(password),        # ← changé
            role=UserRole.USER,
            display_name=display_name or username,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def get_user(self, user_id: int) -> Optional[User]:
        return self.session.get(User, user_id)

    def check_password(self, user: User, password: str) -> bool:
        """Vérifie le mot de passe d'un utilisateur."""
        return verify_password(password, user.password_hash)

    # --- Visionnage ---
    def set_status(
        self,
        user_id: int,
        media_type: MediaType,
        media_id: int,
        status: WatchedStatus,
    ) -> WatchProgress:
        wp = self.session.scalar(
            select(WatchProgress).where(
                WatchProgress.user_id == user_id,
                WatchProgress.media_type == media_type,
                WatchProgress.media_id == media_id,
            )
        )
        if wp is None:
            wp = WatchProgress(
                user_id=user_id,
                media_type=media_type,
                media_id=media_id,
                status=status,
                finished=(status == WatchedStatus.WATCHED),
            )
            self.session.add(wp)
        else:
            wp.status = status
            wp.finished = status == WatchedStatus.WATCHED
        if status == WatchedStatus.WATCHED:
            self.session.add(
                WatchHistory(
                    user_id=user_id,
                    media_type=media_type,
                    media_id=media_id,
                    completed=True,
                )
            )
        self.session.flush()
        return wp

    def get_status(self, user_id: int, media_type: MediaType, media_id: int) -> WatchedStatus:
        wp = self.session.scalar(
            select(WatchProgress).where(
                WatchProgress.user_id == user_id,
                WatchProgress.media_type == media_type,
                WatchProgress.media_id == media_id,
            )
        )
        return wp.status if wp else WatchedStatus.UNWATCHED

    def update_progress(
        self, user_id: int, media_type: MediaType, media_id: int, position: float, duration: Optional[float]
    ) -> None:
        wp = self.session.scalar(
            select(WatchProgress).where(
                WatchProgress.user_id == user_id,
                WatchProgress.media_type == media_type,
                WatchProgress.media_id == media_id,
            )
        )
        if wp is None:
            wp = WatchProgress(
                user_id=user_id,
                media_type=media_type,
                media_id=media_id,
                position_seconds=position,
                duration_seconds=duration,
                status=WatchedStatus.IN_PROGRESS,
            )
            self.session.add(wp)
        else:
            wp.position_seconds = position
            if duration:
                wp.duration_seconds = duration
            if duration and position / duration > 0.9:
                wp.status = WatchedStatus.WATCHED
                wp.finished = True
            else:
                wp.status = WatchedStatus.IN_PROGRESS
        self.session.flush()

    # --- Favoris ---
    def toggle_favorite(self, user_id: int, media_type: MediaType, media_id: int) -> bool:
        fav = self.session.scalar(
            select(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.media_type == media_type,
                Favorite.media_id == media_id,
            )
        )
        if fav:
            self.session.delete(fav)
            self.session.flush()
            return False
        self.session.add(Favorite(user_id=user_id, media_type=media_type, media_id=media_id))
        self.session.flush()
        return True

    def is_favorite(self, user_id: int, media_type: MediaType, media_id: int) -> bool:
        return (
            self.session.scalar(
                select(Favorite).where(
                    Favorite.user_id == user_id,
                    Favorite.media_type == media_type,
                    Favorite.media_id == media_id,
                )
            )
            is not None
        )

    def list_favorites(self, user_id: int) -> list[Favorite]:
        return list(self.session.scalars(select(Favorite).where(Favorite.user_id == user_id)).all())

    # --- Listes ---
    def create_list(self, user_id: int, name: str) -> UserList:
        ul = UserList(user_id=user_id, name=name)
        self.session.add(ul)
        self.session.flush()
        return ul

    def add_to_list(self, list_id: int, media_type: MediaType, media_id: int) -> None:
        existing = self.session.scalar(
            select(UserListItem).where(
                UserListItem.list_id == list_id,
                UserListItem.media_type == media_type,
                UserListItem.media_id == media_id,
            )
        )
        if existing:
            return
        count = len(list(self.session.scalars(select(UserListItem).where(UserListItem.list_id == list_id)).all()))
        self.session.add(
            UserListItem(list_id=list_id, media_type=media_type, media_id=media_id, position=count)
        )
        self.session.flush()

    def user_lists(self, user_id: int) -> list[UserList]:
        return list(self.session.scalars(select(UserList).where(UserList.user_id == user_id)).all())
