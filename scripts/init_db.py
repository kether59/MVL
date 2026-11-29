#!/usr/bin/env python3
"""Script d'initialisation de la base de données MyVidLib."""

from __future__ import annotations

import sys
from pathlib import Path

# Ajoute la racine du projet au path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from myvidlib.config import get_settings
from myvidlib.db.engine import init_db
from myvidlib.utils.logging import setup_logging, get_logger


def main() -> int:
    setup_logging()
    logger = get_logger("scripts.init_db")
    settings = get_settings()

    logger.info("Initialisation de la base : %s", settings.database_path)
    try:
        init_db()
        logger.info("Base de données initialisée avec succès")
        return 0
    except Exception as exc:
        logger.exception("Échec : %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
