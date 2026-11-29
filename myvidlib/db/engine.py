"""Moteur SQLAlchemy et initialisation de la base."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from myvidlib.config import get_settings
from myvidlib.utils.logging import get_logger

logger = get_logger("db.engine")

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


class Base(DeclarativeBase):
    """Classe de base déclarative pour tous les modèles."""
    pass


def get_engine() -> Engine:
    """Retourne le moteur SQLAlchemy (singleton)."""
    global _engine
    if _engine is None:
        settings = get_settings()
        db_url = f"sqlite:///{settings.database_path}"
        _engine = create_engine(
            db_url,
            echo=settings.sql_echo,
            connect_args={"check_same_thread": False},
            future=True,
        )

        # Active les foreign keys sous SQLite
        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        logger.info("Moteur SQLite initialisé : %s", settings.database_path)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Retourne la factory de sessions."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _SessionLocal


def init_db() -> None:
    """Crée toutes les tables si elles n'existent pas."""
    # Import des modèles pour qu'ils soient enregistrés sur Base.metadata
    from myvidlib.db import models  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    # Migrations légères SQLite (colonnes ajoutées après coup)
    try:
        with engine.connect() as conn:
            cols = [r[1] for r in conn.exec_driver_sql("PRAGMA table_info(watch_progress)").fetchall()]
            if cols and "status" not in cols:
                conn.exec_driver_sql(
                    "ALTER TABLE watch_progress ADD COLUMN status VARCHAR(32) DEFAULT 'unwatched'"
                )
                conn.commit()
                logger.info("Migration: colonne watch_progress.status ajoutée")
    except Exception as exc:
        logger.debug("Migration soft ignore: %s", exc)
    logger.info("Schéma de base de données initialisé")


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Context manager pour une session avec commit/rollback automatique."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
