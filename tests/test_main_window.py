# Main window tests with pytest-qt.

import pytest

pytest.importorskip("pytestqt")

from hike import __version__  # noqa: E402
from hike.main_window import MainWindow  # noqa: E402
from hike.qt import QT_API  # noqa: E402


##
#  \brief Provide a main window managed by pytest-qt.
#
# @param qtbot          pytest-qt helper, closes the window after the test
# @return               fresh MainWindow instance
#
@pytest.fixture
def window(qtbot):
    win = MainWindow()
    qtbot.addWidget(win)
    return win


##
#  \brief The window title is the application name.
#
# @param window         main window under test
#
def test_window_title(window):
    assert window.windowTitle() == "Hike"


##
#  \brief The menu bar holds the File and Help menus, in this order.
#
# @param window         main window under test
#
def test_menus_exist(window):
    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == ["&File", "&Help"]


##
#  \brief The status bar shows "Ready" after start-up.
#
# @param window         main window under test
#
def test_status_bar_ready(window):
    assert window.statusBar().currentMessage() == "Ready"


##
#  \brief The "About" text gives the application version and Qt binding.
#
# @param window         main window under test
#
def test_about_text_mentions_versions(window):
    text = window.about_text()
    assert __version__ in text
    assert QT_API in text
