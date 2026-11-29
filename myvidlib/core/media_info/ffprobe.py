"""Extraction des métadonnées techniques via ffprobe."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from myvidlib.utils.logging import get_logger

logger = get_logger("core.media_info")


@dataclass
class MediaInfo:
    """Informations techniques d'un fichier vidéo."""

    duration: Optional[float] = None  # secondes
    width: Optional[int] = None
    height: Optional[int] = None
    video_codec: Optional[str] = None
    audio_codecs: list[str] = field(default_factory=list)
    subtitle_tracks: list[str] = field(default_factory=list)
    fps: Optional[float] = None
    size: int = 0
    format_name: Optional[str] = None
    bitrate: Optional[int] = None

    @property
    def resolution(self) -> Optional[str]:
        if self.width and self.height:
            return f"{self.width}x{self.height}"
        return None

    @property
    def audio_codecs_str(self) -> Optional[str]:
        if self.audio_codecs:
            return ",".join(self.audio_codecs)
        return None

    @property
    def subtitle_tracks_str(self) -> Optional[str]:
        if self.subtitle_tracks:
            return ",".join(self.subtitle_tracks)
        return None


def _find_ffprobe() -> Optional[str]:
    """Localise l'exécutable ffprobe."""
    return shutil.which("ffprobe")


def extract_media_info(file_path: Path | str, timeout: int = 30) -> MediaInfo:
    """
    Extrait les informations techniques d'un fichier vidéo via ffprobe.

    Si ffprobe n'est pas disponible ou échoue, retourne un MediaInfo partiel
    (uniquement la taille du fichier).
    """
    path = Path(file_path)
    info = MediaInfo()

    if not path.is_file():
        logger.warning("Fichier introuvable pour extraction : %s", path)
        return info

    try:
        info.size = path.stat().st_size
    except OSError as exc:
        logger.warning("Impossible de lire la taille de %s : %s", path, exc)
        return info

    ffprobe = _find_ffprobe()
    if not ffprobe:
        logger.debug("ffprobe non trouvé dans le PATH – extraction limitée")
        return info

    cmd = [
        ffprobe,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0:
            logger.warning(
                "ffprobe a échoué pour %s (code %s) : %s",
                path.name,
                result.returncode,
                result.stderr[:200] if result.stderr else "",
            )
            return info

        data: dict[str, Any] = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        logger.warning("ffprobe timeout pour %s", path.name)
        return info
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Erreur lors de l'extraction de %s : %s", path.name, exc)
        return info

    # Format global
    fmt = data.get("format") or {}
    if "duration" in fmt:
        try:
            info.duration = float(fmt["duration"])
        except (TypeError, ValueError):
            pass
    if "bit_rate" in fmt:
        try:
            info.bitrate = int(fmt["bit_rate"])
        except (TypeError, ValueError):
            pass
    info.format_name = fmt.get("format_name")

    # Streams
    for stream in data.get("streams") or []:
        codec_type = stream.get("codec_type")
        codec_name = stream.get("codec_name")

        if codec_type == "video" and info.video_codec is None:
            info.video_codec = codec_name
            if "width" in stream:
                try:
                    info.width = int(stream["width"])
                except (TypeError, ValueError):
                    pass
            if "height" in stream:
                try:
                    info.height = int(stream["height"])
                except (TypeError, ValueError):
                    pass
            # FPS
            avg_frame_rate = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
            if avg_frame_rate and "/" in str(avg_frame_rate):
                try:
                    num, den = avg_frame_rate.split("/")
                    if float(den) != 0:
                        info.fps = round(float(num) / float(den), 3)
                except (ValueError, ZeroDivisionError):
                    pass

        elif codec_type == "audio" and codec_name:
            if codec_name not in info.audio_codecs:
                info.audio_codecs.append(codec_name)

        elif codec_type == "subtitle":
            lang = stream.get("tags", {}).get("language") or stream.get("tags", {}).get("title") or "und"
            track = f"{codec_name or 'sub'}:{lang}"
            if track not in info.subtitle_tracks:
                info.subtitle_tracks.append(track)

    return info
