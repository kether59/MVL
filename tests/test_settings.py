"""Tests de la configuration."""

from pathlib import Path

from myvidlib.config import Settings, get_settings


def test_settings_defaults():
    s = Settings()
    assert s.app_name == "MyVidLib"
    assert s.database_filename == "myvidlib.db"
    assert ".mkv" in s.video_extensions
    assert s.server_port == 8765


def test_settings_paths():
    s = get_settings()
    assert isinstance(s.app_data_dir, Path)
    assert s.database_path.name == "myvidlib.db"
    assert s.cache_dir.name == "cache"


def test_ensure_directories(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    # Force re-création
    get_settings.cache_clear()
    s = Settings(app_data_dir=tmp_path / "MyVidLib")
    s.ensure_directories()
    assert s.app_data_dir.is_dir()
    assert s.cache_dir.is_dir()
    assert s.posters_dir.is_dir()
    get_settings.cache_clear()
