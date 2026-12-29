# Hike

[![CI](https://github.com/tnemeth/hike/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/tnemeth/hike/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/tnemeth/hike?include_prereleases&label=release)](https://github.com/tnemeth/hike/releases)
[![Licence : GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

*[English version](README.md)*

Hike est une application de bureau pour préparer des randonnées. Elle affiche
une carte OpenStreetMap, permet d'y dessiner une trace, et l'exporte en fichier
GPX pour un GPS ou un téléphone.

Elle est écrite en Python avec PyQt6 (PyQt5 fonctionne aussi). Elle n'utilise que
des paquets Debian : aucun environnement virtuel n'est nécessaire.

![Fenêtre de Hike : une trace sur la carte, avec des points nommés et le profil d'altitude](doc/screenshots/track-fr.png)

<a href="doc/screenshots/scan-fr.png"><img src="doc/screenshots/scan-fr.png" width="49%" alt="Une carte numérisée à côté de la carte, avec trois paires de calage"></a>


## Sommaire

- [Fonctions](#fonctions)
- [Installation](#installation)
- [Paquets requis](#paquets-requis)
- [Lancement depuis les sources](#lancement-depuis-les-sources)
- [Paquet Debian](#paquet-debian)
- [Développement](#développement)
- [Script Docker](#script-docker)
- [Licence](#licence)


## Fonctions

- **Carte** : tuiles OpenStreetMap avec un cache sur le disque, déplacement à la
  souris, zoom à la molette. Recherche de lieux (Nominatim), « Aller aux
  coordonnées », position de départ enregistrée.
- **Dessin de la trace** : en mode « Dessiner la trace » (touche T), un clic ajoute
  un point de passage. Faire glisser un segment en insère un, faire glisser un point
  le déplace. Un clic sur un point le sélectionne : Suppr le supprime, Échap abandonne
  la sélection. Tout peut être annulé et rétabli. La barre d'état affiche la longueur.
- **Points nommés** : un clic droit sur un point ouvre son menu, pour le nommer, lui
  donner un type (col, sommet, pont, point d'eau…), retirer son nom ou le supprimer.
  La carte montre le symbole du type et le nom.
- **Points d'intérêt** : « Ajouter un POI » (touche P), puis un clic sur la carte,
  pose un point nommé hors de la trace. En mode « Dessiner la trace », il se déplace,
  se modifie ou se supprime comme un point de passage.
- **Suivre les chemins** : les nouveaux segments suivent les chemins et les routes de
  la carte. Les itinéraires sont calculés sur place, en tâche de fond, à partir des
  données OpenStreetMap de l'API Overpass. Un clic droit sur un segment le fait passer
  de la ligne droite aux chemins, et inversement.
- **Profil d'altitude** : un panneau sous la carte dessine l'altitude le long de la
  trace, avec les points de passage. Le survoler marque l'endroit sur la carte. La
  barre d'état affiche les dénivelés et les altitudes extrêmes. Les altitudes viennent
  des Terrain Tiles d'AWS Open Data.
- **Carte numérisée** : une carte numérisée ou photographiée s'ouvre à côté de la
  carte. Elle se cale avec des paires de points, puis se fusionne au-dessus ou
  au-dessous de la carte, avec une opacité réglable. En mode « Avancé », l'image
  fusionnée se déplace à la souris, change d'échelle (Ctrl + molette) et tourne
  (Maj + molette). Les points de calage ne vont ni dans la trace ni dans le GPX.
- **Projets** : un dossier de projet contient la trace, une copie de l'image, son
  calage, la position de départ, et les données de carte et d'altitude en cache. Il
  peut ainsi être rouvert hors connexion.
- **Export GPX** de la trace, avec l'altitude de chaque point. Le fichier est proposé
  dans le dossier du projet, ou dans `~/Documents` sans projet. Les points nommés et
  les points d'intérêt deviennent des éléments `wpt`, avec leur nom, un symbole Garmin
  (`sym`) et leur type (`type`).
- **Import GPX** : une trace ou une route d'un fichier GPX remplace la trace, ou
  s'ajoute à sa suite. Elle est simplifiée : les points gardés deviennent des points de
  passage, et les segments entre eux gardent la géométrie d'origine, dessinée en bleu.
  Déplacer un point fait suivre les chemins à ses segments importés. Un fichier exporté
  par Hike avec ses points de passage les retrouve, avec leurs noms. Les `wpt` des
  autres fichiers deviennent des points d'intérêt, ou des points nommés quand ils sont
  sur la trace.
- **Interface** en français et en anglais. Les boutons de la barre d'outils prennent
  leurs icônes dans le thème du bureau. Ils affichent des icônes, du texte ou les deux,
  selon les réglages du bureau. Sans thème d'icônes, ils affichent leur texte.


## Installation

Sous Debian testing, télécharger le fichier `.deb` de la
[dernière version](https://github.com/tnemeth/hike/releases), puis l'installer avec
ses dépendances :

```sh
sudo apt install ./hike_*_all.deb
```

Lancer ensuite Hike depuis le menu du bureau, ou avec `hike`. Voir `man hike`.

Sur un autre système, voir
[Lancement depuis les sources](#lancement-depuis-les-sources).


## Paquets requis

Python 3.10 ou plus récent, et ces paquets Debian :

| Paquet             | Rôle                                         |
|--------------------|----------------------------------------------|
| `python3-pyqt6`    | Interface (Qt 6)                             |
| `qt6-svg-plugins`  | Icône de l'application, symboles des points  |
| `python3-requests` | Téléchargements (tuiles, recherche, chemins) |
| `python3-networkx` | Suivi des chemins                            |
| `python3-gpxpy`    | Export et import GPX                         |
| `python3-numpy`    | Calage de l'image, altitudes                 |

`python3-pyqt5` peut remplacer ou compléter `python3-pyqt6`. Il lui faut
`libqt5svg5` pour afficher l'icône et les symboles des points.

```sh
sudo apt install python3-pyqt6 qt6-svg-plugins python3-requests \
    python3-networkx python3-gpxpy python3-numpy
```


## Lancement depuis les sources

```sh
git clone https://github.com/tnemeth/hike.git
cd hike
PYTHONPATH=src python3 -m hike
```

Les traductions compilées ne sont pas dans le dépôt. Pour l'interface en français,
lancer d'abord `tools/docker.sh tr` (voir [Script Docker](#script-docker)).

Options :

| Option                   | Effet                                       |
|--------------------------|---------------------------------------------|
| `--lang CODE`            | Langue de l'interface, comme `fr` ou `en`   |
| `--qt-api {pyqt6,pyqt5}` | Impose la liaison Qt                        |

Sans `--lang`, l'interface suit les langues de l'utilisateur : `LANGUAGE`, puis
`LC_ALL`, `LC_MESSAGES` et `LANG`. La première qui a une traduction est retenue ;
sinon, l'anglais.

Le premier Ctrl-C dans le terminal ferme la fenêtre, avec la question sur les
changements non enregistrés. Le second arrête Hike tout de suite.

Les réglages sont dans `~/.config/Hike/Hike.conf`.


### Liaison Qt

Sans `--qt-api` ni `HIKE_QT_API`, Hike choisit ainsi la liaison :

- dans une session Plasma 5 (`KDE_SESSION_VERSION=5`) : PyQt5, puis PyQt6 ;
- ailleurs : PyQt6, puis PyQt5.

Plasma 5 ne donne son thème (style Breeze, polices) qu'aux applications Qt 5. Avec
PyQt6, Hike y prendrait le style Fusion.


## Paquet Debian

Le dossier `debian/` construit un paquet pour Debian testing. Il ne dépend que de
PyQt6. Il installe la commande `hike`, une entrée de menu, l'icône et les pages de
manuel en anglais et en français.

Le plus simple est de le construire avec le script Docker, décrit plus bas :

```sh
tools/docker.sh deb
sudo apt install ./dist/hike_*_all.deb
```


### Fichiers installés

| Chemin                                            | Contenu                  |
|---------------------------------------------------|--------------------------|
| `/usr/bin/hike`                                   | Lanceur                  |
| `/usr/lib/python3/dist-packages/hike/`            | Code, traductions, icône |
| `/usr/share/applications/hike.desktop`            | Entrée de menu           |
| `/usr/share/icons/hicolor/scalable/apps/hike.svg` | Icône                    |
| `/usr/share/man/man1/hike.1.gz`                   | Page de manuel           |
| `/usr/share/man/fr/man1/hike.1.gz`                | Page de manuel française |
| `/usr/share/doc/hike/`                            | Licence, journal         |

`/usr/bin/hike` est un petit lanceur créé à la construction du paquet, à partir de
`[project.scripts]` dans `pyproject.toml`. Le dépôt n'a donc pas de dossier `bin/` :
depuis les sources, lancer `python3 -m hike`.


## Développement

Les tests utilisent pytest et pytest-qt, sans affichage :

```sh
sudo apt install python3-pytest python3-pytestqt
python3 -m pytest tests                    # liaison par défaut
HIKE_QT_API=pyqt5 python3 -m pytest tests  # PyQt5
```

Le code est vérifié avec `ruff` (configuration dans `pyproject.toml`). Toutes les
distributions ne l'ont pas : `tools/docker.sh lint` le lance.

Les fonctions et les classes sont documentées par des blocs Doxygen (`##`), en
anglais.

Les traductions sont dans `src/hike/translations/`. Seules les sources `.ts` sont
dans git. `tools/docker.sh tr` les met à jour depuis le code et compile les fichiers
`.qm`.

`python3 tools/screenshots.py` refait les images de `doc/screenshots/`. Il lui faut
les traductions compilées et le réseau, mais pas d'affichage.


## Script Docker

`tools/docker.sh` lance tout dans une image Debian testing, construite à partir de
`files/Dockerfile` : Qt 6 et Qt 5, ruff, outils de traduction et de paquet. Le dépôt
est monté dans `/src`. Le conteneur tourne avec l'identité de l'utilisateur, à qui
appartiennent donc les fichiers créés.

| Commande      | Effet                                                       |
|---------------|-------------------------------------------------------------|
| `build`       | Construit l'image (à refaire si `files/Dockerfile` change)  |
| `test [ARGS]` | Lance pytest avec PyQt6, puis PyQt5, sans affichage         |
| `lint [ARGS]` | Lance `ruff check` sur `src/` et `tests/`                   |
| `tr`          | Met à jour les `.ts` depuis le code, compile les `.qm`      |
| `deb [ARGS]`  | Construit le paquet dans `dist/`, le vérifie, l'installe    |
| `run [ARGS]`  | Lance Hike sur l'affichage local                            |
| `shell`       | Ouvre un shell dans le conteneur                            |

Pour commencer :

```sh
tools/docker.sh build
tools/docker.sh test
```

Les arguments en plus vont à l'outil lancé : pytest, ruff, dpkg-buildpackage ou Hike.
Par exemple : `tools/docker.sh run --lang fr --qt-api pyqt5`.

**run** transmet au conteneur `LANG`, `LANGUAGE` et les variables `LC_*` définies :
l'interface suit la langue de la machine.

**deb** construit dans une copie des sources, à l'intérieur du conteneur : le dépôt
reste propre. Les remarques de lintian sont affichées, sans faire échouer la commande.
Le paquet est ensuite installé dans un conteneur Debian testing neuf, avec le réseau,
pour vérifier ses dépendances. `DEB_BUILD_OPTIONS=nocheck tools/docker.sh deb` saute
les tests de la construction.

**run** utilise Wayland si `WAYLAND_DISPLAY` est définie, X11 sinon. Pour imposer l'un
ou l'autre : `HIKE_DISPLAY=wayland` ou `HIKE_DISPLAY=x11`. X11 fonctionne sur un
affichage local et à travers SSH (`ssh -X`). Le dossier de réglages `~/.config/Hike`
est partagé avec le conteneur.

Variables d'environnement :

| Variable       | Effet                                  |
|----------------|----------------------------------------|
| `HIKE_IMAGE`   | Nom de l'image (`hike-dev` par défaut) |
| `HIKE_DISPLAY` | `wayland` ou `x11`, pour `run`         |


## Licence

Hike est un logiciel libre, sous licence publique générale GNU, version 3 ou
ultérieure. Voir [LICENSE](LICENSE).

Données cartographiques © les contributeurs d'OpenStreetMap, disponibles sous la
licence Open Database License.

Données d'altitude : Mapzen Terrain Tiles, issues de USGS (SRTM, 3DEP, GMTED2010),
NOAA (ETOPO1), Copernicus (EU-DEM), Geoscience Australia, data.gv.at, Ressources
naturelles Canada (CDEM), INEGI, LINZ, Kartverket, Environment Agency et ArcticDEM.
Voir la
[liste des attributions](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).
