"""Configuration du logging centralisé."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from myvidlib.config import get_settings


def setup_logging() -> None:
    """Configure le logging pour l'application."""
    settings = get_settings()
    root_logger = logging.getLogger("myvidlib")
    root_logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))

    # Évite les handlers dupliqués
    if root_logger.handlers:
        return

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if settings.log_to_console:
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        root_logger.addHandler(console)

    if settings.log_to_file:
        log_path: Path = settings.log_path
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=5 * 1024 * 1024,  # 5 Mo
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    # Réduit le bruit des bibliothèques tierces
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Retourne un logger enfant de myvidlib."""
    if not name.startswith("myvidlib"):
        name = f"myvidlib.{name}"
    return logging.getLogger(name)
