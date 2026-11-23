# Test configuration shared by all tests.
#
# Tests run without a display (offscreen platform). The Qt binding under test
# follows HIKE_QT_API, and pytest-qt is told to use the same binding.
# Without HIKE_QT_API, KDE_SESSION_VERSION is removed: hike.qt then picks
# PyQt6 first, like pytest-qt, whatever the desktop running the tests.

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_API = os.environ.get("HIKE_QT_API", "").strip().lower()
if _API:
    os.environ.setdefault("PYTEST_QT_API", _API)
else:
    os.environ.pop("KDE_SESSION_VERSION", None)

# Run from the source tree without installing the package.
SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import pytest  # noqa: E402


##
#  \brief Never ask about unsaved changes during the tests.
#
#       pytest-qt closes the windows after each test; a question box would
#       block the test run. Changes are discarded instead.
#
# @param monkeypatch    pytest monkeypatch fixture
#
@pytest.fixture(autouse=True)
def _discard_unsaved_changes(monkeypatch):
    main_window = sys.modules.get("hike.main_window")
    if main_window is not None:
        monkeypatch.setattr(
            main_window.MainWindow, "ask_save_changes", lambda self: main_window.DISCARD
        )


##
#  \brief Keep the tests off the network and free of blocking menus.
#
#       Overpass downloads fail as if offline, unless a test gives its own
#       fake download to the Router. The segment mode menu is dismissed.
#
# @param monkeypatch    pytest monkeypatch fixture
#
@pytest.fixture(autouse=True)
def _offline_routing(monkeypatch):
    from hike import routing

    def offline(cell, *args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(routing, "fetch_cell", offline)
    track_layer = sys.modules.get("hike.track_layer")
    if track_layer is not None:
        monkeypatch.setattr(
            track_layer.TrackEditor, "choose_segment_mode", lambda self, current: None
        )


##
#  \brief Fake tile server: returns a plain PNG and records the requests.
#
#       Tests never reach the network.
#
class FakeTileServer:
    ##
    #  \brief Create the server.
    #
    # @param data           PNG data returned for every tile
    # @param fail           True makes every request raise an error
    #
    def __init__(self, data, fail=False):
        self.data = data
        self.fail = fail
        self.calls = []

    ##
    #  \brief Serve one tile (called from a worker thread).
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @return               PNG data
    #
    def __call__(self, zoom, x, y):
        self.calls.append((zoom, x, y))
        if self.fail:
            raise OSError("offline")
        return self.data


##
#  \brief Provide a 256×256 PNG tile.
#
# @param qapp           QApplication fixture from pytest-qt
# @return               PNG data (bytes)
#
@pytest.fixture
def png_tile(qapp):
    from hike.qt import QtCore, QtGui

    image = QtGui.QImage(256, 256, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#88cc88"))
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


##
#  \brief Provide a fake tile server.
#
# @param png_tile       PNG data served
# @return               FakeTileServer
#
@pytest.fixture
def tile_server(png_tile):
    return FakeTileServer(png_tile)


##
#  \brief Provide a TileLoader using the fake server and a temporary cache.
#
# @param tile_server    fake tile server
# @param tmp_path       pytest temporary directory
# @return               TileLoader, shut down after the test
#
@pytest.fixture
def tile_loader(tile_server, tmp_path):
    from hike.tiles import TileCache, TileLoader

    loader = TileLoader(TileCache(tmp_path / "tiles"), fetch=tile_server)
    yield loader
    loader.shutdown()
