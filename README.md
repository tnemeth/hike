# Hike

[![CI](https://github.com/tnemeth/hike/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/tnemeth/hike/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/tnemeth/hike?include_prereleases&label=release)](https://github.com/tnemeth/hike/releases)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)

*[Version française](README.fr.md)*

Hike is a desktop application to prepare hikes. It shows an OpenStreetMap
map, lets you draw a track on it, and exports the track as a GPX file for a
GPS device or a phone.

It is written in Python with PyQt6 (PyQt5 also works) and runs on Debian
packages only: no virtual environment is needed.

![Hike window: a track on the map, with named points and the elevation profile](doc/screenshots/track-en.png)

<a href="doc/screenshots/scan-en.png"><img src="doc/screenshots/scan-en.png" width="49%" alt="A scanned map beside the map, with three calibration pairs"></a>


## Contents

- [Features](#features)
- [Installation](#installation)
- [Requirements](#requirements)
- [Running from the sources](#running-from-the-sources)
- [Debian package](#debian-package)
- [Development](#development)
- [Docker wrapper](#docker-wrapper)
- [License](#license)


## Features

- **Map**: OpenStreetMap tiles with a disk cache, mouse drag and wheel zoom,
  place search (Nominatim), "Go to coordinates", saved start position.
- **Track drawing**: in "Draw track" mode (key T), click to add a
  waypoint, drag a segment to insert one, drag a waypoint to move it.
  Clicking a point selects it: Delete deletes it, Escape drops the
  selection. Undo and redo. The status bar shows the track length.
- **Named waypoints**: a right click on a waypoint opens its menu, to name
  it, give it a kind (pass, summit, bridge, drinking water…), remove its
  name or delete it. The map shows the symbol of its kind and its name.
- **Points of interest**: "Add POI" (key P), then a click on the map,
  places a named point off the track. In "Draw track" mode, a point of
  interest can be dragged, edited or deleted like a waypoint.
- **Follow paths**: new segments follow the paths and roads of the map.
  Routes are computed locally, in the background, from OpenStreetMap data
  downloaded from the Overpass API. A right click on a segment switches it
  between a straight line and the paths.
- **Elevation profile**: a panel below the map draws the elevation along
  the track, with the waypoints; named ones show their name. Hovering it
  marks the place on the map.
  The status bar shows the climb, the descent and the elevation range.
  Elevations come from the Terrain Tiles of AWS Open Data.
- **Scanned map image**: open a scanned or photographed map beside the map,
  calibrate it with pairs of points, then merge it above or below the map
  with an adjustable opacity. In "Advanced" mode, the merged image can be
  dragged, scaled (Ctrl + wheel) and rotated (Shift + wheel). Calibration
  points never go into the track or the GPX file.
- **Projects**: a project folder holds the track, a copy of the image, its
  calibration, the start position and the cached map and elevation data,
  so that it can be opened again offline.
- **GPX export** of the track, with the elevation of every point. The
  file is proposed in the project folder, or in `~/Documents` without a
  project. Named waypoints and points of interest become `wpt` elements
  with their name, a Garmin symbol (`sym`) and their kind (`type`).
- **GPX import**: a track or route of a GPX file becomes the track, or is
  added after it. The track is simplified: the points kept become
  waypoints, and the segments between them keep the original geometry
  (drawn in blue). Moving a waypoint turns its imported segments into
  routed ones; deleting one joins its imported segments. A file exported
  by Hike with its waypoints gets them back, with their names. The `wpt`
  elements of other files become points of interest, or named waypoints
  when they lie on the track. The map then shows the whole track and its
  points of interest.
- **Interface** in English and French. The toolbar buttons take their
  icons from the desktop icon theme, and show icons, text or both as set
  in the desktop settings (on Plasma: "Toolbar style"). Without an icon
  theme, they show their text.


## Installation

On Debian testing, download the `.deb` file of the
[latest release](https://github.com/tnemeth/hike/releases), then install it
with its dependencies:

```sh
sudo apt install ./hike_*_all.deb
```

Then start Hike from the desktop menu, or with `hike`. See `man hike`.

On another system, see [Running from the sources](#running-from-the-sources).


## Requirements

Python 3.10 or later, and these Debian packages:

| Package            | Use                                 |
|--------------------|-------------------------------------|
| `python3-pyqt6`    | User interface (Qt 6)               |
| `qt6-svg-plugins`  | Application icon, point symbols     |
| `python3-requests` | Downloads (tiles, search, Overpass) |
| `python3-networkx` | Path following                      |
| `python3-gpxpy`    | GPX export and import               |
| `python3-numpy`    | Image calibration, elevations       |

`python3-pyqt5` can replace or complement `python3-pyqt6`. It needs
`libqt5svg5` to show the icon and the point symbols.

```sh
sudo apt install python3-pyqt6 qt6-svg-plugins python3-requests \
    python3-networkx python3-gpxpy python3-numpy
```


## Running from the sources

```sh
git clone https://github.com/tnemeth/hike.git
cd hike
PYTHONPATH=src python3 -m hike
```

The compiled translations are not in the repository. For the French
interface, run `tools/docker.sh tr` first (see
[Docker wrapper](#docker-wrapper)).

Options:

| Option                   | Effect                                         |
|--------------------------|------------------------------------------------|
| `--lang CODE`            | Interface language, e.g. `fr` or `en`          |
| `--qt-api {pyqt6,pyqt5}` | Force the Qt binding                           |

Without `--lang`, the interface follows the user's languages: `LANGUAGE`,
then `LC_ALL`, `LC_MESSAGES` and `LANG`. The first one with a translation
is used, and English otherwise.

The first Ctrl-C in the terminal closes the window, asking about unsaved
changes. A second one stops Hike at once.

User settings are kept in `~/.config/Hike/Hike.conf`.


### Qt binding

Without `--qt-api` or `HIKE_QT_API`, Hike picks the binding as follows:

- in a Plasma 5 session (`KDE_SESSION_VERSION=5`): PyQt5 first, then PyQt6;
- elsewhere: PyQt6 first, then PyQt5.

Plasma 5 gives its theme (Breeze style, fonts) to Qt 5 applications only;
with PyQt6, Hike would use the plain Fusion style there.


## Debian package

The `debian/` folder builds a package for Debian testing. It depends on
PyQt6 only, and installs the `hike` command, a desktop entry, the icon and
manual pages in English and French.

The simplest way to build it is the Docker wrapper (see below):

```sh
tools/docker.sh deb
sudo apt install ./dist/hike_*_all.deb
```


### Installed files

| Path                                              | Content                     |
|---------------------------------------------------|-----------------------------|
| `/usr/bin/hike`                                   | Launcher                    |
| `/usr/lib/python3/dist-packages/hike/`            | Code, translations, icon    |
| `/usr/share/applications/hike.desktop`            | Desktop menu entry          |
| `/usr/share/icons/hicolor/scalable/apps/hike.svg` | Icon                        |
| `/usr/share/man/man1/hike.1.gz`                   | Manual page                 |
| `/usr/share/man/fr/man1/hike.1.gz`                | Manual page in French       |
| `/usr/share/doc/hike/`                            | License, changelog          |

`/usr/bin/hike` is a small launcher generated when the package is built,
from `[project.scripts]` in `pyproject.toml`. The repository therefore
has no `bin/` folder: from the sources, run `python3 -m hike`.

User settings are kept in `~/.config/Hike/Hike.conf`.


## Development

Tests use pytest and pytest-qt, without display:

```sh
sudo apt install python3-pytest python3-pytestqt
python3 -m pytest tests                    # default binding
HIKE_QT_API=pyqt5 python3 -m pytest tests  # PyQt5
```

Code is checked with `ruff` (configuration in `pyproject.toml`). It is not
packaged in every distribution: `tools/docker.sh lint` runs it.

Functions and classes are documented with Doxygen comment blocks (`##`).

Translations live in `src/hike/translations/`. Only the `.ts` sources are
kept in git; `tools/docker.sh tr` updates them from the code and compiles
the `.qm` files.

`python3 tools/screenshots.py` makes the images of `doc/screenshots/`. It
needs the compiled translations and the network, but no display.


## Docker wrapper

`tools/docker.sh` runs everything in a Debian testing image (Qt 6 and Qt 5,
ruff, translation and packaging tools), built from `files/Dockerfile`. The
repository is mounted at `/src`, and the container runs with your user
identity, so created files belong to you.

| Command        | Effect                                                      |
|----------------|-------------------------------------------------------------|
| `build`        | Build the image (again after a `files/Dockerfile` change)   |
| `test [ARGS]`  | Run pytest with PyQt6, then PyQt5, offscreen                |
| `lint [ARGS]`  | Run `ruff check` on `src/` and `tests/`                     |
| `tr`           | Update the `.ts` files from the code, compile the `.qm`     |
| `deb [ARGS]`   | Build the package into `dist/`, run lintian, test install   |
| `run [ARGS]`   | Start Hike on the local display                             |
| `shell`        | Open a shell in the container                               |

Start with:

```sh
tools/docker.sh build
tools/docker.sh test
```

Extra arguments go to the underlying tool: pytest, ruff, dpkg-buildpackage
or Hike itself, e.g. `tools/docker.sh run --lang fr --qt-api pyqt5`.

**run** passes `LANG`, `LANGUAGE` and the `LC_*` variables set on the host
to the container, so the interface follows the host language.

**deb** builds on a copy of the sources inside the container, so the
repository stays clean. lintian findings are shown but do not fail the
command. The package is then installed in a fresh Debian testing container
(network needed) to check its dependencies.
`DEB_BUILD_OPTIONS=nocheck tools/docker.sh deb` skips the build tests.

**run** uses Wayland when `WAYLAND_DISPLAY` is set, X11 otherwise. Force it
with `HIKE_DISPLAY=wayland` or `HIKE_DISPLAY=x11`. X11 works on a local
display and through SSH forwarding (`ssh -X`). Your settings folder
`~/.config/Hike` is shared with the container.

Environment variables:

| Variable       | Effect                                       |
|----------------|----------------------------------------------|
| `HIKE_IMAGE`   | Image name (default `hike-dev`)              |
| `HIKE_DISPLAY` | `wayland` or `x11`, for `run`                |


## License

Hike is free software under the GNU General Public License, version 3 or
later. See [LICENSE](LICENSE).

Map data © OpenStreetMap contributors, available under the Open Database
License.

Elevation data: Mapzen Terrain Tiles, from USGS (SRTM, 3DEP, GMTED2010),
NOAA (ETOPO1), Copernicus (EU-DEM), Geoscience Australia, data.gv.at,
Natural Resources Canada (CDEM), INEGI, LINZ, Kartverket, Environment Agency
and ArcticDEM. See the
[attribution list](https://github.com/tilezen/joerd/blob/master/docs/attribution.md).
