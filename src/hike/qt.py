# Qt compatibility layer: PyQt6 first, PyQt5 as a fallback.
#
# Every module of the application imports Qt through this module only.
# The binding can be forced with the HIKE_QT_API environment variable
# ("pyqt6" or "pyqt5"); it must be set before the first import.
#
# Code is written with fully scoped enums (e.g. Qt.AlignmentFlag.AlignLeft),
# which both bindings accept.

import os

_REQUESTED_API = os.environ.get("HIKE_QT_API", "").strip().lower()

if _REQUESTED_API not in ("", "pyqt6", "pyqt5"):
    raise ImportError(f"Unsupported HIKE_QT_API value: {_REQUESTED_API!r}")

QT_API = ""

if _REQUESTED_API in ("", "pyqt6"):
    try:
        from PyQt6 import QtCore, QtGui, QtWidgets
        from PyQt6.QtCore import pyqtSignal as Signal
        from PyQt6.QtCore import pyqtSlot as Slot
        from PyQt6.QtGui import QAction, QActionGroup, QShortcut, QUndoCommand, QUndoStack

        QT_API = "pyqt6"
    except ImportError:
        if _REQUESTED_API == "pyqt6":
            raise

if not QT_API:
    from PyQt5 import QtCore, QtGui, QtWidgets
    from PyQt5.QtCore import pyqtSignal as Signal
    from PyQt5.QtCore import pyqtSlot as Slot
    from PyQt5.QtWidgets import QAction, QActionGroup, QShortcut, QUndoCommand, QUndoStack

    QT_API = "pyqt5"

QT_VERSION = QtCore.QT_VERSION_STR
BINDING_VERSION = QtCore.PYQT_VERSION_STR

__all__ = [
    "BINDING_VERSION",
    "QAction",
    "QActionGroup",
    "QShortcut",
    "QT_API",
    "QT_VERSION",
    "QUndoCommand",
    "QUndoStack",
    "QtCore",
    "QtGui",
    "QtWidgets",
    "Signal",
    "Slot",
    "exec_app",
    "qt_translations_path",
]


##
#  \brief Run the event loop of an application.
#
#       Hides the exec() / exec_() naming difference between the bindings.
#
# @param app            application whose event loop is started
# @return               exit code returned by the event loop
#
def exec_app(app):
    if QT_API == "pyqt6":
        return app.exec()
    return app.exec_()


##
#  \brief Return the directory holding Qt's own translation files.
#
#       Qt's translations (qtbase_*.qm) localise standard dialogs and
#       buttons. The lookup API differs between Qt 5 and Qt 6.
#
# @return               absolute path of the Qt translations directory
#
def qt_translations_path():
    info = QtCore.QLibraryInfo
    if QT_API == "pyqt6":
        return info.path(info.LibraryPath.TranslationsPath)
    return info.location(info.TranslationsPath)
