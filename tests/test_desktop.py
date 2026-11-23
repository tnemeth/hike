# Desktop integration tests: hike command, desktop entry and icon.

import configparser
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from hike import app as hike_app
from hike.qt import QtGui

ROOT = Path(__file__).resolve().parent.parent
DESKTOP_FILE = ROOT / "data" / "hike.desktop"
PYPROJECT = ROOT / "pyproject.toml"


##
#  \brief Read the main group of the desktop entry.
#
# @return               keys of the [Desktop Entry] group, case preserved
#
def desktop_entry():
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read(DESKTOP_FILE, encoding="utf-8")
    return parser["Desktop Entry"]


##
#  \brief The desktop entry has the keys a launcher needs.
#
def test_desktop_entry_keys():
    entry = desktop_entry()
    assert entry["Type"] == "Application"
    assert entry["Name"] == "Hike"
    assert entry["Terminal"] == "false"
    for key in ("Comment", "Exec", "Icon", "Categories"):
        assert entry[key]
    assert entry["Categories"].endswith(";")
    assert entry["StartupWMClass"] == hike_app.DESKTOP_FILE_NAME
    assert DESKTOP_FILE.stem == hike_app.DESKTOP_FILE_NAME


##
#  \brief The desktop entry runs the hike command, which starts main().
#
def test_desktop_entry_runs_hike_command():
    tomllib = pytest.importorskip("tomllib")
    with PYPROJECT.open("rb") as stream:
        scripts = tomllib.load(stream)["project"]["scripts"]
    command = desktop_entry()["Exec"].split()[0]
    assert scripts[command] == "hike.__main__:main"


##
#  \brief The icon named by the desktop entry is the packaged SVG file.
#
def test_desktop_entry_icon_is_packaged_svg():
    assert hike_app.ICON_PATH.name == desktop_entry()["Icon"] + ".svg"
    root = ET.parse(hike_app.ICON_PATH).getroot()
    assert root.tag == "{http://www.w3.org/2000/svg}svg"


##
#  \brief setup_identity() sets the names, the desktop file and the icon.
#
#       The shared application object is restored afterwards. The icon is
#       checked only when Qt can read SVG files.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_setup_identity(qapp):
    app = qapp
    saved = (
        app.applicationName(),
        app.organizationName(),
        app.desktopFileName(),
        app.windowIcon(),
    )
    try:
        hike_app.setup_identity(app)
        assert app.applicationName() == "Hike"
        assert app.organizationName() == "Hike"
        assert app.desktopFileName() == "hike"
        formats = [bytes(f).decode() for f in QtGui.QImageReader.supportedImageFormats()]
        if "svg" in formats:
            assert not app.windowIcon().pixmap(32, 32).isNull()
    finally:
        app.setApplicationName(saved[0])
        app.setOrganizationName(saved[1])
        app.setDesktopFileName(saved[2])
        app.setWindowIcon(saved[3])
