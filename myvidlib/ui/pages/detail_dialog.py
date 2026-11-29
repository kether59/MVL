"""Dialogue fiche détail film / série."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QFont, QPixmap, QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QHeaderView,
    QMessageBox,
)

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from myvidlib.db.engine import session_scope
from myvidlib.db.models import Episode, Movie, Season, Series
from myvidlib.ui.widgets.poster_card import _POSTER_CACHE


class DetailDialog(QDialog):
    def __init__(self, kind: str, media_id: int, parent=None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.media_id = media_id
        self.setWindowTitle("Fiche média")
        self.resize(780, 560)
        self._file_path: Optional[str] = None

        root = QVBoxLayout(self)
        top = QHBoxLayout()

        self.poster = QLabel("🎬")
        self.poster.setFixedSize(180, 270)
        self.poster.setAlignment(Qt.AlignCenter)
        self.poster.setStyleSheet("background:#1a1a1a; border-radius:6px; color:#888; font-size:40px;")
        top.addWidget(self.poster)

        info = QVBoxLayout()
        self.title_lbl = QLabel("")
        self.title_lbl.setFont(QFont("Segoe UI", 16, QFont.Bold))
        self.title_lbl.setWordWrap(True)
        info.addWidget(self.title_lbl)

        self.meta_lbl = QLabel("")
        self.meta_lbl.setStyleSheet("color:#aaa;")
        self.meta_lbl.setWordWrap(True)
        info.addWidget(self.meta_lbl)

        self.synopsis = QTextEdit()
        self.synopsis.setReadOnly(True)
        self.synopsis.setMaximumHeight(160)
        info.addWidget(self.synopsis)

        btns = QHBoxLayout()
        self.btn_open = QPushButton("Ouvrir le fichier")
        self.btn_open.clicked.connect(self._open_file)
        self.btn_open.setEnabled(False)
        btns.addWidget(self.btn_open)
        self.btn_tmdb = QPushButton("Voir sur TMDB / source")
        self.btn_tmdb.clicked.connect(self._open_source)
        self.btn_tmdb.setEnabled(False)
        btns.addWidget(self.btn_tmdb)
        btns.addStretch()
        info.addLayout(btns)
        top.addLayout(info, stretch=1)
        root.addLayout(top)

        self.eps_table = QTableWidget(0, 4)
        self.eps_table.setHorizontalHeaderLabels(["Saison", "Ép.", "Titre", "Fichier local"])
        self.eps_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.eps_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.eps_table.setVisible(False)
        root.addWidget(self.eps_table)

        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        box.accepted.connect(self.accept)
        root.addWidget(box)

        self._source_url: Optional[str] = None
        self._load()

    def _load(self) -> None:
        with session_scope() as session:
            if self.kind == "movie":
                m = session.get(Movie, self.media_id)
                if not m:
                    return
                self.setWindowTitle(m.title)
                self.title_lbl.setText(m.title)
                parts = []
                if m.year:
                    parts.append(str(m.year))
                if m.rating:
                    parts.append(f"★ {m.rating:.1f}")
                if m.duration:
                    parts.append(f"{int(m.duration // 60)} min")
                if m.genres:
                    parts.append(", ".join(m.genres[:5]))
                self.meta_lbl.setText(" · ".join(parts))
                self.synopsis.setPlainText(m.synopsis or "Pas de synopsis.")
                if m.poster_path:
                    self._set_poster(m.poster_path)
                if m.file and m.file.absolute_path:
                    self._file_path = m.file.absolute_path
                    self.btn_open.setEnabled(True)
                # external
                from myvidlib.db.models import ExternalId, MediaType, ProviderName
                exts = session.scalars(
                    select(ExternalId).where(
                        ExternalId.media_type == MediaType.MOVIE,
                        ExternalId.media_id == m.id,
                    )
                ).all()
                for ext in exts:
                    if ext.url:
                        self._source_url = ext.url
                        self.btn_tmdb.setEnabled(True)
                        break
                    if ext.provider == ProviderName.TMDB:
                        self._source_url = f"https://www.themoviedb.org/movie/{ext.external_id}"
                        self.btn_tmdb.setEnabled(True)
                        break
            else:
                s = session.scalar(
                    select(Series)
                    .where(Series.id == self.media_id)
                    .options(
                        selectinload(Series.seasons).selectinload(Season.episodes),
                        selectinload(Series.episodes),
                    )
                )
                if not s:
                    return
                self.setWindowTitle(s.title)
                self.title_lbl.setText(s.title)
                parts = []
                if s.start_year:
                    parts.append(str(s.start_year))
                if s.rating:
                    parts.append(f"★ {s.rating:.1f}")
                parts.append(f"{s.total_episodes_owned} local / {s.total_episodes_ref or '?'} ref")
                if s.genres:
                    parts.append(", ".join(s.genres[:5]))
                parts.append(s.series_type.value)
                self.meta_lbl.setText(" · ".join(parts))
                self.synopsis.setPlainText(s.synopsis or "Pas de synopsis.")
                if s.poster_path:
                    self._set_poster(s.poster_path)
                self.eps_table.setVisible(True)
                # episodes ordered
                eps = sorted(
                    s.episodes,
                    key=lambda e: (
                        e.season.number if e.season else 0,
                        e.number,
                    ),
                )
                for e in eps:
                    row = self.eps_table.rowCount()
                    self.eps_table.insertRow(row)
                    sn = e.season.number if e.season else "?"
                    self.eps_table.setItem(row, 0, QTableWidgetItem(str(sn)))
                    self.eps_table.setItem(row, 1, QTableWidgetItem(str(e.number)))
                    self.eps_table.setItem(row, 2, QTableWidgetItem(e.title or "—"))
                    local = "✓" if e.file_id else "—"
                    if e.file and e.file.filename:
                        local = e.file.filename[:40]
                        if not self._file_path:
                            self._file_path = e.file.absolute_path
                            self.btn_open.setEnabled(True)
                    self.eps_table.setItem(row, 3, QTableWidgetItem(local))

    def _set_poster(self, url: str) -> None:
        if url in _POSTER_CACHE:
            self.poster.setPixmap(
                _POSTER_CACHE[url].scaled(180, 270, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            )
            self.poster.setText("")
            return
        nam = QNetworkAccessManager(self)
        reply = nam.get(QNetworkRequest(QUrl(url)))
        reply.finished.connect(lambda: self._on_pix(reply, url, nam))

    def _on_pix(self, reply: QNetworkReply, url: str, nam) -> None:
        if reply.error() == QNetworkReply.NoError:
            data = reply.readAll()
            pix = QPixmap()
            if pix.loadFromData(data):
                _POSTER_CACHE[url] = pix
                self.poster.setPixmap(
                    pix.scaled(180, 270, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                )
                self.poster.setText("")
        reply.deleteLater()
        nam.deleteLater()

    def _open_file(self) -> None:
        if self._file_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._file_path))

    def _open_source(self) -> None:
        if self._source_url:
            QDesktopServices.openUrl(QUrl(self._source_url))
