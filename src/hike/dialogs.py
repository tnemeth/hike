# Small dialogs of the main window.

from pathlib import Path

from hike import geo
from hike.qt import QtCore, QtGui, QtWidgets
from hike.track import KINDS, OTHER, Mark

# Folder of the icons of the kinds of marks, one <kind>.svg each.
MARK_ICONS_DIR = Path(__file__).resolve().parent / "icons" / "marks"
_icons = {}


##
#  \brief Return the icon of a kind of mark.
#
#       Icons are loaded once, then kept.
#
# @param kind           key of hike.track.KINDS; an unknown one counts as
#                       OTHER
# @return               QIcon
#
def mark_icon(kind):
    kind = kind if kind in KINDS else OTHER
    if kind not in _icons:
        _icons[kind] = QtGui.QIcon(str(MARK_ICONS_DIR / f"{kind}.svg"))
    return _icons[kind]


##
#  \brief Return the translated label of a kind of mark.
#
#       The table is built at each call, so that it follows the installed
#       translators. Each text appears literally in a translate() call,
#       where pylupdate6 finds it.
#
# @param kind           key of hike.track.KINDS; an unknown one counts as
#                       OTHER
# @return               label in the interface language
#
def kind_label(kind):
    translate = QtCore.QCoreApplication.translate
    labels = {
        "pass": translate("Kinds", "Pass"),
        "summit": translate("Kinds", "Summit"),
        "crossing": translate("Kinds", "Crossing"),
        "bridge": translate("Kinds", "Bridge"),
        "water": translate("Kinds", "Drinking water"),
        "shelter": translate("Kinds", "Hut, shelter"),
        "viewpoint": translate("Kinds", "Viewpoint"),
        "parking": translate("Kinds", "Parking"),
        "campsite": translate("Kinds", "Campsite"),
        "danger": translate("Kinds", "Danger"),
        "other": translate("Kinds", "Other"),
    }
    return labels.get(kind, labels[OTHER])


##
#  \brief Dialog asking for the name and kind of a marked point.
#
class MarkDialog(QtWidgets.QDialog):
    ##
    #  \brief Build the dialog, pre-filled with a mark.
    #
    # @param title          window title
    # @param mark           initial hike.track.Mark, or None for an empty
    #                       name and the kind OTHER
    # @param parent         parent widget
    #
    def __init__(self, title, mark=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        mark = mark or Mark()

        self.name_edit = QtWidgets.QLineEdit(mark.name, self)
        self.kind_box = QtWidgets.QComboBox(self)
        for kind in KINDS:
            self.kind_box.addItem(mark_icon(kind), kind_label(kind), kind)
        self.kind_box.setCurrentIndex(max(0, self.kind_box.findData(mark.kind)))

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QtWidgets.QFormLayout(self)
        form.addRow(self.tr("Name:"), self.name_edit)
        form.addRow(self.tr("Type:"), self.kind_box)
        form.addRow(buttons)
        self.name_edit.setFocus()

    ##
    #  \brief Return the mark entered.
    #
    # @return               hike.track.Mark
    #
    def mark(self):
        return Mark(self.name_edit.text().strip(), self.kind_box.currentData())


##
#  \brief Dialog asking for coordinates and a zoom level.
#
#       Spin boxes limit the latitude to the Web Mercator range, the longitude
#       to [-180, 180] and the zoom to the levels the map supports.
#
class GoToDialog(QtWidgets.QDialog):
    ##
    #  \brief Build the dialog, pre-filled with the current view.
    #
    #       Coordinates show six decimals with a degree suffix. OK accepts the
    #       dialog and Cancel rejects it.
    #
    # @param lat           initial latitude, degrees
    # @param lon            initial longitude, degrees
    # @param zoom           initial zoom level, [geo.MIN_ZOOM, geo.MAX_ZOOM]
    # @param parent         parent widget
    #
    def __init__(self, lat, lon, zoom, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Go to coordinates"))

        self.lat_box = QtWidgets.QDoubleSpinBox(self)
        self.lat_box.setRange(-geo.MAX_LATITUDE, geo.MAX_LATITUDE)
        self.lat_box.setDecimals(6)
        self.lat_box.setSuffix(" °")
        self.lat_box.setValue(lat)

        self.lon_box = QtWidgets.QDoubleSpinBox(self)
        self.lon_box.setRange(-180.0, 180.0)
        self.lon_box.setDecimals(6)
        self.lon_box.setSuffix(" °")
        self.lon_box.setValue(lon)

        self.zoom_box = QtWidgets.QSpinBox(self)
        self.zoom_box.setRange(geo.MIN_ZOOM, geo.MAX_ZOOM)
        self.zoom_box.setValue(zoom)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QtWidgets.QFormLayout(self)
        form.addRow(self.tr("Latitude:"), self.lat_box)
        form.addRow(self.tr("Longitude:"), self.lon_box)
        form.addRow(self.tr("Zoom:"), self.zoom_box)
        form.addRow(buttons)

    ##
    #  \brief Return the values entered.
    #
    #       Reads the spin boxes as they are; the caller checks whether the
    #       dialog was accepted.
    #
    # @return               (lat, lon, zoom)
    #
    def values(self):
        return self.lat_box.value(), self.lon_box.value(), self.zoom_box.value()


##
#  \brief File dialog choosing where to export the GPX file.
#
#       It adds an "Include waypoints" option. The Qt dialog is used instead
#       of the native one, so that the option can be added below the file list.
#
class GpxFileDialog(QtWidgets.QFileDialog):
    ##
    #  \brief Build the dialog.
    #
    #       It saves files filtered on *.gpx, adds the .gpx suffix when missing
    #       and preselects the proposed path. The checkbox goes on a new row
    #       of the dialog's grid layout.
    #
    # @param path          proposed file path
    # @param waypoints      initial state of the "Include waypoints" option
    # @param parent         parent widget
    #
    def __init__(self, path, waypoints=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Export GPX"))
        self.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        self.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptSave)
        self.setNameFilter(self.tr("GPX files (*.gpx)"))
        self.setDefaultSuffix("gpx")
        self.selectFile(str(path))

        self.waypoints_box = QtWidgets.QCheckBox(self.tr("Include waypoints"), self)
        self.waypoints_box.setToolTip(self.tr("Also write each waypoint as a GPX wpt element"))
        self.waypoints_box.setChecked(waypoints)
        layout = self.layout()
        if isinstance(layout, QtWidgets.QGridLayout):
            layout.addWidget(self.waypoints_box, layout.rowCount(), 0, 1, -1)
        elif layout is not None:
            layout.addWidget(self.waypoints_box)

    ##
    #  \brief Return the chosen file.
    #
    #       Only the first selected file counts; the dialog selects a single one.
    #
    # @return              path (str), empty when none is selected
    #
    def path(self):
        files = self.selectedFiles()
        return files[0] if files else ""

    ##
    #  \brief Tell whether the waypoints are to be exported.
    #
    #       Reads the state of the "Include waypoints" checkbox.
    #
    # @return              True when "Include waypoints" is checked
    #
    def include_waypoints(self):
        return self.waypoints_box.isChecked()
