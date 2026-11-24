# Application start-up: QApplication, translations and main window.

import signal
import sys
from pathlib import Path

from hike.i18n import install_translators
from hike.main_window import MainWindow
from hike.qt import QtCore, QtGui, QtWidgets, exec_app

ICON_PATH = Path(__file__).resolve().parent / "icons" / "hike.svg"

# Base name of data/hike.desktop, which links windows to the desktop entry.
DESKTOP_FILE_NAME = "hike"

# Period of the timer that lets Python run its signal handlers, in ms.
SIGNAL_POLL_MS = 200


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
#  \brief Make Ctrl-C close the main window, and a second Ctrl-C kill Hike.
#
#       The first SIGINT closes the window like its close button: unsaved
#       changes are confirmed, then background tasks and temporary caches
#       are cleaned up. The default SIGINT action is restored before the
#       window closes, so a second Ctrl-C, for instance while the question
#       is shown, stops the process at once. If the close is cancelled, the
#       handler is installed again.
#
#       Python runs signal handlers only between its own bytecodes, never
#       while Qt's event loop waits. A timer with an empty slot gives control
#       back to Python regularly.
#
# @param app            QApplication that owns the timer
# @param window         main window closed by the first Ctrl-C
# @return               (timer, handler) pair, kept for the tests
#
def install_sigint_handler(app, window):
    def handler(signum, frame):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        if not window.close():
            signal.signal(signal.SIGINT, handler)

    signal.signal(signal.SIGINT, handler)

    timer = QtCore.QTimer(app)
    timer.timeout.connect(lambda: None)
    timer.start(SIGNAL_POLL_MS)
    return timer, handler


##
#  \brief Create the application objects and run the event loop.
#
#       Creates and sets up the QApplication, installs the translators, then
#       shows the main window. The translators are kept on the application
#       object so that they stay alive. Ctrl-C closes the window. The call
#       blocks until the last window closes.
#
# @param language       interface language code such as "fr"; None follows
#                       the user's languages, "en" disables translation
# @return               exit code of the Qt event loop
#
def run(language=None):
    app = QtWidgets.QApplication(sys.argv)
    setup_identity(app)

    # Translators must stay referenced while the application runs.
    app.hike_translators = install_translators(app, language)

    window = MainWindow()
    window.show()
    install_sigint_handler(app, window)
    return exec_app(app)
