# Qt compatibility layer: PyQt6 or PyQt5.
#
# Every module of the application imports Qt through this module only.
# The binding can be forced with the HIKE_QT_API environment variable
# ("pyqt6" or "pyqt5"); it must be set before the first import.
#
# Without a forced binding, PyQt6 is tried first and PyQt5 second, except in
# a Plasma 5 session (KDE_SESSION_VERSION=5): Plasma 5 brings its theme
# (Breeze style, palette, fonts) to Qt 5 applications only, so PyQt5 is
# tried first there.
#
# Code is written with fully scoped enums (e.g. Qt.AlignmentFlag.AlignLeft),
# which both bindings accept.

import os

_REQUESTED_API = os.environ.get("HIKE_QT_API", "").strip().lower()

if _REQUESTED_API not in ("", "pyqt6", "pyqt5"):
    raise ImportError(f"Unsupported HIKE_QT_API value: {_REQUESTED_API!r}")

if _REQUESTED_API:
    _API_ORDER = (_REQUESTED_API,)
elif os.environ.get("KDE_SESSION_VERSION") == "5":
    _API_ORDER = ("pyqt5", "pyqt6")
else:
    _API_ORDER = ("pyqt6", "pyqt5")

QT_API = ""

for _api in _API_ORDER:
    try:
        if _api == "pyqt6":
            from PyQt6 import QtCore, QtGui, QtWidgets
            from PyQt6.QtCore import pyqtSignal as Signal
            from PyQt6.QtCore import pyqtSlot as Slot
            from PyQt6.QtGui import QAction, QActionGroup, QShortcut, QUndoCommand, QUndoStack
        else:
            from PyQt5 import QtCore, QtGui, QtWidgets
            from PyQt5.QtCore import pyqtSignal as Signal
            from PyQt5.QtCore import pyqtSlot as Slot
            from PyQt5.QtWidgets import QAction, QActionGroup, QShortcut, QUndoCommand, QUndoStack
    except ImportError:
        if _api == _API_ORDER[-1]:
            raise
    else:
        QT_API = _api
        break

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
