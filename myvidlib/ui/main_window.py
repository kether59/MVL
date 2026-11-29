"""Fenêtre principale de MyVidLib (V1)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QAction, QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from myvidlib.config import get_settings
from myvidlib.core.services import IdentificationService, LibraryService
from myvidlib.db.engine import session_scope
from myvidlib.ui.pages import DetailPage, MediaGridPage, UsersPage
from myvidlib.utils.logging import get_logger

logger = get_logger("ui.main_window")


# ---------------------------------------------------------------------------
# Worker de scan multi-racines (pour ne pas bloquer l'UI)
# ---------------------------------------------------------------------------

class ScanWorker(QThread):
    """Scanne une ou plusieurs racines séquentiellement."""

    progress = Signal(int, int, str)  # current, total, message
    finished_ok = Signal(list)  # list[ScanResult]
    error = Signal(str)

    def __init__(self, root_ids: list[int], extract_info: bool = True) -> None:
        super().__init__()
        self.root_ids = root_ids
        self.extract_info = extract_info

    def run(self) -> None:
        results = []
        try:
            with session_scope() as session:
                service = LibraryService(session)
                for root_id in self.root_ids:
                    result = service.scan_root(
                        root_id,
                        progress_callback=lambda c, t, m: self.progress.emit(c, t, m),
                        extract_info=self.extract_info,
                    )
                    if result is not None:
                        results.append(result)
            self.finished_ok.emit(results)
        except Exception as exc:
            logger.exception("Erreur de scan")
            self.error.emit(str(exc))


class IdentifyAllWorker(QThread):
    """Identification batch des fichiers non associés."""

    progress = Signal(int, int, str)
    finished_ok = Signal(object)
    error = Signal(str)

    def __init__(self, min_score: float = 1.0) -> None:
        super().__init__()
        self.min_score = min_score

    def run(self) -> None:
        try:
            with session_scope() as session:
                svc = IdentificationService(session)
                stats = svc.identify_unmatched(
                    min_score=self.min_score,
                    progress_callback=lambda c, t, m: self.progress.emit(c, t, m),
                )
            self.finished_ok.emit(stats)
        except Exception as exc:
            logger.exception("Erreur identification batch")
            self.error.emit(str(exc))


# ---------------------------------------------------------------------------
# Fenêtre principale
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = get_settings()
        self._load_ui_settings()
        try:
            from myvidlib.core.services.users import UserService
            with session_scope() as _s:
                UserService(_s).ensure_default_user()
                _s.commit()
        except Exception:
            pass
        self.setWindowTitle(f"{self.settings.app_full_name} v{self.settings.app_version}")
        self.resize(1200, 750)
        self._scan_worker: ScanWorker | None = None
        self._identify_worker: IdentifyAllWorker | None = None

        self._apply_dark_theme()
        self._build_ui()
        self._load_roots()
        self._load_files()
        self._navigate(5, "Bibliothèque")

    # --- Thème sombre ------------------------------------------------------

    def _apply_dark_theme(self) -> None:
        palette = QPalette()
        palette.setColor(QPalette.Window, QColor(20, 20, 20))
        palette.setColor(QPalette.WindowText, QColor(220, 220, 220))
        palette.setColor(QPalette.Base, QColor(22, 22, 22))
        palette.setColor(QPalette.AlternateBase, QColor(40, 40, 40))
        palette.setColor(QPalette.Text, QColor(220, 220, 220))
        palette.setColor(QPalette.Button, QColor(30, 30, 30))
        palette.setColor(QPalette.ButtonText, QColor(220, 220, 220))
        palette.setColor(QPalette.Highlight, QColor(229, 9, 20))
        palette.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
        self.setPalette(palette)

    # --- Construction de l'UI ----------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = self._build_sidebar()
        main_layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        main_layout.addWidget(self.stack, stretch=1)

        # --- Page Accueil ---
        home = QWidget()
        hl = QVBoxLayout(home)
        hl.setContentsMargins(24, 24, 24, 24)
        ht = QLabel("MyVidLib — M.V.L.")
        ht.setFont(QFont("Segoe UI", 22, QFont.Bold))
        hl.addWidget(ht)
        self.home_stats = QLabel("Chargement…")
        self.home_stats.setStyleSheet("color:#bbb; font-size:14px;")
        hl.addWidget(self.home_stats)
        hl.addStretch()
        self.stack.addWidget(home)  # 0

        # --- Pages grilles ---
        self.page_movies = MediaGridPage("movies")
        self.page_movies.media_selected.connect(self._on_media_selected)
        self.stack.addWidget(self.page_movies)  # 1

        self.page_series = MediaGridPage("series")
        self.page_series.media_selected.connect(self._on_media_selected)
        self.stack.addWidget(self.page_series)  # 2

        self.page_anime = MediaGridPage("anime")
        self.page_anime.media_selected.connect(self._on_media_selected)
        self.stack.addWidget(self.page_anime)  # 3

        self.page_detail = DetailPage()
        self.page_detail.back_requested.connect(self._on_detail_back)
        self.stack.addWidget(self.page_detail)  # 4 detail

        library = QWidget()
        content_layout = QVBoxLayout(library)
        content_layout.setContentsMargins(16, 16, 16, 16)

        title = QLabel("Bibliothèque")
        title.setFont(QFont("Segoe UI", 18, QFont.Bold))
        content_layout.addWidget(title)

        actions = QHBoxLayout()
        self.btn_add_root = QPushButton("Ajouter un dossier")
        self.btn_add_root.clicked.connect(self._on_add_root)
        actions.addWidget(self.btn_add_root)

        self.btn_remove_root = QPushButton("Supprimer le dossier")
        self.btn_remove_root.clicked.connect(self._on_remove_root)
        actions.addWidget(self.btn_remove_root)

        self.btn_scan = QPushButton("Scanner la bibliothèque")
        self.btn_scan.clicked.connect(self._on_scan_all)
        actions.addWidget(self.btn_scan)

        self.btn_scan_selected = QPushButton("Scanner le dossier sélectionné")
        self.btn_scan_selected.clicked.connect(self._on_scan_selected)
        actions.addWidget(self.btn_scan_selected)

        self.btn_refresh = QPushButton("Actualiser")
        self.btn_refresh.clicked.connect(self._on_refresh)
        actions.addWidget(self.btn_refresh)

        self.btn_identify = QPushButton("Identifier le fichier")
        self.btn_identify.clicked.connect(self._on_identify_file)
        actions.addWidget(self.btn_identify)

        self.btn_identify_all = QPushButton("Identifier non-identifiés (auto)")
        self.btn_identify_all.clicked.connect(self._on_identify_all)
        actions.addWidget(self.btn_identify_all)

        self.btn_purge_orphans = QPushButton("Purger fiches sans fichier")
        self.btn_purge_orphans.clicked.connect(self._on_purge_orphans)
        actions.addWidget(self.btn_purge_orphans)

        self.btn_settings = QPushButton("Paramètres")
        self.btn_settings.clicked.connect(self._on_settings)
        actions.addWidget(self.btn_settings)

        actions.addStretch()
        content_layout.addLayout(actions)

        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        content_layout.addWidget(self.progress_bar)

        splitter = QSplitter(Qt.Horizontal)

        roots_frame = QFrame()
        roots_layout = QVBoxLayout(roots_frame)
        roots_layout.addWidget(QLabel("Dossiers sources"))
        self.roots_table = QTableWidget(0, 3)
        self.roots_table.setHorizontalHeaderLabels(["ID", "Chemin", "Dernier scan"])
        self.roots_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.roots_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.roots_table.setSelectionMode(QTableWidget.SingleSelection)
        self.roots_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.roots_table.setSortingEnabled(True)
        roots_layout.addWidget(self.roots_table)
        splitter.addWidget(roots_frame)

        files_frame = QFrame()
        files_layout = QVBoxLayout(files_frame)
        files_layout.addWidget(QLabel("Fichiers indexés"))
        self.files_table = QTableWidget(0, 9)
        self.files_table.setHorizontalHeaderLabels(
            ["ID", "Nom", "Identifié", "Emplacement", "Taille", "Durée", "Résolution", "Codec", "Statut"]
        )
        self.files_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.files_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.files_table.setColumnWidth(2, 260)
        self.files_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.files_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.files_table.setSortingEnabled(True)
        self.files_table.doubleClicked.connect(self._on_open_file)
        files_layout.addWidget(self.files_table)
        splitter.addWidget(files_frame)

        splitter.setSizes([350, 850])
        content_layout.addWidget(splitter)
        self.stack.addWidget(library)  # 5

        self.page_users = UsersPage()
        self.page_users.media_selected.connect(self._on_media_selected)
        self.stack.addWidget(self.page_users)  # 6


        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage("Prêt")
        self._build_menu()

    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setFixedWidth(200)
        sidebar.setStyleSheet("background-color: #0b0b0b;")
        layout = QVBoxLayout(sidebar)

        brand = QLabel("MyVidLib\nM.V.L.")
        brand.setFont(QFont("Segoe UI", 12, QFont.Bold))
        brand.setStyleSheet("color: #e50914; padding: 8px;")
        layout.addWidget(brand)

        self._nav_buttons: dict[str, QPushButton] = {}
        pages = [
            ("Accueil", 0),
            ("Films", 1),
            ("Séries", 2),
            ("Animés", 3),
            ("Bibliothèque", 5),
            ("Profils", 6),
            ("Paramètres", -1),
        ]
        for label, idx in pages:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setFlat(True)
            btn.setStyleSheet(
                "QPushButton { text-align: left; padding: 10px 16px; color: #ccc; border: none; }"
                "QPushButton:checked { background-color: #e50914; color: white; border-radius: 4px; }"
                "QPushButton:hover { background-color: #2a2a2a; }"
            )
            if label == "Paramètres":
                btn.clicked.connect(self._on_settings)
            else:
                btn.clicked.connect(lambda checked=False, i=idx, name=label: self._navigate(i, name))
            layout.addWidget(btn)
            self._nav_buttons[label] = btn

        layout.addStretch()
        ver = QLabel(f"v{self.settings.app_version}")
        ver.setStyleSheet("color:#666; padding:8px;")
        layout.addWidget(ver)
        return sidebar

    def _build_menu(self) -> None:
        menubar = self.menuBar()
        file_menu = menubar.addMenu("Fichier")
        act_refresh = QAction("Actualiser", self)
        act_refresh.triggered.connect(self._on_refresh)
        file_menu.addAction(act_refresh)
        file_menu.addSeparator()
        act_quit = QAction("Quitter", self)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        help_menu = menubar.addMenu("Aide")
        act_about = QAction("À propos", self)
        act_about.triggered.connect(self._on_about)
        help_menu.addAction(act_about)

    def _load_ui_settings(self) -> None:
        try:
            import json
            path = self.settings.app_data_dir / "ui_settings.json"
            if path.is_file():
                cfg = json.loads(path.read_text(encoding="utf-8"))
                for k, v in cfg.items():
                    object.__setattr__(self.settings, k, v)
            if getattr(self.settings, "web_server_enabled", False):
                from myvidlib.server.webapp import start_web_server
                start_web_server(port=int(getattr(self.settings, "web_server_port", 8765)))
        except Exception:
            pass

    def _navigate(self, index: int, name: str) -> None:
        self.stack.setCurrentIndex(index)
        for label, btn in self._nav_buttons.items():
            btn.setChecked(label == name)
        if index == 0:
            self._refresh_home()
        elif index == 1:
            self.page_movies.refresh()
        elif index == 2:
            self.page_series.refresh()
        elif index == 3:
            self.page_anime.refresh()
        elif index == 5:
            self._load_roots()
            self._load_files()
        elif index == 6:
            self.page_users.refresh()
        self.status.showMessage(name)

    def _refresh_home(self) -> None:
        from myvidlib.core.services.users import UserService
        from myvidlib.db.models import MediaFile, Movie, Series, Favorite, MediaType
        from sqlalchemy import func, select
        with session_scope() as session:
            n_files = session.scalar(select(func.count()).select_from(MediaFile)) or 0
            n_movies = session.scalar(select(func.count()).select_from(Movie)) or 0
            n_series = session.scalar(select(func.count()).select_from(Series)) or 0
            svc = UserService(session)
            user = svc.ensure_default_user()
            session.commit()
            n_fav = session.scalar(
                select(func.count()).select_from(Favorite).where(Favorite.user_id == user.id)
            ) or 0
            fav_titles = []
            for fav in svc.list_favorites(user.id)[:8]:
                if fav.media_type == MediaType.MOVIE:
                    m = session.get(Movie, fav.media_id)
                    if m:
                        fav_titles.append(f"★ {m.title}")
                else:
                    s = session.get(Series, fav.media_id)
                    if s:
                        fav_titles.append(f"★ {s.title}")
        fav_block = "\n".join(fav_titles) if fav_titles else "(aucun favori)"
        self.home_stats.setText(
            f"MyVidLib v{self.settings.app_version}\n\n"
            f"{n_files} fichiers · {n_movies} films · {n_series} séries/animés\n"
            f"{n_fav} favori(s) (profil {user.display_name or user.username})\n\n"
            f"Favoris récents :\n{fav_block}\n\n"
            "Bibliothèque → scan / identification\n"
            "Profils → multi-utilisateurs & listes\n"
            "Serveur web → lecture LAN"
        )

    def _on_media_selected(self, kind: str, media_id: int) -> None:
        self._detail_return_index = self.stack.currentIndex()
        self.page_detail.load(kind, media_id)
        self.stack.setCurrentWidget(self.page_detail)
        for label, btn in self._nav_buttons.items():
            btn.setChecked(False)
        self.status.showMessage("Fiche détail")

    def _on_detail_back(self) -> None:
        idx = getattr(self, "_detail_return_index", 1)
        names = {0: "Accueil", 1: "Films", 2: "Séries", 3: "Animés", 5: "Bibliothèque"}
        self._navigate(idx, names.get(idx, "Films"))

    def _load_roots(self) -> None:
        self.roots_table.setRowCount(0)
        with session_scope() as session:
            service = LibraryService(session)
            roots = service.list_roots()
            for root in roots:
                row = self.roots_table.rowCount()
                self.roots_table.insertRow(row)
                self.roots_table.setItem(row, 0, QTableWidgetItem(str(root.id)))
                self.roots_table.setItem(row, 1, QTableWidgetItem(root.path))
                last = root.last_scan.strftime("%Y-%m-%d %H:%M") if root.last_scan else "—"
                self.roots_table.setItem(row, 2, QTableWidgetItem(last))
        self.status.showMessage(f"{self.roots_table.rowCount()} dossier(s) source(s)")

    def _load_files(self) -> None:
        self.files_table.setSortingEnabled(False)
        self.files_table.setRowCount(0)
        with session_scope() as session:
            service = LibraryService(session)
            files = service.list_files(limit=1000)
            from myvidlib.db.models import Episode, Movie
            from sqlalchemy import select
            for mf in files:
                row = self.files_table.rowCount()
                self.files_table.insertRow(row)
                self.files_table.setItem(row, 0, QTableWidgetItem(str(mf.id)))
                self.files_table.setItem(row, 1, QTableWidgetItem(mf.filename))
                # Statut identification (colonne visible)
                identified = "—"
                movie = session.scalar(select(Movie).where(Movie.file_id == mf.id))
                if movie:
                    identified = f"🎬 {movie.title}"
                else:
                    ep = session.scalar(select(Episode).where(Episode.file_id == mf.id))
                    if ep and ep.series:
                        sn = ep.season.number if ep.season else "?"
                        identified = f"📺 {ep.series.title} S{sn}E{ep.number}"
                    elif ep:
                        identified = f"📺 E{ep.number}"
                self.files_table.setItem(row, 2, QTableWidgetItem(identified))
                loc = mf.absolute_path
                # raccourci affichage parent
                try:
                    from pathlib import Path as _P
                    loc_disp = str(_P(loc).parent)
                except Exception:
                    loc_disp = loc
                self.files_table.setItem(row, 3, QTableWidgetItem(loc_disp))
                size_str = self._format_size(mf.size)
                self.files_table.setItem(row, 4, QTableWidgetItem(size_str))
                duration_str = self._format_duration(mf.duration)
                self.files_table.setItem(row, 5, QTableWidgetItem(duration_str))
                res = f"{mf.width}x{mf.height}" if mf.width and mf.height else "—"
                self.files_table.setItem(row, 6, QTableWidgetItem(res))
                self.files_table.setItem(row, 7, QTableWidgetItem(mf.video_codec or "—"))
                status = getattr(mf.status, "value", str(mf.status))
                self.files_table.setItem(row, 8, QTableWidgetItem(status))
        count = self.files_table.rowCount()
        self.files_table.setSortingEnabled(True)
        self.status.showMessage(f"{count} fichier(s) indexé(s)")

    def _on_refresh(self) -> None:
        self._load_roots()
        self._load_files()
        self._navigate(5, "Bibliothèque")

    # --- Actions -----------------------------------------------------------

    def _on_add_root(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choisir un dossier source")
        if not path:
            return
        with session_scope() as session:
            service = LibraryService(session)
            root = service.add_root(path)
            QMessageBox.information(
                self,
                "Dossier ajouté",
                f"Le dossier a été ajouté :\n{root.path}\n\n"
                "Vous pouvez maintenant le scanner (bouton « Scanner le dossier sélectionné » "
                "ou « Scanner la bibliothèque » pour tous).",
            )
        self._load_roots()

    def _on_remove_root(self) -> None:
        row = self.roots_table.currentRow()
        if row < 0:
            QMessageBox.information(
                self,
                "Aucune sélection",
                "Sélectionnez d’abord un dossier dans la liste de gauche.",
            )
            return

        id_item = self.roots_table.item(row, 0)
        path_item = self.roots_table.item(row, 1)
        if not id_item or not path_item:
            return

        root_id = int(id_item.text())
        path = path_item.text()

        reply = QMessageBox.question(
            self,
            "Confirmer la suppression",
            f"Supprimer le dossier source suivant de la bibliothèque ?\n\n"
            f"{path}\n\n"
            "Les fichiers vidéo sur le disque ne seront PAS effacés.\n"
            "Seules les entrées dans la base de données seront retirées.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        with session_scope() as session:
            service = LibraryService(session)
            ok = service.remove_root(root_id)
            if ok:
                QMessageBox.information(self, "Dossier supprimé", f"Le dossier a été retiré :\n{path}")
            else:
                QMessageBox.warning(self, "Erreur", "Impossible de supprimer ce dossier.")

        self._load_roots()
        self._load_files()
        self._navigate(5, "Bibliothèque")

    def _get_selected_root_id(self) -> int | None:
        row = self.roots_table.currentRow()
        if row < 0:
            return None
        id_item = self.roots_table.item(row, 0)
        if not id_item:
            return None
        return int(id_item.text())

    def _start_scan(self, root_ids: list[int]) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            QMessageBox.warning(self, "Scan en cours", "Un scan est déjà en cours.")
            return
        if not root_ids:
            QMessageBox.information(
                self,
                "Aucun dossier",
                "Ajoutez d’abord un dossier source avant de scanner.",
            )
            return

        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.btn_scan.setEnabled(False)
        self.btn_scan_selected.setEnabled(False)
        self.btn_remove_root.setEnabled(False)
        self.status.showMessage("Scan en cours…")

        self._scan_worker = ScanWorker(root_ids, extract_info=True)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.finished_ok.connect(self._on_scan_finished)
        self._scan_worker.error.connect(self._on_scan_error)
        self._scan_worker.start()

    def _on_scan_all(self) -> None:
        with session_scope() as session:
            service = LibraryService(session)
            roots = service.list_roots(enabled_only=True)
            root_ids = [r.id for r in roots]
        self._start_scan(root_ids)

    def _on_scan_selected(self) -> None:
        root_id = self._get_selected_root_id()
        if root_id is None:
            QMessageBox.information(
                self,
                "Aucune sélection",
                "Sélectionnez d’abord un dossier dans la liste de gauche.",
            )
            return
        self._start_scan([root_id])

    def _on_scan_progress(self, current: int, total: int, message: str) -> None:
        if total > 0:
            self.progress_bar.setMaximum(total)
            self.progress_bar.setValue(current)
            self.progress_bar.setFormat(f"{current}/{total} – {message}")
        self.status.showMessage(f"Scan : {message}")

    def _on_scan_finished(self, results: list) -> None:
        self.progress_bar.setVisible(False)
        self.btn_scan.setEnabled(True)
        self.btn_scan_selected.setEnabled(True)
        self.btn_remove_root.setEnabled(True)

        if not results:
            self.status.showMessage("Scan terminé (aucun résultat)")
            return

        total_added = sum(r.files_added for r in results)
        total_updated = sum(r.files_updated for r in results)
        total_missing = sum(r.files_missing for r in results)
        total_duration = sum(r.duration_seconds for r in results)
        errors = [e for r in results for e in r.errors]

        msg = (
            f"Scan terminé ({len(results)} dossier(s)) en {total_duration:.1f}s\n\n"
            f"Ajoutés : {total_added}\n"
            f"Mis à jour : {total_updated}\n"
            f"Manquants : {total_missing}"
        )
        if errors:
            msg += f"\n\nErreurs : {len(errors)}"

        QMessageBox.information(self, "Scan terminé", msg)
        self._load_roots()
        self._load_files()
        self._navigate(5, "Bibliothèque")
        self.status.showMessage("Scan terminé")

    def _on_scan_error(self, message: str) -> None:
        self.progress_bar.setVisible(False)
        self.btn_scan.setEnabled(True)
        self.btn_scan_selected.setEnabled(True)
        self.btn_remove_root.setEnabled(True)
        QMessageBox.critical(self, "Erreur de scan", message)
        self.status.showMessage("Erreur de scan")

    def _on_open_file(self) -> None:
        row = self.files_table.currentRow()
        if row < 0:
            return
        file_id_item = self.files_table.item(row, 0)
        if not file_id_item:
            return
        file_id = int(file_id_item.text())

        with session_scope() as session:
            service = LibraryService(session)
            mf = service.get_file(file_id)
            if mf is None or not Path(mf.absolute_path).is_file():
                QMessageBox.warning(
                    self,
                    "Fichier introuvable",
                    "Le fichier n’existe plus sur le disque.",
                )
                return
            path = mf.absolute_path

        try:
            if sys.platform == "win32":
                subprocess.Popen(["start", "", path], shell=True)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
            self.status.showMessage(f"Ouverture de {Path(path).name}")
        except Exception as exc:
            QMessageBox.critical(self, "Erreur", f"Impossible d’ouvrir le fichier :\n{exc}")

    def _on_about(self) -> None:
        QMessageBox.about(
            self,
            "À propos de MyVidLib",
            f"<h2>{self.settings.app_full_name}</h2>"
            f"<p>Version {self.settings.app_version}</p>"
            "<p>Gestionnaire personnel de bibliothèque multimédia.</p>"
            "<p>Les fichiers vidéo ne sont jamais déplacés ni supprimés.</p>",
        )

    # --- Helpers -----------------------------------------------------------

    @staticmethod
    def _format_size(size: int) -> str:
        if size < 1024:
            return f"{size} o"
        if size < 1024 ** 2:
            return f"{size / 1024:.1f} Ko"
        if size < 1024 ** 3:
            return f"{size / 1024 ** 2:.1f} Mo"
        return f"{size / 1024 ** 3:.2f} Go"

    @staticmethod
    def _format_duration(seconds: float | None) -> str:
        if seconds is None:
            return "—"
        m, s = divmod(int(seconds), 60)
        h, m = divmod(m, 60)
        if h:
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m}:{s:02d}"



    def _on_identify_file(self) -> None:
        row = self.files_table.currentRow()
        if row < 0:
            QMessageBox.information(
                self,
                "Aucune sélection",
                "Sélectionnez un fichier dans la liste de droite.",
            )
            return
        id_item = self.files_table.item(row, 0)
        if not id_item:
            return
        file_id = int(id_item.text())
        self.status.showMessage("Identification en cours…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            with session_scope() as session:
                svc = IdentificationService(session)
                result = svc.identify_file(file_id, auto_apply=False)
        finally:
            QApplication.restoreOverrideCursor()

        dlg = IdentifyDialog(result, self)
        code = dlg.exec()
        if code != QDialog.Accepted:
            self.status.showMessage("Prêt")
            return

        # Lien manuel ?
        if dlg.manual_url:
            with session_scope() as session:
                svc = IdentificationService(session)
                r2 = svc.identify_from_url(file_id, dlg.manual_url)
            if r2.applied:
                QMessageBox.information(self, "Identifié", r2.message + f"\n{r2.auto_selected.result.title if r2.auto_selected else ''}")
                self._load_files()
            else:
                QMessageBox.warning(self, "Échec", r2.message)
            self.status.showMessage("Prêt")
            return

        if dlg.selected_candidate is not None:
            candidate = dlg.selected_candidate
            with session_scope() as session:
                from myvidlib.db.models import MediaFile
                svc = IdentificationService(session)
                mf = session.get(MediaFile, file_id)
                if mf is None:
                    return
                ok = svc.apply_match(mf, candidate, result.parsed)
            if ok:
                QMessageBox.information(
                    self,
                    "Identifié",
                    f"Fichier associé à :\n{candidate.result.title}\n({candidate.provider} / {candidate.result.external_id})",
                )
                self._load_files()
            else:
                QMessageBox.warning(self, "Erreur", "Impossible d'associer le fichier.")
        self.status.showMessage("Prêt")

    def _on_identify_all(self) -> None:
        if self._identify_worker and self._identify_worker.isRunning():
            QMessageBox.warning(self, "En cours", "Une identification batch est déjà en cours.")
            return
        reply = QMessageBox.question(
            self,
            "Identification automatique",
            "Identifier tous les fichiers non encore associés ?\n\n"
            "Seules les correspondances avec un score ≥ 1.0 seront appliquées automatiquement.\n"
            "Les autres resteront à valider manuellement.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return

        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.btn_identify_all.setEnabled(False)
        self.btn_identify.setEnabled(False)
        self.status.showMessage("Identification automatique…")

        score = float(getattr(self.settings, 'auto_identify_min_score', 1.0) or 1.0)
        self._identify_worker = IdentifyAllWorker(min_score=score)
        self._identify_worker.progress.connect(self._on_scan_progress)
        self._identify_worker.finished_ok.connect(self._on_identify_all_finished)
        self._identify_worker.error.connect(self._on_identify_all_error)
        self._identify_worker.start()

    def _on_identify_all_finished(self, stats: dict) -> None:
        self.progress_bar.setVisible(False)
        self.btn_identify_all.setEnabled(True)
        self.btn_identify.setEnabled(True)
        msg = (
            f"Fichiers traités : {stats.get('total', 0)}\n"
            f"Identifiés auto (score ≥ 1.0) : {stats.get('auto_applied', 0)}\n"
            f"À revoir manuellement : {stats.get('needs_review', 0)}\n"
            f"Sans correspondance : {stats.get('no_match', 0)}\n"
            f"Erreurs : {stats.get('errors', 0)}"
        )
        applied = stats.get("applied") or []
        if applied:
            msg += "\n\nExemples :"
            for a in applied[:8]:
                msg += f"\n• {a['file'][:40]} → {a['title']} ({a['provider']})"
        QMessageBox.information(self, "Identification terminée", msg)
        self._load_files()
        self.status.showMessage(
            f"Auto-ID : {stats.get('auto_applied', 0)} / {stats.get('total', 0)}"
        )

    def _on_identify_all_error(self, message: str) -> None:
        self.progress_bar.setVisible(False)
        self.btn_identify_all.setEnabled(True)
        self.btn_identify.setEnabled(True)
        QMessageBox.critical(self, "Erreur", message)
        self.status.showMessage("Erreur identification batch")

    def _on_purge_orphans(self) -> None:
        reply = QMessageBox.question(
            self,
            "Purge",
            "Supprimer les fiches films sans aucun fichier lié ?\n"
            "Les fichiers sur le disque ne sont pas touchés.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        from myvidlib.core.services.cleanup import CleanupService
        with session_scope() as session:
            n = CleanupService(session).purge_orphan_movies()
            session.commit()
        QMessageBox.information(self, "Purge", f"{n} fiche(s) orpheline(s) retirée(s).")
        self.page_movies.refresh()
        self.status.showMessage(f"Purge : {n} orphelin(s)")

    def _on_settings(self) -> None:

        dlg = SettingsDialog(self)
        dlg.exec()


class IdentifyDialog(QDialog):
    """Dialogue de choix d'une correspondance métadonnées + lien manuel."""

    def __init__(self, result, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Identifier le média")
        self.resize(750, 520)
        self.selected_candidate = None
        self.manual_url = None
        self._result = result

        layout = QVBoxLayout(self)
        info = QLabel(
            f"<b>{result.filename}</b><br/>"
            f"Titre détecté : <b>{result.parsed.title or '—'}</b> "
            f"| S{result.parsed.season or '—'}E{result.parsed.episode or '—'} "
            f"| année {result.parsed.year or '—'}<br/>"
            f"<i>{result.message}</i>"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Provider", "Titre", "Année", "Score", "ID externe"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        for c in result.candidates:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(c.provider))
            self.table.setItem(row, 1, QTableWidgetItem(c.result.title))
            self.table.setItem(row, 2, QTableWidgetItem(str(c.result.year or "—")))
            self.table.setItem(row, 3, QTableWidgetItem(f"{c.score:.2f}"))
            self.table.setItem(row, 4, QTableWidgetItem(c.result.external_id))
        if result.candidates:
            self.table.selectRow(0)
        layout.addWidget(self.table)

        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(100)
        layout.addWidget(self.detail)
        self.table.itemSelectionChanged.connect(self._update_detail)
        self._update_detail()

        # Lien manuel
        layout.addWidget(QLabel("Ou colle un lien direct TMDB / Animeka :"))
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(
            "https://www.themoviedb.org/movie/49051-the-hobbit-an-unexpected-journey"
        )
        layout.addWidget(self.url_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _update_detail(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._result.candidates):
            self.detail.clear()
            return
        c = self._result.candidates[row]
        overview = c.result.overview or ""
        self.detail.setPlainText(
            f"{c.result.title}\n"
            f"Provider : {c.provider} | ID : {c.result.external_id}\n"
            f"{overview[:400]}"
        )

    def _accept(self) -> None:
        url = self.url_edit.text().strip()
        if url:
            self.manual_url = url
            self.selected_candidate = None
            self.accept()
            return
        row = self.table.currentRow()
        if row < 0 or row >= len(self._result.candidates):
            if not self._result.candidates:
                QMessageBox.warning(
                    self,
                    "Sélection",
                    "Aucune proposition auto.\nColle un lien TMDB ou Animeka dans le champ ci-dessous.",
                )
            else:
                QMessageBox.warning(self, "Sélection", "Choisissez une proposition ou collez un lien.")
            return
        self.selected_candidate = self._result.candidates[row]
        self.manual_url = None
        self.accept()



class SettingsDialog(QDialog):
    """Paramètres minimaux : clé TMDB."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Paramètres MyVidLib")
        self.resize(480, 200)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        settings = get_settings()
        self.tmdb_key = QLineEdit(settings.tmdb_api_key or "")
        self.tmdb_key.setEchoMode(QLineEdit.Password)
        self.tmdb_key.setPlaceholderText("Clé API TMDB (v3)")
        form.addRow("Clé API TMDB :", self.tmdb_key)

        # clé persistée OMDb
        omdb_val = settings.omdb_api_key or ""
        if not omdb_val:
            kf = settings.app_data_dir / ".omdb_key"
            if kf.is_file():
                try:
                    omdb_val = kf.read_text(encoding="utf-8").strip()
                except Exception:
                    pass
        self.omdb_key = QLineEdit(omdb_val)
        self.omdb_key.setEchoMode(QLineEdit.Password)
        self.omdb_key.setPlaceholderText("Clé API OMDb (IMDb)")
        form.addRow("Clé API OMDb (IMDb) :", self.omdb_key)

        tvdb_val = getattr(settings, "tvdb_api_key", "") or ""
        if not tvdb_val:
            kf = settings.app_data_dir / ".tvdb_key"
            if kf.is_file():
                try:
                    tvdb_val = kf.read_text(encoding="utf-8").strip()
                except Exception:
                    pass
        self.tvdb_key = QLineEdit(tvdb_val)
        self.tvdb_key.setEchoMode(QLineEdit.Password)
        self.tvdb_key.setPlaceholderText("Clé API TheTVDB v4")
        form.addRow("Clé API TheTVDB :", self.tvdb_key)

        self.auto_score = QLineEdit(str(getattr(settings, "auto_identify_min_score", 1.0)))
        self.auto_score.setPlaceholderText("1.0 = strict, 0.75 = plus permissif")
        form.addRow("Seuil confiance auto (0–1) :", self.auto_score)

        from PySide6.QtWidgets import QCheckBox
        self.purge_missing = QCheckBox("Retirer de la bibliothèque les fichiers absents au scan")
        self.purge_missing.setChecked(bool(getattr(settings, "purge_missing_files", True)))
        form.addRow(self.purge_missing)

        self.web_enable = QCheckBox("Activer le serveur web réseau local")
        self.web_enable.setChecked(bool(getattr(settings, "web_server_enabled", False)))
        form.addRow(self.web_enable)
        self.web_port = QLineEdit(str(getattr(settings, "web_server_port", 8765)))
        form.addRow("Port serveur web :", self.web_port)

        help_lbl = QLabel(
            '<a href="https://www.themoviedb.org/settings/api">TMDB</a> · '
            '<a href="https://www.omdbapi.com/apikey.aspx">OMDb / IMDb</a> · <a href="https://thetvdb.com/api-information">TheTVDB</a><br/>'
            "Animeka ne nécessite pas de clé."
        )
        help_lbl.setOpenExternalLinks(True)
        form.addRow(help_lbl)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self) -> None:
        key = self.tmdb_key.text().strip()
        omdb = self.omdb_key.text().strip()
        settings = get_settings()
        object.__setattr__(settings, "tmdb_api_key", key)
        object.__setattr__(settings, "tmdb_enabled", bool(key))
        object.__setattr__(settings, "omdb_api_key", omdb)
        object.__setattr__(settings, "omdb_enabled", bool(omdb))
        tvdb = self.tvdb_key.text().strip()
        object.__setattr__(settings, "tvdb_api_key", tvdb)
        object.__setattr__(settings, "tvdb_enabled", bool(tvdb))
        try:
            score = float(self.auto_score.text().strip().replace(",", "."))
            score = max(0.0, min(1.0, score))
        except Exception:
            score = 1.0
        object.__setattr__(settings, "auto_identify_min_score", score)
        object.__setattr__(settings, "purge_missing_files", self.purge_missing.isChecked())
        object.__setattr__(settings, "web_server_enabled", self.web_enable.isChecked())
        try:
            port = int(self.web_port.text().strip())
        except Exception:
            port = 8765
        object.__setattr__(settings, "web_server_port", port)
        try:
            import json
            cfg = {
                "auto_identify_min_score": score,
                "purge_missing_files": self.purge_missing.isChecked(),
                "web_server_enabled": self.web_enable.isChecked(),
                "web_server_port": port,
            }
            settings.app_data_dir.mkdir(parents=True, exist_ok=True)
            (settings.app_data_dir / "ui_settings.json").write_text(json.dumps(cfg), encoding="utf-8")
            env_path = settings.app_data_dir / ".tmdb_key"
            if key:
                env_path.write_text(key, encoding="utf-8")
            elif env_path.exists():
                env_path.unlink()
            omdb_path = settings.app_data_dir / ".omdb_key"
            if omdb:
                omdb_path.write_text(omdb, encoding="utf-8")
            elif omdb_path.exists():
                omdb_path.unlink()
            tvdb_path = settings.app_data_dir / ".tvdb_key"
            if tvdb:
                tvdb_path.write_text(tvdb, encoding="utf-8")
            elif tvdb_path.exists():
                tvdb_path.unlink()
        except Exception:
            pass
        msg = "Paramètres enregistrés."
        try:
            from myvidlib.server.webapp import start_web_server, stop_web_server, is_running
            if self.web_enable.isChecked():
                url = start_web_server(port=port)
                msg += f"\nServeur web : {url}"
            elif is_running():
                stop_web_server()
                msg += "\nServeur web arrêté."
        except Exception as exc:
            msg += f"\nServeur web : {exc}"
        QMessageBox.information(self, "Paramètres", msg)
        self.accept()


def run_app() -> int:

    """Lance l'application Qt."""
    app = QApplication(sys.argv)
    app.setApplicationName("MyVidLib")
    app.setOrganizationName("MyVidLib")
    window = MainWindow()
    window.show()
    return app.exec()
