# Side panel controlling the underlay image: lock, adjust mode, scale,
# rotation and control point pairs (requirements F9 to F12).

from hike import geo
from hike.qt import QtCore, QtWidgets

Qt = QtCore.Qt

# Mouse wheel adjustments in "Adjust" mode, per wheel notch.
WHEEL_SCALE_FACTOR = 1.02
WHEEL_ROTATION = 0.5


##
#  \brief Dock widget editing the calibration of the underlay image.
#
class ImagePanel(QtWidgets.QDockWidget):
    ##
    #  \brief Build the panel.
    #
    # @param underlay       UnderlayImage to control
    # @param map_view       MapView showing the image
    # @param parent         parent widget
    #
    def __init__(self, underlay, map_view, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Image"))
        self.setObjectName("image_panel")
        self._underlay = underlay
        self._map_view = map_view

        self.lock_box = QtWidgets.QCheckBox(self.tr("Lock image to map"))
        self.lock_box.toggled.connect(self._underlay.set_locked)

        self.adjust_button = QtWidgets.QPushButton(self.tr("Adjust with the mouse"))
        self.adjust_button.setCheckable(True)
        self.adjust_button.setToolTip(
            self.tr("Drag: move the image. Ctrl + wheel: scale. Shift + wheel: rotate.")
        )
        self.adjust_button.toggled.connect(self._set_adjust_mode)

        self.scale_box = QtWidgets.QDoubleSpinBox()
        self.scale_box.setRange(0.001, 100000.0)
        self.scale_box.setDecimals(3)
        self.scale_box.setSuffix(self.tr(" m/px"))
        self.scale_box.setKeyboardTracking(False)
        self.scale_box.valueChanged.connect(self._apply_scale_rotation)

        self.rotation_box = QtWidgets.QDoubleSpinBox()
        self.rotation_box.setRange(-180.0, 180.0)
        self.rotation_box.setDecimals(2)
        self.rotation_box.setSingleStep(0.1)
        self.rotation_box.setWrapping(True)
        self.rotation_box.setSuffix(" °")
        self.rotation_box.setKeyboardTracking(False)
        self.rotation_box.valueChanged.connect(self._apply_scale_rotation)

        self.pair_list = QtWidgets.QListWidget()
        self.add_pair_button = QtWidgets.QPushButton(self.tr("Add pair"))
        self.add_pair_button.clicked.connect(self._underlay.begin_pair)
        self.remove_pair_button = QtWidgets.QPushButton(self.tr("Remove"))
        self.remove_pair_button.clicked.connect(self._remove_selected_pair)
        self.clear_pairs_button = QtWidgets.QPushButton(self.tr("Clear"))
        self.clear_pairs_button.clicked.connect(self._underlay.clear_pairs)
        self.fit_label = QtWidgets.QLabel()
        self.fit_label.setWordWrap(True)
        self.hint_label = QtWidgets.QLabel()
        self.hint_label.setWordWrap(True)

        form = QtWidgets.QFormLayout()
        form.addRow(self.tr("Scale:"), self.scale_box)
        form.addRow(self.tr("Rotation:"), self.rotation_box)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.add_pair_button)
        buttons.addWidget(self.remove_pair_button)
        buttons.addWidget(self.clear_pairs_button)

        layout = QtWidgets.QVBoxLayout()
        layout.addWidget(self.lock_box)
        layout.addWidget(self.adjust_button)
        layout.addLayout(form)
        layout.addWidget(QtWidgets.QLabel(self.tr("Control point pairs:")))
        layout.addWidget(self.pair_list)
        layout.addLayout(buttons)
        layout.addWidget(self.fit_label)
        layout.addWidget(self.hint_label)
        layout.addStretch(1)

        body = QtWidgets.QWidget()
        body.setLayout(layout)
        self.setWidget(body)

        self._underlay.changed.connect(self.refresh)
        self._underlay.message.connect(self.hint_label.setText)
        self.refresh()

    ##
    #  \brief Update every widget from the underlay state.
    #
    def refresh(self):
        underlay = self._underlay
        loaded = underlay.has_image()
        editable = underlay.is_editable()

        self.lock_box.blockSignals(True)
        self.lock_box.setChecked(underlay.is_locked())
        self.lock_box.blockSignals(False)
        self.lock_box.setEnabled(loaded)

        if not editable and self.adjust_button.isChecked():
            self.adjust_button.setChecked(False)
        for widget in (
            self.adjust_button,
            self.scale_box,
            self.rotation_box,
            self.add_pair_button,
            self.remove_pair_button,
            self.clear_pairs_button,
        ):
            widget.setEnabled(editable)

        values = underlay.scale_rotation()
        if values is not None:
            for box, value in zip((self.scale_box, self.rotation_box), values, strict=True):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)

        self.pair_list.clear()
        for number, (image_point, world_point) in enumerate(underlay.pairs(), start=1):
            lat, lon = geo.world_to_latlon(*world_point)
            self.pair_list.addItem(
                f"{number}: ({image_point[0]:.0f}, {image_point[1]:.0f}) px → "
                f"{lat:.5f}°, {lon:.5f}°"
            )
        self.fit_label.setText(self._fit_text())

    ##
    #  \brief Describe the current calibration fit.
    #
    # @return               text for the fit label
    #
    def _fit_text(self):
        count = len(self._underlay.pairs())
        if not self._underlay.has_image():
            return self.tr("No image loaded.")
        if count < 2:
            return self.tr("Add at least two pairs to calibrate the image.")
        kind = self.tr("similarity") if count == 2 else self.tr("affine")
        residual = self._underlay.residual_metres()
        return self.tr("{0} pairs, {1} fit, residual {2:.1f} m").format(count, kind, residual)

    ##
    #  \brief Apply the scale and rotation fields to the image.
    #
    def _apply_scale_rotation(self):
        self._underlay.set_scale_rotation(self.scale_box.value(), self.rotation_box.value())

    ##
    #  \brief Remove the pair selected in the list.
    #
    def _remove_selected_pair(self):
        row = self.pair_list.currentRow()
        if row >= 0:
            self._underlay.remove_pair(row)

    ##
    #  \brief Turn the mouse "Adjust" mode on or off.
    #
    #       In this mode, dragging moves the image instead of the map, and
    #       Ctrl / Shift + wheel scale / rotate it around the cursor.
    #
    # @param enabled        True to adjust the image with the mouse
    #
    def _set_adjust_mode(self, enabled):
        if enabled:
            self._map_view.drag_handler = self._underlay.translate
            self._map_view.wheel_handler = self._on_wheel
        else:
            self._map_view.drag_handler = None
            self._map_view.wheel_handler = None

    ##
    #  \brief Scale or rotate the image with the wheel in "Adjust" mode.
    #
    # @param steps          wheel notches (positive: away from the user)
    # @param modifiers      keyboard modifiers held
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               True when the event was used
    #
    def _on_wheel(self, steps, modifiers, x, y):
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            self._underlay.scale_rotate_about(WHEEL_SCALE_FACTOR**steps, 0.0, x, y)
            return True
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            self._underlay.scale_rotate_about(1.0, WHEEL_ROTATION * steps, x, y)
            return True
        return False
