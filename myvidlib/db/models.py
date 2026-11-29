"""Modèles SQLAlchemy de MyVidLib (V1)."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from myvidlib.db.engine import Base


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class UserRole(str, enum.Enum):
    ADMIN = "admin"
    USER = "user"


class MediaFileStatus(str, enum.Enum):
    PRESENT = "present"
    MISSING = "missing"
    MOVED = "moved"


class WatchedStatus(str, enum.Enum):
    UNWATCHED = "unwatched"
    TO_WATCH = "to_watch"          # à voir
    IN_PROGRESS = "in_progress"    # à suivre / en cours
    WATCHED = "watched"            # visionné


class SeriesStatus(str, enum.Enum):
    ONGOING = "ongoing"
    ENDED = "ended"
    UNKNOWN = "unknown"


class SeriesType(str, enum.Enum):
    TV = "tv"
    ANIME = "anime"


class MediaType(str, enum.Enum):
    MOVIE = "movie"
    SERIES = "series"
    EPISODE = "episode"


class ProviderName(str, enum.Enum):
    TMDB = "tmdb"
    ANIMEKA = "animeka"
    ANIMESAMA = "animesama"
    TVDB = "tvdb"
    IMDB = "imdb"
    MANUAL = "manual"


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole), default=UserRole.USER, nullable=False
    )
    display_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    watch_progress: Mapped[list["WatchProgress"]] = relationship(back_populates="user")
    watch_history: Mapped[list["WatchHistory"]] = relationship(back_populates="user")
    favorites: Mapped[list["Favorite"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    lists: Mapped[list["UserList"]] = relationship(back_populates="user", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username!r} role={self.role}>"


class MediaRoot(Base):
    __tablename__ = "media_roots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    path: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_network: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_removable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_scan: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    files: Mapped[list["MediaFile"]] = relationship(back_populates="root", cascade="all, delete-orphan")
    scan_history: Mapped[list["ScanHistory"]] = relationship(back_populates="root")

    def __repr__(self) -> str:
        return f"<MediaRoot id={self.id} path={self.path!r}>"


class MediaFile(Base):
    __tablename__ = "media_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    root_id: Mapped[int] = mapped_column(ForeignKey("media_roots.id", ondelete="CASCADE"), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    absolute_path: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # bytes
    file_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # seconds
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    video_codec: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    audio_codecs: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)  # JSON list as str
    subtitle_tracks: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    fps: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[MediaFileStatus] = mapped_column(
        Enum(MediaFileStatus), default=MediaFileStatus.PRESENT, nullable=False
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    root: Mapped["MediaRoot"] = relationship(back_populates="files")
    movie: Mapped[Optional["Movie"]] = relationship(back_populates="file", uselist=False)
    episode: Mapped[Optional["Episode"]] = relationship(back_populates="file", uselist=False)

    def __repr__(self) -> str:
        return f"<MediaFile id={self.id} filename={self.filename!r}>"


class Movie(Base):
    __tablename__ = "movies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    original_title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    synopsis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    poster_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    backdrop_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    genres: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)  # list[str]
    director: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    cast: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)  # list[str]
    duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("media_files.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    watched_status: Mapped[WatchedStatus] = mapped_column(
        Enum(WatchedStatus), default=WatchedStatus.UNWATCHED, nullable=False
    )
    last_watched: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    file: Mapped[Optional["MediaFile"]] = relationship(back_populates="movie")
    external_ids: Mapped[list["ExternalId"]] = relationship(
        back_populates="movie",
        primaryjoin="and_(ExternalId.media_type=='movie', foreign(ExternalId.media_id)==Movie.id)",
        viewonly=True,
        overlaps="series,episode",
    )

    def __repr__(self) -> str:
        return f"<Movie id={self.id} title={self.title!r} year={self.year}>"


class Series(Base):
    __tablename__ = "series"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    original_title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    synopsis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    end_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[SeriesStatus] = mapped_column(
        Enum(SeriesStatus), default=SeriesStatus.UNKNOWN, nullable=False
    )
    series_type: Mapped[SeriesType] = mapped_column(
        Enum(SeriesType), default=SeriesType.TV, nullable=False, index=True
    )
    poster_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    backdrop_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    genres: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    total_seasons: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_episodes_ref: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_episodes_owned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    seasons: Mapped[list["Season"]] = relationship(
        back_populates="series", cascade="all, delete-orphan", order_by="Season.number"
    )
    episodes: Mapped[list["Episode"]] = relationship(
        back_populates="series", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Series id={self.id} title={self.title!r} type={self.series_type}>"


class Season(Base):
    __tablename__ = "seasons"
    __table_args__ = (UniqueConstraint("series_id", "number", name="uq_season_series_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    synopsis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    poster_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    episode_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    series: Mapped["Series"] = relationship(back_populates="seasons")
    episodes: Mapped[list["Episode"]] = relationship(
        back_populates="season", cascade="all, delete-orphan", order_by="Episode.number"
    )

    def __repr__(self) -> str:
        return f"<Season id={self.id} series_id={self.series_id} number={self.number}>"


class Episode(Base):
    __tablename__ = "episodes"
    __table_args__ = (
        UniqueConstraint("season_id", "number", name="uq_episode_season_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), nullable=False)
    season_id: Mapped[int] = mapped_column(ForeignKey("seasons.id", ondelete="CASCADE"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    synopsis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    air_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    thumbnail_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    file_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("media_files.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    watched_status: Mapped[WatchedStatus] = mapped_column(
        Enum(WatchedStatus), default=WatchedStatus.UNWATCHED, nullable=False
    )

    series: Mapped["Series"] = relationship(back_populates="episodes")
    season: Mapped["Season"] = relationship(back_populates="episodes")
    file: Mapped[Optional["MediaFile"]] = relationship(back_populates="episode")

    def __repr__(self) -> str:
        return f"<Episode id={self.id} S{self.season_id:02d}E{self.number:02d} title={self.title!r}>"



class MediaLink(Base):
    """Lien fichier ↔ œuvre (plusieurs emplacements pour un même film/épisode)."""
    __tablename__ = "media_links"
    __table_args__ = (
        UniqueConstraint("media_file_id", "media_type", "media_id", name="uq_media_link"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    media_file_id: Mapped[int] = mapped_column(
        ForeignKey("media_files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    media_type: Mapped[MediaType] = mapped_column(Enum(MediaType), nullable=False, index=True)
    media_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    file: Mapped["MediaFile"] = relationship()

    def __repr__(self) -> str:
        return f"<MediaLink file={self.media_file_id} {self.media_type.value}:{self.media_id}>"


class ExternalId(Base):
    __tablename__ = "external_ids"
    __table_args__ = (
        UniqueConstraint("provider", "external_id", "media_type", name="uq_external_provider_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    media_type: Mapped[MediaType] = mapped_column(Enum(MediaType), nullable=False, index=True)
    media_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    provider: Mapped[ProviderName] = mapped_column(Enum(ProviderName), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relations viewonly (polymorphiques simplifiées)
    movie: Mapped[Optional["Movie"]] = relationship(
        back_populates="external_ids",
        primaryjoin="and_(ExternalId.media_type=='movie', foreign(ExternalId.media_id)==Movie.id)",
        viewonly=True,
        overlaps="series,episode",
    )

    def __repr__(self) -> str:
        return f"<ExternalId {self.provider}:{self.external_id} for {self.media_type}:{self.media_id}>"


class WatchProgress(Base):
    __tablename__ = "watch_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "media_type", "media_id", name="uq_progress_user_media"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    media_type: Mapped[MediaType] = mapped_column(Enum(MediaType), nullable=False)
    media_id: Mapped[int] = mapped_column(Integer, nullable=False)
    position_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    finished: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[WatchedStatus] = mapped_column(
        Enum(WatchedStatus), default=WatchedStatus.UNWATCHED, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="watch_progress")

    def __repr__(self) -> str:
        return f"<WatchProgress user={self.user_id} {self.media_type}:{self.media_id} @ {self.position_seconds}s>"


class WatchHistory(Base):
    __tablename__ = "watch_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    media_type: Mapped[MediaType] = mapped_column(Enum(MediaType), nullable=False)
    media_id: Mapped[int] = mapped_column(Integer, nullable=False)
    watched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    position_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user: Mapped["User"] = relationship(back_populates="watch_history")

    def __repr__(self) -> str:
        return f"<WatchHistory user={self.user_id} {self.media_type}:{self.media_id}>"



class Favorite(Base):
    """Favoris par utilisateur."""
    __tablename__ = "favorites"
    __table_args__ = (
        UniqueConstraint("user_id", "media_type", "media_id", name="uq_favorite_user_media"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    media_type: Mapped[MediaType] = mapped_column(Enum(MediaType), nullable=False)
    media_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="favorites")

    def __repr__(self) -> str:
        return f"<Favorite user={self.user_id} {self.media_type}:{self.media_id}>"


class UserList(Base):
    """Liste de lecture personnalisée (playlist)."""
    __tablename__ = "user_lists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="lists")
    items: Mapped[list["UserListItem"]] = relationship(
        back_populates="user_list", cascade="all, delete-orphan", order_by="UserListItem.position"
    )

    def __repr__(self) -> str:
        return f"<UserList id={self.id} name={self.name!r}>"


class UserListItem(Base):
    __tablename__ = "user_list_items"
    __table_args__ = (
        UniqueConstraint("list_id", "media_type", "media_id", name="uq_list_item"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    list_id: Mapped[int] = mapped_column(ForeignKey("user_lists.id", ondelete="CASCADE"), nullable=False)
    media_type: Mapped[MediaType] = mapped_column(Enum(MediaType), nullable=False)
    media_id: Mapped[int] = mapped_column(Integer, nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user_list: Mapped["UserList"] = relationship(back_populates="items")

    def __repr__(self) -> str:
        return f"<UserListItem list={self.list_id} {self.media_type}:{self.media_id}>"


class Provider(Base):
    __tablename__ = "providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[ProviderName] = mapped_column(Enum(ProviderName), unique=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    config: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    last_used: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<Provider {self.name} enabled={self.enabled}>"


class ScanHistory(Base):
    __tablename__ = "scan_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    root_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("media_roots.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    files_added: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_missing: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)  # running/completed/cancelled/error
    message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    root: Mapped[Optional["MediaRoot"]] = relationship(back_populates="scan_history")

    def __repr__(self) -> str:
        return f"<ScanHistory id={self.id} status={self.status}>"


class ApplicationSetting(Base):
    __tablename__ = "application_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<ApplicationSetting key={self.key!r}>"
