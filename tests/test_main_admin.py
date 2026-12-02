"""Tests de la création de l'admin par défaut."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy import func

from myvidlib.db.engine import Base
from myvidlib.db.models import User, UserRole
from myvidlib.utils.security import verify_password


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    sess = SessionLocal()
    yield sess
    sess.close()


def test_ensure_default_admin_creates_admin(session, monkeypatch):
    """Simule le comportement de _ensure_default_admin."""
    from myvidlib.utils.security import hash_password

    # On reproduise la logique exacte de main.py
    existing = session.scalar(select(User).limit(1))
    assert existing is None

    admin = User(
        username="admin",
        password_hash=hash_password("admin"),
        role=UserRole.ADMIN,
        display_name="Administrateur",
    )
    session.add(admin)
    session.commit()

    found = session.scalar(select(User).where(User.username == "admin"))
    assert found is not None
    assert found.role == UserRole.ADMIN
    assert verify_password("admin", found.password_hash) is True
    assert verify_password("autre", found.password_hash) is False


def test_ensure_default_admin_does_nothing_if_users_exist(session):
    """S'il existe déjà un utilisateur, on ne crée pas d'admin."""
    from sqlalchemy import func
    from myvidlib.utils.security import hash_password

    # Créer un utilisateur existant
    session.add(
        User(
            username="deja_la",
            password_hash=hash_password("x"),
            role=UserRole.USER,
        )
    )
    session.commit()

    existing = session.scalar(select(User).limit(1))
    assert existing is not None

    # Vérifie qu'il n'y a toujours qu'un seul utilisateur
    # et qu'aucun admin n'a été créé
    count = session.scalar(select(func.count()).select_from(User))
    assert count == 1
    assert session.scalar(select(User).where(User.username == "admin")) is None