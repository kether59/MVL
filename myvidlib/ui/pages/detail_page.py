"""Fiche détail intégrée avec gestion des saisons."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QFont, QPixmap, QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from myvidlib.core.services.seasons import SeasonService
from myvidlib.core.services.users import UserService
from myvidlib.core.services.comparator import EpisodeComparator
from myvidlib.core.services.cleanup import CleanupService
from myvidlib.db.engine import session_scope
from myvidlib.db.models import Episode, ExternalId, MediaType, Movie, ProviderName, Season, Series, SeriesType, WatchedStatus
from myvidlib.providers.tmdb import TMDBProvider
from myvidlib.ui.widgets.poster_card import _POSTER_CACHE
from myvidlib.utils.logging import get_logger

logger = get_logger("ui.detail")


class DetailPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.kind: Optional[str] = None
        self.media_id: Optional[int] = None
        self._source_url: Optional[str] = None
        self._episode_paths: dict[int, str] = {}
        self._movie_path: Optional[str] = None
        self._load_user_state()
        self._loading = False
        self._current_season_id: Optional[int] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)

        top_bar = QHBoxLayout()
        self.btn_back = QPushButton("← Retour")
        self.btn_back.clicked.connect(self.back_requested.emit)
        top_bar.addWidget(self.btn_back)
        top_bar.addStretch()
        root.addLayout(top_bar)

        header = QHBoxLayout()
        self.poster = QLabel("🎬")
        self.poster.setFixedSize(180, 270)
        self.poster.setAlignment(Qt.AlignCenter)
        self.poster.setStyleSheet("background:#1a1a1a; border-radius:6px; color:#888; font-size:40px;")
        header.addWidget(self.poster)

        info = QVBoxLayout()
        self.title_lbl = QLabel("")
        self.title_lbl.setFont(QFont("Segoe UI", 18, QFont.Bold))
        self.title_lbl.setWordWrap(True)
        info.addWidget(self.title_lbl)

        self.meta_lbl = QLabel("")
        self.meta_lbl.setStyleSheet("color:#aaa;")
        self.meta_lbl.setWordWrap(True)
        info.addWidget(self.meta_lbl)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Catégorie :"))
        self.type_combo = QComboBox()
        self.type_combo.addItem("Film", "movie")
        self.type_combo.addItem("Série", "tv")
        self.type_combo.addItem("Animé", "anime")
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        type_row.addWidget(self.type_combo)
        type_row.addStretch()
        info.addLayout(type_row)

        status_row = QHBoxLayout()
        status_row.addWidget(QLabel("Visionnage :"))
        self.status_combo = QComboBox()
        for key, label in [
            ("unwatched", "Non vu"),
            ("to_watch", "À voir"),
            ("in_progress", "À suivre"),
            ("watched", "Visionné"),
        ]:
            self.status_combo.addItem(label, key)
        self.status_combo.currentIndexChanged.connect(self._on_status_changed)
        status_row.addWidget(self.status_combo)
        self.btn_fav = QPushButton("☆ Favori")
        self.btn_fav.setCheckable(True)
        self.btn_fav.clicked.connect(self._on_fav_clicked)
        status_row.addWidget(self.btn_fav)
        status_row.addStretch()
        info.addLayout(status_row)

        self.synopsis = QTextEdit()
        self.synopsis.setReadOnly(True)
        self.synopsis.setMaximumHeight(120)
        info.addWidget(self.synopsis)

        btns = QHBoxLayout()
        self.btn_open = QPushButton("Ouvrir le fichier sélectionné")
        self.btn_open.clicked.connect(self._open_selected)
        self.btn_open.setEnabled(False)
        btns.addWidget(self.btn_open)
        self.btn_source = QPushButton("Voir la source")
        self.btn_source.clicked.connect(self._open_source)
        self.btn_source.setEnabled(False)
        btns.addWidget(self.btn_source)
        self.btn_poster = QPushButton("Chercher une affiche")
        self.btn_poster.clicked.connect(self._fetch_poster)
        btns.addWidget(self.btn_poster)
        self.btn_delete = QPushButton("Retirer de la bibliothèque")
        self.btn_delete.clicked.connect(self._delete_media)
        btns.addWidget(self.btn_delete)
        btns.addStretch()
        info.addLayout(btns)
        header.addLayout(info, stretch=1)
        root.addLayout(header)

        # Zone saisons (séries uniquement)
        self.seasons_panel = QWidget()
        seasons_layout = QVBoxLayout(self.seasons_panel)
        seasons_layout.setContentsMargins(0, 8, 0, 0)

        season_actions = QHBoxLayout()
        season_actions.addWidget(QLabel("Saisons"))
        self.btn_sync = QPushButton("Synchroniser saisons (TMDB/Animeka)")
        self.btn_sync.clicked.connect(self._sync_seasons)
        season_actions.addWidget(self.btn_sync)
        self.btn_add_season = QPushButton("Ajouter une saison")
        self.btn_add_season.clicked.connect(self._add_season)
        season_actions.addWidget(self.btn_add_season)
        self.btn_compare = QPushButton("Comparer épisodes")
        self.btn_compare.clicked.connect(self._compare_episodes)
        season_actions.addWidget(self.btn_compare)
        season_actions.addStretch()
        seasons_layout.addLayout(season_actions)

        splitter = QSplitter(Qt.Horizontal)

        left = QWidget()
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(0, 0, 0, 0)
        self.season_list = QListWidget()
        self.season_list.currentRowChanged.connect(self._on_season_selected)
        left_l.addWidget(self.season_list)
        splitter.addWidget(left)

        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(0, 0, 0, 0)
        self.season_info = QLabel("")
        self.season_info.setStyleSheet("color:#bbb;")
        right_l.addWidget(self.season_info)
        self.eps_table = QTableWidget(0, 4)
        self.eps_table.setHorizontalHeaderLabels(["Ép.", "Titre", "Fichier local", "Statut"])
        self.eps_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.eps_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.eps_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.eps_table.setSelectionMode(QTableWidget.SingleSelection)
        self.eps_table.setSortingEnabled(True)
        self.eps_table.doubleClicked.connect(self._open_selected)
        self.eps_table.itemSelectionChanged.connect(self._on_ep_selected)
        right_l.addWidget(self.eps_table)
        splitter.addWidget(right)
        splitter.setSizes([220, 700])
        seasons_layout.addWidget(splitter)
        root.addWidget(self.seasons_panel)

    # ------------------------------------------------------------------
    def load(self, kind: str, media_id: int) -> None:
        self.kind = kind
        self.media_id = media_id
        self._source_url = None
        self._episode_paths.clear()
        self._movie_path = None
        self._current_season_id = None
        self.btn_open.setEnabled(False)
        self.btn_source.setEnabled(False)
        self.season_list.clear()
        self.eps_table.setRowCount(0)
        self.poster.setText("🎬")
        self.poster.setPixmap(QPixmap())
        self.seasons_panel.setVisible(kind != "movie")

        self._loading = True
        with session_scope() as session:
            if kind == "movie":
                self.type_combo.blockSignals(True)
                self.type_combo.setCurrentIndex(0)
                self.type_combo.setEnabled(False)
                self.type_combo.blockSignals(False)
                m = session.get(Movie, media_id)
                if not m:
                    self._loading = False
                    return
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
                    self._movie_path = m.file.absolute_path
                    self.btn_open.setEnabled(True)
                self._load_source(session, MediaType.MOVIE, m.id, "movie")
            else:
                s = session.scalar(
                    select(Series)
                    .where(Series.id == media_id)
                    .options(selectinload(Series.seasons).selectinload(Season.episodes).selectinload(Episode.file))
                )
                if not s:
                    self._loading = False
                    return
                self.title_lbl.setText(s.title)
                parts = []
                if s.start_year:
                    parts.append(str(s.start_year))
                if s.rating:
                    parts.append(f"★ {s.rating:.1f}")
                parts.append(f"{s.total_episodes_owned} local / {s.total_episodes_ref or '?'} ref")
                parts.append(f"{len(s.seasons)} saison(s)")
                if s.genres:
                    parts.append(", ".join(s.genres[:5]))
                self.meta_lbl.setText(" · ".join(parts))
                self.synopsis.setPlainText(s.synopsis or "Pas de synopsis.")

                self.type_combo.blockSignals(True)
                self.type_combo.setEnabled(True)
                self.type_combo.setCurrentIndex(2 if s.series_type == SeriesType.ANIME else 1)
                self.type_combo.blockSignals(False)

                if s.poster_path:
                    self._set_poster(s.poster_path)

                self._populate_seasons(s)
                self._load_source(session, MediaType.SERIES, s.id, "tv")
        self._load_user_state()
        self._loading = False

    def _load_source(self, session, media_type, media_id, tmdb_kind: str) -> None:
        exts = session.scalars(
            select(ExternalId).where(
                ExternalId.media_type == media_type,
                ExternalId.media_id == media_id,
            )
        ).all()
        for ext in exts:
            if ext.url:
                self._source_url = ext.url
                self.btn_source.setEnabled(True)
                return
            if ext.provider == ProviderName.TMDB:
                self._source_url = f"https://www.themoviedb.org/{tmdb_kind}/{ext.external_id}"
                self.btn_source.setEnabled(True)
                return
            if ext.provider == ProviderName.ANIMEKA:
                self._source_url = f"https://www.animeka.com/animes/detail/{ext.external_id}.html"
                self.btn_source.setEnabled(True)
                return

    def _populate_seasons(self, series: Series) -> None:
        self.season_list.clear()
        seasons = sorted(series.seasons, key=lambda s: s.number)
        if not seasons:
            item = QListWidgetItem("Aucune saison\n(Synchroniser ou ajouter)")
            item.setData(Qt.UserRole, None)
            self.season_list.addItem(item)
            self.season_info.setText("Aucune saison en base.")
            return
        for season in seasons:
            owned = sum(1 for e in season.episodes if e.file_id)
            total = max(season.episode_count or 0, len(season.episodes))
            label = f"Saison {season.number}\n{owned}/{total} épisodes"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, season.id)
            self.season_list.addItem(item)
        self.season_list.setCurrentRow(0)

    def _on_season_selected(self, row: int) -> None:
        if row < 0 or self.kind == "movie" or self.media_id is None:
            return
        item = self.season_list.item(row)
        if not item:
            return
        season_id = item.data(Qt.UserRole)
        self._current_season_id = season_id
        self._load_episodes_for_season(season_id)

    def _load_episodes_for_season(self, season_id: Optional[int]) -> None:
        self.eps_table.setSortingEnabled(False)
        self.eps_table.setRowCount(0)
        self._episode_paths.clear()
        self.btn_open.setEnabled(False)
        if season_id is None:
            self.season_info.setText("")
            return

        with session_scope() as session:
            season = session.scalar(
                select(Season)
                .where(Season.id == season_id)
                .options(selectinload(Season.episodes).selectinload(Episode.file))
            )
            if not season:
                return
            owned = sum(1 for e in season.episodes if e.file_id)
            total = max(season.episode_count or 0, len(season.episodes))
            missing = max(0, total - owned)
            self.season_info.setText(
                f"{season.name or f'Saison {season.number}'} — "
                f"{owned} local · {total} ref · {missing} manquant(s)"
            )
            for e in sorted(season.episodes, key=lambda x: x.number):
                row = self.eps_table.rowCount()
                self.eps_table.insertRow(row)
                num_item = QTableWidgetItem()
                num_item.setData(Qt.DisplayRole, e.number)
                self.eps_table.setItem(row, 0, num_item)
                self.eps_table.setItem(row, 1, QTableWidgetItem(e.title or "—"))
                if e.file and e.file.absolute_path:
                    self._episode_paths[row] = e.file.absolute_path
                    local = e.file.filename[:55]
                    status = "✓ Local"
                else:
                    local = "—"
                    status = "Manquant"
                self.eps_table.setItem(row, 2, QTableWidgetItem(local))
                self.eps_table.setItem(row, 3, QTableWidgetItem(status))

            for row in range(self.eps_table.rowCount()):
                if row in self._episode_paths:
                    self.eps_table.selectRow(row)
                    self.btn_open.setEnabled(True)
                    break
        self.eps_table.setSortingEnabled(True)

    def _sync_seasons(self) -> None:
        if self.kind == "movie" or self.media_id is None:
            return
        with session_scope() as session:
            svc = SeasonService(session)
            result = svc.sync_from_provider(self.media_id)
        if result.get("ok"):
            QMessageBox.information(self, "Saisons", result.get("message", "OK"))
            self.load(self.kind, self.media_id)
        else:
            QMessageBox.warning(self, "Saisons", result.get("message", "Échec"))

    def _add_season(self) -> None:
        if self.kind == "movie" or self.media_id is None:
            return
        number, ok = QInputDialog.getInt(self, "Nouvelle saison", "Numéro de saison :", 1, 0, 99)
        if not ok:
            return
        name, ok2 = QInputDialog.getText(self, "Nouvelle saison", "Nom (optionnel) :", text=f"Saison {number}")
        if not ok2:
            return
        with session_scope() as session:
            svc = SeasonService(session)
            svc.add_season(self.media_id, number, name or None)
        self.load(self.kind, self.media_id)

    def _on_ep_selected(self) -> None:
        row = self.eps_table.currentRow()
        self.btn_open.setEnabled(row in self._episode_paths or bool(self._movie_path))

    def _open_selected(self) -> None:
        path = None
        if self.kind == "movie":
            path = self._movie_path
        else:
            row = self.eps_table.currentRow()
            path = self._episode_paths.get(row)
        if not path:
            QMessageBox.information(self, "Fichier", "Aucun fichier local pour cette sélection.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _open_source(self) -> None:
        if self._source_url:
            QDesktopServices.openUrl(QUrl(self._source_url))

    def _on_type_changed(self, _index: int = 0) -> None:
        if self._loading or self.kind == "movie" or self.media_id is None:
            return
        data = self.type_combo.currentData()
        new_type = SeriesType.ANIME if data == "anime" else SeriesType.TV
        with session_scope() as session:
            s = session.get(Series, self.media_id)
            if s and s.series_type != new_type:
                s.series_type = new_type
                session.commit()

    def _fetch_poster(self) -> None:
        if not self.media_id:
            return
        tmdb = TMDBProvider()
        if not tmdb.is_available():
            QMessageBox.warning(self, "TMDB", "Clé API TMDB requise (Paramètres).")
            return
        with session_scope() as session:
            title = year = None
            if self.kind == "movie":
                m = session.get(Movie, self.media_id)
                if not m:
                    return
                title, year = m.title, m.year
            else:
                s = session.get(Series, self.media_id)
                if not s:
                    return
                title, year = s.title, s.start_year
            results = tmdb.search_media(title, media_type="movie" if self.kind == "movie" else "tv")
            poster = None
            for r in results:
                if r.poster_url and (not year or not r.year or abs(r.year - year) <= 1):
                    poster = r.poster_url
                    break
            if not poster and results:
                poster = results[0].poster_url
            if not poster:
                QMessageBox.information(self, "Affiche", "Aucune affiche trouvée.")
                return
            if self.kind == "movie":
                m = session.get(Movie, self.media_id)
                if m:
                    m.poster_path = poster
            else:
                s = session.get(Series, self.media_id)
                if s:
                    s.poster_path = poster
            session.commit()
            self._set_poster(poster)


    def _current_user_id(self) -> int:
        with session_scope() as session:
            u = UserService(session).ensure_default_user()
            session.commit()
            return u.id

    def _load_user_state(self) -> None:
        if self.media_id is None or self.kind is None:
            return
        mtype = MediaType.MOVIE if self.kind == "movie" else MediaType.SERIES
        with session_scope() as session:
            svc = UserService(session)
            uid = svc.ensure_default_user().id
            status = svc.get_status(uid, mtype, self.media_id)
            fav = svc.is_favorite(uid, mtype, self.media_id)
            session.commit()
        self.status_combo.blockSignals(True)
        idx = self.status_combo.findData(status.value)
        if idx >= 0:
            self.status_combo.setCurrentIndex(idx)
        self.status_combo.blockSignals(False)
        self.btn_fav.setChecked(fav)
        self.btn_fav.setText("★ Favori" if fav else "☆ Favori")

    def _on_status_changed(self, _i: int = 0) -> None:
        if self._loading or self.media_id is None:
            return
        key = self.status_combo.currentData()
        mapping = {
            "unwatched": WatchedStatus.UNWATCHED,
            "to_watch": WatchedStatus.TO_WATCH,
            "in_progress": WatchedStatus.IN_PROGRESS,
            "watched": WatchedStatus.WATCHED,
        }
        mtype = MediaType.MOVIE if self.kind == "movie" else MediaType.SERIES
        with session_scope() as session:
            svc = UserService(session)
            uid = svc.ensure_default_user().id
            svc.set_status(uid, mtype, self.media_id, mapping.get(key, WatchedStatus.UNWATCHED))
            session.commit()

    def _on_fav_clicked(self) -> None:
        if self.media_id is None:
            return
        mtype = MediaType.MOVIE if self.kind == "movie" else MediaType.SERIES
        with session_scope() as session:
            svc = UserService(session)
            uid = svc.ensure_default_user().id
            on = svc.toggle_favorite(uid, mtype, self.media_id)
            session.commit()
        self.btn_fav.setChecked(on)
        self.btn_fav.setText("★ Favori" if on else "☆ Favori")


    def _compare_episodes(self) -> None:
        if self.kind == "movie" or self.media_id is None:
            return
        with session_scope() as session:
            result = EpisodeComparator(session).compare_series(self.media_id, fetch_remote=True)
        lines = [
            f"Comparaison — {result.title}",
            f"Source référence : {result.provider or 'local uniquement'}",
            "",
        ]
        for sc in result.seasons:
            lines.append(
                f"Saison {sc.season} : {sc.matched} OK · {sc.missing} manquant(s) · "
                f"{sc.extra_local} local seul · ref={sc.ref_count} local={sc.local_count}"
            )
            for row in sc.rows:
                if row.status == "matched":
                    continue
                mark = {"ref_only": "✗ manquant", "local_only": "+ local seul", "missing": "?"}.get(
                    row.status, row.status
                )
                title = row.title_ref or row.title_local or ""
                lines.append(f"  S{row.season:02d}E{row.number:02d} {mark}  {title}")
        text = "\n".join(lines)
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Comparateur d'épisodes")
        dlg.setText(text[:4000])
        dlg.setStandardButtons(QMessageBox.Ok)
        dlg.exec()


    def _delete_media(self) -> None:
        if self.media_id is None or self.kind is None:
            return
        reply = QMessageBox.question(
            self,
            "Retirer",
            "Retirer cette fiche de la bibliothèque ?\n"
            "Le fichier vidéo sur le disque n'est PAS supprimé.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        with session_scope() as session:
            svc = CleanupService(session)
            if self.kind == "movie":
                svc.delete_movie(self.media_id)
            else:
                svc.delete_series(self.media_id)
            session.commit()
        QMessageBox.information(self, "Bibliothèque", "Fiche retirée.")
        self.back_requested.emit()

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
