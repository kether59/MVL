"""Helpers de session SQLAlchemy."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from myvidlib.db.engine import get_session_factory, session_scope

# Réexport pour commodité
__all__ = ["get_session", "session_scope"]


def get_session() -> Session:
    """Crée une nouvelle session (à fermer manuellement)."""
    return get_session_factory()()


# session_scope est déjà défini dans engine.py et réexporté
