"""Extraction d'informations techniques des fichiers multimédias."""

from .ffprobe import MediaInfo, extract_media_info

__all__ = ["MediaInfo", "extract_media_info"]
