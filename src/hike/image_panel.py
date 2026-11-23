# Side panel controlling the underlay image: control point pairs, preview,
# merge, stacking and manual retouch (requirements F9 to F12, decision D16).

from hike import geo
from hike.qt import QAction, QtCore, QtWidgets

Qt = QtCore.Qt

# Mouse wheel adjustments in "advanced" mode, per wheel notch.
WHEEL_SCALE_FACTOR = 1.02
WHEEL_ROTATION = 0.5


##
#  \brief Dock widget editing the calibration of the underlay image.
#
#       It lists the control point pairs and holds the preview, merge,
#       stacking and advanced retouch controls. The widgets follow the
#       underlay's changed signal.
#
class ImagePanel(QtWidgets.QDockWidget):
    ##
    #  \brief Build the panel.
    #
    #       Wires the widgets to the underlay setters, installs the wheel
    #       handler on the map view and fills the widgets once.
    #
    # @param underlay       UnderlayImage to control
    # @param map_view       MapView showing the merged image
    # @param parent         parent widget
    #
    def __init__(self, underlay, map_view, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Image"))
        self.setObjectName("image_panel")
        self._underlay = underlay
        self._map_view = map_view

        self.preview_action = QAction(self.tr("&Preview"), self)
        self.preview_action.setCheckable(True)
        self.preview_action.setToolTip(
            self.tr("Show the calibrated image on the map while editing the pairs")
        )
        self.preview_action.toggled.connect(self._underlay.set_preview)

        self.merge_action = QAction(self.tr("&Merge image with map"), self)
        self.merge_action.setCheckable(True)
        self.merge_action.setToolTip(
            self.tr("Put the calibrated image on the map; press again to edit the pairs")
        )
        self.merge_action.toggled.connect(self._underlay.set_merged)

        self.preview_action.setIconText(self.tr("Preview"))
        self.merge_action.setIconText(self.tr("Merge"))
        self.preview_button = self._tool_button(self.preview_action)
        self.merge_button = self._tool_button(self.merge_action)

        self.above_box = QtWidgets.QCheckBox(self.tr("Image above map"))
        self.above_box.toggled.connect(self._underlay.set_above)

        self.pair_list = QtWidgets.QListWidget()
        self.add_pair_button = QtWidgets.QPushButton(self.tr("Add pair"))
        self.add_pair_button.setToolTip(
            self.tr(
                "Click a point on the image, then the same place on the map. "
                "Shortcut: Ctrl + click on the image."
            )
        )
        self.add_pair_button.clicked.connect(self._underlay.begin_pair)
        self.cancel_button = QtWidgets.QPushButton(self.tr("Cancel"))
        self.cancel_button.setToolTip(self.tr("Cancel the pair being entered (Esc)"))
        self.cancel_button.clicked.connect(self._underlay.cancel_pair)
        self.remove_pair_button = QtWidgets.QPushButton(self.tr("Remove"))
        self.remove_pair_button.clicked.connect(self._remove_selected_pair)
        self.clear_pairs_button = QtWidgets.QPushButton(self.tr("Clear"))
        self.clear_pairs_button.clicked.connect(self._underlay.clear_pairs)
        self.fit_label = QtWidgets.QLabel()
        self.fit_label.setWordWrap(True)
        self.hint_label = QtWidgets.QLabel()
        self.hint_label.setWordWrap(True)

        self.advanced_box = QtWidgets.QCheckBox(self.tr("Advanced"))
        self.advanced_box.setToolTip(
            self.tr(
                "Retouch the merged image by hand: drag it, Ctrl + wheel to scale, "
                "Shift + wheel to rotate"
            )
        )
        self.advanced_box.toggled.connect(self._underlay.set_advanced)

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

        modes = QtWidgets.QHBoxLayout()
        modes.addWidget(self.preview_button)
        modes.addWidget(self.merge_button)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.add_pair_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.remove_pair_button)
        buttons.addWidget(self.clear_pairs_button)

        form = QtWidgets.QFormLayout()
        form.addRow(self.tr("Scale:"), self.scale_box)
        form.addRow(self.tr("Rotation:"), self.rotation_box)
        self.advanced_group = QtWidgets.QWidget()
        self.advanced_group.setLayout(form)
        self.advanced_group.setVisible(False)

        layout = QtWidgets.QVBoxLayout()
        layout.addWidget(QtWidgets.QLabel(self.tr("Control point pairs:")))
        layout.addWidget(self.pair_list)
        layout.addLayout(buttons)
        layout.addWidget(self.fit_label)
        layout.addWidget(self.hint_label)
        layout.addLayout(modes)
        layout.addWidget(self.above_box)
        layout.addWidget(self.advanced_box)
        layout.addWidget(self.advanced_group)
        layout.addStretch(1)

        body = QtWidgets.QWidget()
        body.setLayout(layout)
        self.setWidget(body)

        self._map_view.wheel_handler = self._on_wheel
        self._underlay.changed.connect(self.refresh)
        self._underlay.message.connect(self.hint_label.setText)
        self.refresh()

    ##
    #  \brief Create a text button driven by an action.
    #
    #       The button shows the short text (iconText) of the action.
    #
    # @param action         checkable QAction
    # @return               QToolButton
    #
    def _tool_button(self, action):
        button = QtWidgets.QToolButton()
        button.setDefaultAction(action)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        button.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed
        )
        return button

    ##
    #  \brief Update every widget from the underlay state.
    #
    #       Sets check states, enables controls, rebuilds the pair list and
    #       the fit text. The scale and rotation fields are set with their
    #       signals blocked, so that no retouch is applied.
    #
    def refresh(self):
        underlay = self._underlay
        loaded = underlay.has_image()
        editable = underlay.can_edit_pairs()
        calibrated = underlay.is_calibrated()

        # The underlay setters ignore unchanged values: no signal loop.
        self.preview_action.setChecked(underlay.is_preview())
        self.preview_action.setEnabled(editable and calibrated)
        self.merge_action.setChecked(underlay.is_merged())
        self.merge_action.setEnabled(loaded and calibrated)

        self.above_box.setChecked(underlay.is_above())
        self.advanced_box.setChecked(underlay.is_advanced())
        self.above_box.setEnabled(loaded)
        self.advanced_box.setEnabled(loaded)

        self.add_pair_button.setEnabled(editable and not underlay.is_picking())
        self.cancel_button.setEnabled(underlay.is_picking())
        self.remove_pair_button.setEnabled(editable and bool(underlay.pairs()))
        self.clear_pairs_button.setEnabled(editable and bool(underlay.pairs()))
        self.pair_list.setEnabled(editable)

        self.advanced_group.setVisible(underlay.is_advanced())
        self.advanced_group.setEnabled(underlay.can_retouch())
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
    #       Gives the pair count, the fit kind (similarity for two pairs, affine
    #       above) and the residual in metres, or what is missing. It warns when
    #       a manual retouch would be lost by changing the pairs.
    #
    # @return               text for the fit label
    #
    def _fit_text(self):
        underlay = self._underlay
        count = len(underlay.pairs())
        if not underlay.has_image():
            return self.tr("No image loaded.")
        if not underlay.is_calibrated():
            return self.tr("Add at least two pairs to calibrate the image.")
        kind = self.tr("similarity") if count == 2 else self.tr("affine")
        text = self.tr("{0} pairs, {1} fit, residual {2:.1f} m").format(
            count, kind, underlay.residual_metres()
        )
        if underlay.is_retouched():
            text += "\n" + self.tr(
                "Retouched by hand: changing the pairs will discard the retouch."
            )
        return text

    ##
    #  \brief Apply the scale and rotation fields to the image.
    #
    #       The underlay keeps the image centre in place and ignores the call
    #       when no retouch is allowed.
    #
    def _apply_scale_rotation(self):
        self._underlay.set_scale_rotation(self.scale_box.value(), self.rotation_box.value())

    ##
    #  \brief Remove the pair selected in the list.
    #
    #       Does nothing without a selection. The list row is the pair index.
    #
    def _remove_selected_pair(self):
        row = self.pair_list.currentRow()
        if row >= 0:
            self._underlay.remove_pair(row)

    ##
    #  \brief Scale or rotate the merged image with the wheel ("advanced" mode).
    #
    #       Ctrl + wheel scales and Shift + wheel rotates, around the cursor.
    #       Other wheel events, or when no retouch is allowed, are left to the
    #       map for zooming.
    #
    # @param steps          wheel notches (positive: away from the user)
    # @param modifiers      keyboard modifiers held
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               True when the event was used
    #
    def _on_wheel(self, steps, modifiers, x, y):
        if not self._underlay.can_retouch():
            return False
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            self._underlay.scale_rotate_about(WHEEL_SCALE_FACTOR**steps, 0.0, x, y)
            return True
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            self._underlay.scale_rotate_about(1.0, WHEEL_ROTATION * steps, x, y)
            return True
        return False
