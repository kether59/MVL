"""Carte affiche pour la grille médias."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal, QSize, QUrl
from PySide6.QtGui import QFont, QPixmap, QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QSizePolicy

# Cache simple en mémoire pour les posters
_POSTER_CACHE: dict[str, QPixmap] = {}
_NAM: Optional[QNetworkAccessManager] = None


def _nam() -> QNetworkAccessManager:
    global _NAM
    if _NAM is None:
        _NAM = QNetworkAccessManager()
    return _NAM


class PosterCard(QFrame):
    """Carte cliquable : poster + titre + sous-titre."""

    clicked = Signal(str, int)  # kind: movie|series, id

    def __init__(
        self,
        kind: str,
        media_id: int,
        title: str,
        subtitle: str = "",
        poster_url: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self.media_id = media_id
        self.setFixedSize(160, 280)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(
            """
            PosterCard {
                background-color: #181818;
                border-radius: 6px;
                border: 1px solid #181818;
            }
            PosterCard:hover {
                border: 1px solid #e50914;
                background-color: #1f1f1f;
            }
            """
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.poster = QLabel()
        self.poster.setFixedSize(148, 210)
        self.poster.setAlignment(Qt.AlignCenter)
        self.poster.setStyleSheet("background-color: #1a1a1a; border-radius: 4px; color: #888;")
        self.poster.setText("🎬")
        self.poster.setFont(QFont("Segoe UI", 28))
        layout.addWidget(self.poster)

        self.title_lbl = QLabel(title)
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setFont(QFont("Segoe UI", 9, QFont.Bold))
        self.title_lbl.setStyleSheet("color: #eee;")
        self.title_lbl.setMaximumHeight(36)
        layout.addWidget(self.title_lbl)

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setStyleSheet("color: #999; font-size: 11px;")
        layout.addWidget(self.sub_lbl)

        if poster_url:
            self._load_poster(poster_url)

    def _load_poster(self, url: str) -> None:
        if url in _POSTER_CACHE:
            self.poster.setPixmap(
                _POSTER_CACHE[url].scaled(148, 210, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            )
            self.poster.setText("")
            return
        req = QNetworkRequest(QUrl(url))
        reply = _nam().get(req)
        reply.finished.connect(lambda: self._on_poster(reply, url))

    def _on_poster(self, reply: QNetworkReply, url: str) -> None:
        if reply.error() != QNetworkReply.NoError:
            reply.deleteLater()
            return
        data = reply.readAll()
        reply.deleteLater()
        pix = QPixmap()
        if pix.loadFromData(data):
            _POSTER_CACHE[url] = pix
            self.poster.setPixmap(
                pix.scaled(148, 210, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            )
            self.poster.setText("")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.kind, self.media_id)
        super().mousePressEvent(event)
