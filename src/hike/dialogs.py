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
