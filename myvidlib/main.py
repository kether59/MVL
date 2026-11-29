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

    with session_scope() as session:
        count = session.scalar(select(User).limit(1))
        if count is None:
            # Mot de passe par défaut : admin (à changer en production)
            # Hash simple pour V1 – sera remplacé par bcrypt en V5
            import hashlib
            password_hash = hashlib.sha256(b"admin").hexdigest()
            admin = User(
                username="admin",
                password_hash=password_hash,
                role=UserRole.ADMIN,
                display_name="Administrateur",
            )
            session.add(admin)
            logger = get_logger("main")
            logger.info("Utilisateur admin créé (username=admin, password=admin)")


if __name__ == "__main__":
    sys.exit(main())
