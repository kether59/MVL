# MyVidLib — M.V.L. (My Video Library)

Gestionnaire personnel de bibliothèque multimédia pour **Windows 10/11**.

**Version actuelle : 0.7.0 (V7 — quasi complète)**

Les fichiers vidéo **ne sont jamais déplacés ni supprimés** automatiquement (sauf option « purge des absents » au scan).

---

## Fonctionnalités (V7)

| Domaine            | Contenu                                                                           |
|--------------------|-----------------------------------------------------------------------------------|
| **Bibliothèque**   | Multi-dossiers, scan, ffprobe, hash doublons, emplacement, purge fichiers absents |
| **Identification** | Parsing FR/EN, score de confiance configurable, ID manuelle par URL               |
| **Métadonnées**    | Animeka, Anime-Sama, TMDB, TheTVDB, IMDb (OMDb)                                   |
| **Saisons**        | Sync TMDB/Animeka, liste épisodes, manquants / locaux                             |
| **UI desktop**     | Style type streaming, grilles Films / Séries / Animés, fiches intégrées           |
| **Web LAN**        | Catalogue Netflix-like, player HTML5, favoris, profils                            |
| **Utilisateurs**   | Profils, visionnage (non vu / à voir / à suivre / visionné), favoris, listes      |
| **Doublons**       | Plusieurs chemins pour une même œuvre (`media_links`)                             |

---

## Sources de métadonnées

| Provider          | Usage                              | Clé API        |
|-------------------|------------------------------------|----------------|
| **Animeka**       | Animés FR (prioritaire)            | Non            |
| **Anime-Sama**    | Catalogue animés FR complémentaire | Non            |
| **TMDB**          | Films & séries, affiches           | Oui (gratuite) |
| **TheTVDB**       | Séries TV (épisodes / saisons)     | Oui            |
| **IMDb via OMDb** | Notes, secours identification      | Oui (gratuite) |

**Laranime.tv** n’est pas intégré pour l’instant : recouvrement fort avec Animeka / Anime-Sama, et moins stable pour un
connecteur durable. Priorité donnée aux sources déjà branchées + TVDB.

Ordre de matching (séries/animés) : **Animeka → Anime-Sama → TMDB → TVDB → IMDb**.

---

## Prérequis

- Python **3.12+**
- FFmpeg / **ffprobe** dans le PATH (recommandé)
- Windows 10/11 (dev possible sous Linux)

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
python -m myvidlib.main
```

### Clés API (Paramètres dans l’app)

- TMDB : https://www.themoviedb.org/settings/api
- OMDb : https://www.omdbapi.com/apikey.aspx
- TheTVDB : https://thetvdb.com/api-information

---

## Architecture (résumé)

```
myvidlib/
  core/          scanners, matching, identification, seasons, users
  db/            SQLAlchemy models (SQLite)
  providers/     animeka, animesama, tmdb, tvdb, imdb
  ui/            PySide6 (main, grids, detail)
  server/        web LAN (catalogue + stream)
```
## Capture d'écran de test (V7)

![Capture-3.jpg](docs/Capture-3.jpg)
![Capture-4.jpg](docs/Capture-4.jpg)

> Les affiches et posters visibles dans les captures d’écran appartiennent à leurs ayants droit respectifs.
> Elles sont affichées uniquement à des fins de démonstration de l’application.
---

## Roadmap réalisée

Voir [docs/CHANGELOG.md](docs/CHANGELOG.md).

| Version | Thème                                          |
|---------|------------------------------------------------|
| V1      | Scan local, SQLite, UI basique                 |
| V2      | TMDB + Animeka, matching                       |
| V3      | Saisons, visionnage, enrichissement            |
| V4      | Player système + lecture web                   |
| V5      | Serveur web LAN                                |
| V6      | Anime-Sama, multi-emplacements, favoris        |
| **V7**  | TVDB, profils, style streaming, doc consolidée |

### V7 livrée — suite possible (post-V7)

- Player VLC embarqué desktop
- API FastAPI REST complète
- Playlists avancées (drag & drop, partage)
- Connecteur Laranime si besoin métier spécifique

---

## Licence

Ce projet est sous licence [MIT]([LICENCE.md](LICENCE.md)).

Vous êtes libre de l’utiliser, le modifier et le redistribuer, y compris pour un usage commercial, tant que vous conservez la notice de copyright.

**Note importante** :
- Aucun téléchargement automatique de contenus protégés n’est effectué.
- Respectez les conditions d’utilisation des API et sites tiers (TMDB, TheTVDB, Animeka, Anime-Sama, etc.).
