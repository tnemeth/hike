# Checks the Qt compatibility layer and the application start-up with each
# installed binding. Each binding runs in its own interpreter, since a
# process can load only one of them.

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parent.parent / "src"

BINDINGS = [
    pytest.param(
        api,
        marks=pytest.mark.skipif(
            importlib.util.find_spec(module) is None, reason=f"{module} is not installed"
        ),
    )
    for api, module in (("pyqt6", "PyQt6"), ("pyqt5", "PyQt5"))
]

# Builds the main window offscreen, then prints the selected binding.
SMOKE_SCRIPT = """
import tempfile
from hike.qt import QT_API, QtCore, QtWidgets, qt_translations_path
from hike.i18n import install_translators
from hike.main_window import MainWindow
from hike.tiles import TileCache, TileLoader

def offline(zoom, x, y):
    raise OSError("offline")

app = QtWidgets.QApplication([])
install_translators(app, "fr")
cache_dir = tempfile.TemporaryDirectory()
loader = TileLoader(TileCache(cache_dir.name), fetch=offline)
settings = QtCore.QSettings(cache_dir.name + "/hike.ini", QtCore.QSettings.Format.IniFormat)
window = MainWindow(tile_loader=loader, settings=settings)
window.show()
app.processEvents()
assert window.windowTitle() == "Hike[*]"
assert qt_translations_path()
window.close()
print(QT_API)
"""


##
#  \brief Run a Python snippet in a fresh interpreter with a forced binding.
#
# @param api            binding name passed through HIKE_QT_API
# @param code           Python source executed with "python -c"
# @return               completed subprocess, with captured text output
#
def run_with_binding(api, code):
    env = dict(os.environ, HIKE_QT_API=api, QT_QPA_PLATFORM="offscreen")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(SRC_DIR), env.get("PYTHONPATH")]))
    return subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
    )


##
#  \brief HIKE_QT_API selects the requested binding.
#
# @param api            binding under test ("pyqt6" or "pyqt5")
#
@pytest.mark.parametrize("api", BINDINGS)
def test_binding_is_selected(api):
    result = run_with_binding(api, "from hike.qt import QT_API; print(QT_API)")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == api


##
#  \brief The main window builds and shows with the binding.
#
# @param api            binding under test ("pyqt6" or "pyqt5")
#
@pytest.mark.parametrize("api", BINDINGS)
def test_main_window_starts(api):
    result = run_with_binding(api, SMOKE_SCRIPT)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == api


##
#  \brief An unsupported binding name is refused with a clear error.
#
def test_unknown_binding_is_rejected():
    result = run_with_binding("pyside6", "import hike.qt")
    assert result.returncode != 0
    assert "Unsupported HIKE_QT_API" in result.stderr
