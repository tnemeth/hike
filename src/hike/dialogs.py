# Small dialogs of the main window.

from hike import geo
from hike.qt import QtWidgets


##
#  \brief Dialog asking for coordinates and a zoom level (requirement F3).
#
class GoToDialog(QtWidgets.QDialog):
    ##
    #  \brief Build the dialog, pre-filled with the current view.
    #
    # @param lat            initial latitude, degrees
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
    # @return               (lat, lon, zoom)
    #
    def values(self):
        return self.lat_box.value(), self.lon_box.value(), self.zoom_box.value()


##
#  \brief File dialog choosing where to export the GPX file, with an
#         "Include waypoints" option (requirement F25).
#
#       The Qt dialog is used instead of the native one, so that the option
#       can be added below the file list.
#
class GpxFileDialog(QtWidgets.QFileDialog):
    ##
    #  \brief Build the dialog.
    #
    # @param path           proposed file path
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
    # @return               path (str), empty when none is selected
    #
    def path(self):
        files = self.selectedFiles()
        return files[0] if files else ""

    ##
    #  \brief Tell whether the waypoints are to be exported.
    #
    # @return               True when "Include waypoints" is checked
    #
    def include_waypoints(self):
        return self.waypoints_box.isChecked()
