"""Tests du service utilisateurs."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from myvidlib.core.services.users import UserService, DEFAULT_USER
from myvidlib.db.engine import Base
from myvidlib.db.models import User, UserRole, MediaType, WatchedStatus
from myvidlib.utils.security import verify_password


@pytest.fixture
def session():
    """Session SQLite en mémoire."""
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)
    sess = SessionLocal()
    yield sess
    sess.close()


def test_ensure_default_user(session: Session):
    svc = UserService(session)
    user = svc.ensure_default_user()
    session.commit()

    assert user.username == DEFAULT_USER
    assert user.role == UserRole.ADMIN
    assert user.display_name == "Local"
    # Le hash doit être un vrai bcrypt
    assert user.password_hash.startswith("$2b$")


def test_ensure_default_user_idempotent(session: Session):
    """Appeler plusieurs fois ne crée qu'un seul utilisateur local."""
    svc = UserService(session)
    u1 = svc.ensure_default_user()
    session.flush()
    u2 = svc.ensure_default_user()
    session.commit()

    assert u1.id == u2.id
    users = session.scalars(select(User).where(User.username == DEFAULT_USER)).all()
    assert len(users) == 1


def test_create_user_with_password(session: Session):
    svc = UserService(session)
    user = svc.create_user(
        username="alice",
        display_name="Alice",
        password="s3cr3t!",
    )
    session.commit()

    assert user.username == "alice"
    assert user.display_name == "Alice"
    assert user.role == UserRole.USER
    assert verify_password("s3cr3t!", user.password_hash) is True
    assert verify_password("mauvais", user.password_hash) is False


def test_create_user_empty_password(session: Session):
    svc = UserService(session)
    user = svc.create_user(username="bob", password="")
    session.commit()

    assert verify_password("", user.password_hash) is True


def test_list_users(session: Session):
    svc = UserService(session)
    svc.ensure_default_user()
    svc.create_user("charlie")
    session.commit()

    users = svc.list_users()
    usernames = {u.username for u in users}
    assert DEFAULT_USER in usernames
    assert "charlie" in usernames