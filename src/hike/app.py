# Application start-up: QApplication, translations and main window.

import sys
from pathlib import Path

from hike.i18n import install_translators
from hike.main_window import MainWindow
from hike.qt import QtGui, QtWidgets, exec_app

ICON_PATH = Path(__file__).resolve().parent / "icons" / "hike.svg"

# Base name of data/hike.desktop, which links windows to the desktop entry.
DESKTOP_FILE_NAME = "hike"


##
#  \brief Give the application its name, icon and desktop entry.
#
#       The desktop file name lets Wayland compositors show the icon and name
#       of data/hike.desktop for the windows. The icon stays empty when Qt
#       has no SVG support.
#
# @param app            QApplication to set up
#
def setup_identity(app):
    app.setApplicationName("Hike")
    app.setOrganizationName("Hike")
    app.setDesktopFileName(DESKTOP_FILE_NAME)
    app.setWindowIcon(QtGui.QIcon(str(ICON_PATH)))


##
#  \brief Create the application objects and run the event loop.
#
#       Creates and sets up the QApplication, installs the translators, then
#       shows the main window. The translators are kept on the application
#       object so that they stay alive. The call blocks until the last window
#       closes.
#
# @param language       interface language code such as "fr"; None selects
#                       the system locale, "en" disables translation
# @return               exit code of the Qt event loop
#
def run(language=None):
    app = QtWidgets.QApplication(sys.argv)
    setup_identity(app)

    # Translators must stay referenced while the application runs.
    app.hike_translators = install_translators(app, language)

    window = MainWindow()
    window.show()
    return exec_app(app)
