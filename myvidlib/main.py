"""Point d'entrée principal de MyVidLib."""

from __future__ import annotations

import sys

from myvidlib.config import get_settings
from myvidlib.db.engine import init_db
from myvidlib.utils.logging import get_logger, setup_logging


def main() -> int:
    """Lance l'application MyVidLib."""
    setup_logging()
    logger = get_logger("main")
    settings = get_settings()

    logger.info(
        "Démarrage de %s v%s",
        settings.app_full_name,
        settings.app_version,
    )
    logger.info("Dossier de données : %s", settings.app_data_dir)

    # Initialisation de la base
    try:
        init_db()
        logger.info("Base de données prête")
    except Exception as exc:
        logger.exception("Échec d'initialisation de la base : %s", exc)
        return 1

    # Création de l'utilisateur admin par défaut si nécessaire
    _ensure_default_admin()

    # Lancement de l'interface graphique
    try:
        from myvidlib.ui.main_window import run_app
        return run_app()
    except Exception as exc:
        logger.exception("Échec du lancement de l'interface : %s", exc)
        return 1


def _ensure_default_admin() -> None:
    """Crée un utilisateur admin par défaut s'il n'existe aucun utilisateur."""
    from sqlalchemy import select

    from myvidlib.db.engine import session_scope
    from myvidlib.db.models import User, UserRole
    from myvidlib.utils.security import hash_password
    from myvidlib.utils.logging import get_logger

    logger = get_logger("main")

    with session_scope() as session:
        # On regarde s'il existe déjà au moins un utilisateur
        existing = session.scalar(select(User).limit(1))
        if existing is not None:
            return

        # Création de l'admin initial
        # Note : on garde "admin" / "admin" pour le premier lancement,
        # mais maintenant avec un vrai bcrypt.
        admin = User(
            username="admin",
            password_hash=hash_password("admin"),
            role=UserRole.ADMIN,
            display_name="Administrateur",
        )
        session.add(admin)
        logger.info(
            "Utilisateur admin créé (username=admin, password=admin) — "
            "changez ce mot de passe dès que possible"
        )


if __name__ == "__main__":
    sys.exit(main())
