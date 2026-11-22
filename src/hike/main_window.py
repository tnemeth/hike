# Main application window.

from hike import __version__
from hike.qt import BINDING_VERSION, QT_API, QT_VERSION, QAction, QtCore, QtGui, QtWidgets


##
#  \brief Main window: menus, main toolbar, status bar and central area.
#
#       The central area is a placeholder until the map view is added
#       (lot 2). The main toolbar is empty until map actions exist.
#
class MainWindow(QtWidgets.QMainWindow):
    ##
    #  \brief Build the window and its static user interface.
    #
    # @param parent         parent widget, or None for a top-level window
    #
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hike")
        self.resize(1024, 768)

        self._create_actions()
        self._create_menus()
        self._create_toolbar()
        self._create_central_widget()
        self.statusBar().showMessage(self.tr("Ready"))

    ##
    #  \brief Create the window actions.
    #
    def _create_actions(self):
        self.quit_action = QAction(self.tr("&Quit"), self)
        self.quit_action.setShortcut(QtGui.QKeySequence.StandardKey.Quit)
        self.quit_action.triggered.connect(self.close)

        self.about_action = QAction(self.tr("&About Hike"), self)
        self.about_action.triggered.connect(self.show_about)

    ##
    #  \brief Create the menu bar.
    #
    def _create_menus(self):
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        file_menu.addAction(self.quit_action)

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        help_menu.addAction(self.about_action)

    ##
    #  \brief Create the main toolbar.
    #
    def _create_toolbar(self):
        self.main_toolbar = self.addToolBar(self.tr("Main"))
        self.main_toolbar.setObjectName("main_toolbar")

    ##
    #  \brief Create the central placeholder widget.
    #
    def _create_central_widget(self):
        placeholder = QtWidgets.QLabel(self.tr("The map will be displayed here."))
        placeholder.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setCentralWidget(placeholder)

    ##
    #  \brief Show the "About" dialog with version information.
    #
    def show_about(self):
        QtWidgets.QMessageBox.about(self, self.tr("About Hike"), self.about_text())

    ##
    #  \brief Build the text of the "About" dialog.
    #
    # @return               application, Qt and binding versions
    #
    def about_text(self):
        return self.tr("Hike {0}\nQt {1}, {2} {3}").format(
            __version__, QT_VERSION, QT_API, BINDING_VERSION
        )
