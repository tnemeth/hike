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

HAS_PYQT6 = importlib.util.find_spec("PyQt6") is not None
HAS_PYQT5 = importlib.util.find_spec("PyQt5") is not None

needs_both = pytest.mark.skipif(
    not (HAS_PYQT6 and HAS_PYQT5), reason="PyQt6 and PyQt5 are not both installed"
)

PRINT_API = "from hike.qt import QT_API; print(QT_API)"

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
#       KDE_SESSION_VERSION is removed from the environment, so that the
#       result does not depend on the desktop running the tests.
#
# @param api            binding name passed through HIKE_QT_API; an empty
#                       string lets hike.qt pick the binding
# @param code           Python source executed with "python -c"
# @param extra_env      variables added to the environment, or None
# @return               completed subprocess, with captured text output
#
def run_with_binding(api, code, extra_env=None):
    env = dict(os.environ, HIKE_QT_API=api, QT_QPA_PLATFORM="offscreen")
    env.pop("KDE_SESSION_VERSION", None)
    env.update(extra_env or {})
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
    result = run_with_binding(api, PRINT_API)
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
#  \brief Without a choice, PyQt6 comes first outside Plasma 5.
#
@needs_both
def test_default_binding_is_pyqt6():
    result = run_with_binding("", PRINT_API)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "pyqt6"


##
#  \brief Without a choice, PyQt5 comes first in a Plasma 5 session.
#
@needs_both
def test_plasma5_prefers_pyqt5():
    result = run_with_binding("", PRINT_API, {"KDE_SESSION_VERSION": "5"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "pyqt5"


##
#  \brief An explicit choice wins over the Plasma 5 preference.
#
@needs_both
def test_explicit_choice_wins_in_plasma5():
    result = run_with_binding("pyqt6", PRINT_API, {"KDE_SESSION_VERSION": "5"})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "pyqt6"


##
#  \brief An unsupported binding name is refused with a clear error.
#
def test_unknown_binding_is_rejected():
    result = run_with_binding("pyside6", "import hike.qt")
    assert result.returncode != 0
    assert "Unsupported HIKE_QT_API" in result.stderr
