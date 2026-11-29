"""Tests de la couche base de données."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from myvidlib.db.engine import Base
from myvidlib.db.models import MediaFile, MediaFileStatus, MediaRoot, User, UserRole


@pytest.fixture
def session():
    """Session SQLite en mémoire pour les tests."""
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    sess = SessionLocal()
    yield sess
    sess.close()


def test_create_user(session: Session):
    user = User(
        username="test",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    session.add(user)
    session.commit()

    found = session.scalar(select(User).where(User.username == "test"))
    assert found is not None
    assert found.role == UserRole.ADMIN


def test_create_media_root_and_file(session: Session):
    root = MediaRoot(path="/tmp/videos", label="Test")
    session.add(root)
    session.flush()

    mf = MediaFile(
        root_id=root.id,
        relative_path="film.mkv",
        absolute_path="/tmp/videos/film.mkv",
        filename="film.mkv",
        size=1024 * 1024,
        status=MediaFileStatus.PRESENT,
    )
    session.add(mf)
    session.commit()

    assert root.files[0].filename == "film.mkv"
    assert mf.root.path == "/tmp/videos"
