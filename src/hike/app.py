# Application start-up: QApplication, translations and main window.

import sys

from hike.i18n import install_translators
from hike.main_window import MainWindow
from hike.qt import QtWidgets, exec_app


##
#  \brief Create the application objects and run the event loop.
#
#       Creates the QApplication, installs the translators, then shows the main
#       window. The translators are kept on the application object so that
#       they stay alive. The call blocks until the last window closes.
#
# @param language       interface language code such as "fr"; None selects
#                       the system locale, "en" disables translation
# @return               exit code of the Qt event loop
#
def run(language=None):
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Hike")
    app.setOrganizationName("Hike")

    # Translators must stay referenced while the application runs.
    app.hike_translators = install_translators(app, language)

    window = MainWindow()
    window.show()
    return exec_app(app)
