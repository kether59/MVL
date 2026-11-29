"""Pages grilles Films / Séries / Animés."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QGridLayout,
    QFrame,
)

from sqlalchemy import select

from myvidlib.db.engine import session_scope
from myvidlib.db.models import Movie, Series, SeriesType
from myvidlib.ui.widgets.poster_card import PosterCard


class MediaGridPage(QWidget):
    """Grille d'affiches pour films ou séries."""

    media_selected = Signal(str, int)  # kind, id

    def __init__(self, mode: str, parent=None) -> None:
        """mode: movies | series | anime"""
        super().__init__(parent)
        self.mode = mode
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)

        titles = {
            "movies": "Films",
            "series": "Séries",
            "anime": "Animés",
        }
        self.title = QLabel(titles.get(mode, mode))
        self.title.setFont(QFont("Segoe UI", 18, QFont.Bold))
        layout.addWidget(self.title)

        self.count_lbl = QLabel("")
        self.count_lbl.setStyleSheet("color: #aaa;")
        layout.addWidget(self.count_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        scroll.setWidget(self.grid_host)
        layout.addWidget(scroll)

        self.empty = QLabel("Aucun média identifié pour l'instant.\nIdentifie des fichiers dans Bibliothèque.")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("color: #777; padding: 40px;")
        self.empty.setVisible(False)
        layout.addWidget(self.empty)

    def refresh(self) -> None:
        # Clear grid
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        cards = []
        with session_scope() as session:
            # Reclassifie les séries liées à Animeka comme animés
            from myvidlib.db.models import ExternalId, MediaType, ProviderName
            anime_series_ids = set(
                session.scalars(
                    select(ExternalId.media_id).where(
                        ExternalId.provider == ProviderName.ANIMEKA,
                        ExternalId.media_type == MediaType.SERIES,
                    )
                ).all()
            )
            if anime_series_ids:
                for s in session.scalars(select(Series).where(Series.id.in_(anime_series_ids))).all():
                    if s.series_type != SeriesType.ANIME:
                        s.series_type = SeriesType.ANIME
                session.commit()

            if self.mode == "movies":
                rows = session.scalars(select(Movie).order_by(Movie.title)).all()
                for m in rows:
                    cards.append(
                        (
                            "movie",
                            m.id,
                            m.title,
                            str(m.year) if m.year else "",
                            m.poster_path,
                        )
                    )
            else:
                q = select(Series).order_by(Series.title)
                if self.mode == "anime":
                    q = q.where(Series.series_type == SeriesType.ANIME)
                else:
                    q = q.where(Series.series_type != SeriesType.ANIME)
                rows = session.scalars(q).all()
                for s in rows:
                    sub = f"{s.total_episodes_owned}/{s.total_episodes_ref or '?'} ép."
                    if s.start_year:
                        sub = f"{s.start_year} · {sub}"
                    cards.append(("series", s.id, s.title, sub, s.poster_path))

        self.count_lbl.setText(f"{len(cards)} élément(s)")
        self.empty.setVisible(len(cards) == 0)

        cols = 5
        for i, (kind, mid, title, sub, poster) in enumerate(cards):
            card = PosterCard(kind, mid, title, sub, poster)
            card.clicked.connect(self.media_selected.emit)
            self.grid.addWidget(card, i // cols, i % cols)
