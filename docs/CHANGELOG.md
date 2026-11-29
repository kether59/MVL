# Changelog MyVidLib

## [0.7.0] — 2026-11-22 — V7 (complète)

### Ajouts
- Provider **TheTVDB** (API v4) pour séries
- Provider **Anime-Sama** (catalogue animés FR)
- **Comparateur d'épisodes** (local ↔ TMDB / TVDB / Animeka)
- Page **Profils** : multi-utilisateurs, favoris, listes de lecture
- Accueil enrichi (stats + favoris du profil local)
- Documentation README + changelog
- Version applicative **0.7.0**

### Providers actifs
Animeka, Anime-Sama, TMDB, TheTVDB, IMDb/OMDb

### Notes
- Laranime.tv non intégré (recouvrement Animeka/Anime-Sama)
- Clé TVDB optionnelle dans Paramètres
- VLC embarqué desktop reporté (player système + web HTML5 suffisent en V7)

---

## [0.6.x] — 2026-11-21/22 — V6

- Favoris + statuts de visionnage (non vu / à voir / à suivre / visionné)
- Multi-utilisateurs (profil `local` + sélecteur web)
- Tables `favorites`, `user_lists`, `user_list_items`
- Lecture web HTML5 + streaming Range
- Style type Netflix (web + desktop)
- Fiches détail intégrées (plus de popup)
- Gestion des saisons (sync + UI)
- Doublons multi-emplacements (`media_links`)
- Purge des fichiers absents au scan
- Colonne emplacement en bibliothèque
- Seuil de confiance auto configurable
- Identification batch des non-identifiés

---

## [0.5.x] — 2026-11-21 — V5

- Serveur web LAN (catalogue Films / Séries / Animés)
- Pages détail web cliquables

---

## [0.4.x] — 2026-11-21 — V4

- Ouverture fichiers (lecteur système)
- Enrichissement affiches TMDB
- Re-identification (libération `file_id`)

---

## [0.3.x] — 2026-11-21 — V3

- Provider **IMDb** via OMDb
- Lien manuel TMDB / Animeka / IMDb
- Matching saisons FR (« Saison X Episode Y »)
- Heuristique animé (genre Animation / langue `ja`)

---

## [0.2.x] — 2026-11-21 — V2

- Provider **Animeka** (priorité animés FR)
- Provider **TMDB**
- Service d’identification + dialogue candidats
- Pages grilles Films / Séries / Animés

---

## [0.1.0] — 2026-11-20 — V1

- Scan multi-dossiers
- SQLite + SQLAlchemy
- UI sombre PySide6
- ffprobe / hash xxhash
- Jamais de déplacement automatique des originaux
