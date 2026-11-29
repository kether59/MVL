"""Page profils, favoris et listes de lecture."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sqlalchemy import select

from myvidlib.core.services.users import UserService
from myvidlib.db.engine import session_scope
from myvidlib.db.models import Favorite, MediaType, Movie, Series, UserList
from myvidlib.utils.logging import get_logger

logger = get_logger("ui.users")


class UsersPage(QWidget):
    media_selected = Signal(str, int)
    user_changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._user_id: int | None = None
        self.setStyleSheet("background-color:#141414;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)

        title = QLabel("Profils & listes")
        title.setFont(QFont("Segoe UI", 18, QFont.Bold))
        layout.addWidget(title)

        row = QHBoxLayout()
        self.users_list = QListWidget()
        self.users_list.currentRowChanged.connect(self._on_user_selected)
        row.addWidget(self.users_list, 1)

        right = QVBoxLayout()
        self.lbl_user = QLabel("Aucun profil")
        right.addWidget(self.lbl_user)

        btn_row = QHBoxLayout()
        self.btn_add_user = QPushButton("Nouveau profil")
        self.btn_add_user.clicked.connect(self._add_user)
        btn_row.addWidget(self.btn_add_user)
        self.btn_add_list = QPushButton("Nouvelle liste")
        self.btn_add_list.clicked.connect(self._add_list)
        btn_row.addWidget(self.btn_add_list)
        right.addLayout(btn_row)

        right.addWidget(QLabel("Favoris"))
        self.fav_list = QListWidget()
        self.fav_list.itemDoubleClicked.connect(self._open_fav)
        right.addWidget(self.fav_list, 1)

        right.addWidget(QLabel("Listes de lecture"))
        self.lists_list = QListWidget()
        right.addWidget(self.lists_list, 1)

        row.addLayout(right, 2)
        layout.addLayout(row)

    def refresh(self) -> None:
        self.users_list.clear()
        with session_scope() as session:
            svc = UserService(session)
            default = svc.ensure_default_user()
            session.commit()
            users = svc.list_users()
            for u in users:
                item = QListWidgetItem(u.display_name or u.username)
                item.setData(Qt.UserRole, u.id)
                self.users_list.addItem(item)
                if self._user_id is None and u.id == default.id:
                    self._user_id = u.id
        # select current
        for i in range(self.users_list.count()):
            if self.users_list.item(i).data(Qt.UserRole) == self._user_id:
                self.users_list.setCurrentRow(i)
                break
        if self.users_list.count() and self.users_list.currentRow() < 0:
            self.users_list.setCurrentRow(0)

    def _on_user_selected(self, row: int) -> None:
        if row < 0:
            return
        uid = self.users_list.item(row).data(Qt.UserRole)
        self._user_id = uid
        self.user_changed.emit(uid)
        self._load_user_data()

    def _load_user_data(self) -> None:
        self.fav_list.clear()
        self.lists_list.clear()
        if self._user_id is None:
            return
        with session_scope() as session:
            svc = UserService(session)
            user = svc.get_user(self._user_id)
            self.lbl_user.setText(f"Profil : {user.display_name or user.username}" if user else "?")
            for fav in svc.list_favorites(self._user_id):
                title = "?"
                kind = "movie" if fav.media_type == MediaType.MOVIE else "series"
                if fav.media_type == MediaType.MOVIE:
                    m = session.get(Movie, fav.media_id)
                    title = m.title if m else f"Film #{fav.media_id}"
                else:
                    s = session.get(Series, fav.media_id)
                    title = s.title if s else f"Série #{fav.media_id}"
                item = QListWidgetItem(f"★ {title}")
                item.setData(Qt.UserRole, (kind, fav.media_id))
                self.fav_list.addItem(item)
            for ul in svc.user_lists(self._user_id):
                self.lists_list.addItem(QListWidgetItem(f"📋 {ul.name} ({len(ul.items)} éléments)"))

    def _add_user(self) -> None:
        name, ok = QInputDialog.getText(self, "Nouveau profil", "Nom d'affichage :")
        if not ok or not name.strip():
            return
        username = name.strip().lower().replace(" ", "_")
        with session_scope() as session:
            svc = UserService(session)
            try:
                svc.create_user(username=username, display_name=name.strip())
                session.commit()
            except Exception as exc:
                QMessageBox.warning(self, "Profil", str(exc))
                return
        self.refresh()

    def _add_list(self) -> None:
        if self._user_id is None:
            return
        name, ok = QInputDialog.getText(self, "Nouvelle liste", "Nom de la liste :")
        if not ok or not name.strip():
            return
        with session_scope() as session:
            UserService(session).create_list(self._user_id, name.strip())
            session.commit()
        self._load_user_data()

    def _open_fav(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.UserRole)
        if data:
            self.media_selected.emit(data[0], data[1])
