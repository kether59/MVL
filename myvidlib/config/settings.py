"""Configuration centralisée de MyVidLib.

Tous les chemins, noms d'application et paramètres par défaut sont définis ici.
Aucun nom codé en dur ailleurs dans le code.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_app_data_dir() -> Path:
    """Retourne le dossier de données utilisateur selon la plateforme."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "MyVidLib"
        return Path.home() / "AppData" / "Local" / "MyVidLib"
    # Linux / macOS (pour développement)
    return Path.home() / ".local" / "share" / "MyVidLib"


class Settings(BaseSettings):
    """Paramètres de l'application MyVidLib."""

    model_config = SettingsConfigDict(
        env_prefix="MYVIDLIB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Identité
    app_name: str = "MyVidLib"
    app_full_name: str = "MyVidLib — M.V.L. (My Video Library)"
    app_version: str = "0.7.0"
    organization: str = "MyVidLib"

    # Chemins
    app_data_dir: Path = Field(default_factory=_default_app_data_dir)
    database_filename: str = "myvidlib.db"
    config_filename: str = "config.toml"
    log_filename: str = "myvidlib.log"
    cache_dirname: str = "cache"
    posters_dirname: str = "posters"
    backdrops_dirname: str = "backdrops"
    thumbnails_dirname: str = "thumbnails"

    # Base de données
    sql_echo: bool = False

    # Scan
    video_extensions: list[str] = Field(
        default_factory=lambda: [
            ".avi", ".mp4", ".mkv", ".mpeg", ".mpg", ".mov",
            ".wmv", ".flv", ".m4v", ".ts", ".m2ts", ".webm", ".vob",
        ]
    )
    hash_chunk_size: int = 1024 * 1024  # 1 MiB pour le hash partiel
    scan_workers: int = 4

    # Serveur (préparé pour V5, désactivé par défaut)
    server_enabled: bool = False
    server_host: str = "127.0.0.1"
    server_port: int = 8765

    # Providers
    tmdb_api_key: str = ""
    tmdb_enabled: bool = False
    omdb_api_key: str = ""  # OMDb = données IMDb
    omdb_enabled: bool = False
    tvdb_api_key: str = ""  # TheTVDB API v4
    tvdb_enabled: bool = False
    animesama_enabled: bool = True
    auto_identify_min_score: float = 1.0  # 0.0–1.0 seuil identification auto
    purge_missing_files: bool = True  # retirer de la BDD les fichiers absents au scan
    web_server_enabled: bool = False
    web_server_host: str = "0.0.0.0"
    web_server_port: int = 8765
    animeka_enabled: bool = True   # Priorité animés francophones (V2)

    # Interface
    theme: str = "dark"
    language: str = "fr"

    # Logging
    log_level: str = "INFO"
    log_to_file: bool = True
    log_to_console: bool = True

    @property
    def database_path(self) -> Path:
        return self.app_data_dir / self.database_filename

    @property
    def config_path(self) -> Path:
        return self.app_data_dir / self.config_filename

    @property
    def log_path(self) -> Path:
        return self.app_data_dir / self.log_filename

    @property
    def cache_dir(self) -> Path:
        return self.app_data_dir / self.cache_dirname

    @property
    def posters_dir(self) -> Path:
        return self.cache_dir / self.posters_dirname

    @property
    def backdrops_dir(self) -> Path:
        return self.cache_dir / self.backdrops_dirname

    @property
    def thumbnails_dir(self) -> Path:
        return self.cache_dir / self.thumbnails_dirname

    def ensure_directories(self) -> None:
        """Crée tous les dossiers nécessaires s'ils n'existent pas."""
        for path in (
            self.app_data_dir,
            self.cache_dir,
            self.posters_dir,
            self.backdrops_dir,
            self.thumbnails_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def to_dict(self) -> dict[str, Any]:
        """Sérialisation simple pour affichage / debug."""
        return {
            "app_name": self.app_name,
            "app_version": self.app_version,
            "app_data_dir": str(self.app_data_dir),
            "database_path": str(self.database_path),
            "server_enabled": self.server_enabled,
            "server_port": self.server_port,
            "theme": self.theme,
            "log_level": self.log_level,
        }


@lru_cache
def get_settings() -> Settings:
    """Retourne l'instance unique des paramètres (singleton)."""
    settings = Settings()
    settings.ensure_directories()
    return settings
