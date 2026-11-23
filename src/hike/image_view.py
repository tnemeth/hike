# View of the underlay image alone, shown beside the map while the
# calibration pairs are entered (decision D16).
#
# The scene uses image pixel coordinates. The view pans and zooms on its
# own, independently of the map.

from hike.map_view import CLICK_TOLERANCE, WHEEL_STEP, _event_pos
from hike.qt import QtCore, QtGui, QtWidgets, Signal
from hike.underlay import IMAGE_MARKER_COLOR, make_marker

Qt = QtCore.Qt

# Zoom factor of one wheel notch.
ZOOM_STEP = 1.25
# Zoom limits, relative to the scale fitting the whole image.
MIN_ZOOM = 0.25
MAX_ZOOM = 64.0
# Margin around the image allowed while panning, in image sizes.
PAN_MARGIN = 1.0


##
#  \brief Image view: pan by dragging, zoom with the wheel, click to pick a point.
#
#       The scene is in image pixels, with a margin of one image size around
#       the image for panning. Numbered markers show the image points of the
#       pairs and of the pending pair.
#
class ImageView(QtWidgets.QGraphicsView):
    ## Emitted with the image point (u, v), in pixels, of a left click
    #  without drag.
    clicked = Signal(float, float)
    ## Emitted with the image point (u, v), in pixels, of a Ctrl + left
    #  click without drag (shortcut starting a pair at that point).
    ctrl_clicked = Signal(float, float)

    ##
    #  \brief Create the view.
    #
    #       Scroll bars are hidden and the view zooms without anchor, as the
    #       wheel handler keeps the cursor point itself. It follows the
    #       underlay's image_changed and changed signals, and shows the current
    #       image at once.
    #
    # @param underlay       UnderlayImage providing the image and its pairs
    # @param parent         parent widget
    #
    def __init__(self, underlay, parent=None):
        super().__init__(parent)
        self._underlay = underlay
        self._item = None
        self._markers = []
        self._fit_scale = 1.0
        self._needs_fit = False
        self._press_pos = None
        self._last_pos = None
        self._dragged = False
        self._wheel_accumulator = 0

        scene = QtWidgets.QGraphicsScene(self)
        scene.setBackgroundBrush(QtGui.QColor("#808080"))
        self.setScene(scene)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.NoAnchor)
        self.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        underlay.image_changed.connect(self._on_image_changed)
        underlay.changed.connect(self._refresh_markers)
        underlay.changed.connect(self._update_cursor)
        self._on_image_changed()

    # ----------------------------------------------------------------- state

    ##
    #  \brief Return the zoom relative to the scale fitting the image.
    #
    #       Divides the current view scale by the scale set by the last fit().
    #
    # @return               zoom, [MIN_ZOOM, MAX_ZOOM]; 1.0 shows the whole
    #                       image
    #
    def zoom(self):
        return self.transform().m11() / self._fit_scale

    ##
    #  \brief Return the marker items.
    #
    #       Returns a copy of the list: pairs first, then the pending point.
    #
    # @return               list of QGraphicsPathItem
    #
    def marker_items(self):
        return list(self._markers)

    ##
    #  \brief Convert a viewport point to image pixels.
    #
    #       Uses the inverse of the viewport transform, which includes both
    #       the zoom and the scroll offset.
    #
    # @param pos            QPointF in viewport pixels
    # @return               QPointF in image pixels
    #
    def to_image(self, pos):
        inverse, _ = self.viewportTransform().inverted()
        return inverse.map(QtCore.QPointF(pos))

    ##
    #  \brief Show the whole image.
    #
    #       Scales the image to fit the viewport and centres it; this scale
    #       becomes zoom 1.0. While the view is hidden or has no size, the fit
    #       is deferred to the next show or resize.
    #
    def fit(self):
        if self._item is None:
            return
        rect = self._item.boundingRect()
        viewport = self.viewport().rect()
        # A hidden view has no meaningful size yet: fit once it is shown.
        if not self.isVisible() or viewport.width() <= 1 or viewport.height() <= 1:
            self._needs_fit = True
            return
        self._needs_fit = False
        self._fit_scale = min(viewport.width() / rect.width(), viewport.height() / rect.height())
        self.setTransform(QtGui.QTransform.fromScale(self._fit_scale, self._fit_scale))
        self.centerOn(rect.center())

    # ---------------------------------------------------------------- events

    ##
    #  \brief Start a drag on left-button press.
    #
    #       Only records the press point: the move decides later whether it is
    #       a drag or a click. Other buttons go to the base class.
    #
    # @param event          mouse event
    #
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = _event_pos(event)
            self._last_pos = self._press_pos
            self._dragged = False
            event.accept()
            return
        super().mousePressEvent(event)

    ##
    #  \brief Pan the image while dragging.
    #
    #       The press becomes a drag once the cursor moves CLICK_TOLERANCE
    #       pixels (Manhattan distance); the cursor then shows a closed hand.
    #       Panning moves the hidden scroll bars by the cursor offset.
    #
    # @param event          mouse event
    #
    def mouseMoveEvent(self, event):
        pos = _event_pos(event)
        if self._press_pos is not None:
            if not self._dragged:
                moved = pos - self._press_pos
                if abs(moved.x()) + abs(moved.y()) >= CLICK_TOLERANCE:
                    self._dragged = True
                    self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragged:
                delta = pos - self._last_pos
                self._last_pos = pos
                horizontal = self.horizontalScrollBar()
                vertical = self.verticalScrollBar()
                horizontal.setValue(round(horizontal.value() - delta.x()))
                vertical.setValue(round(vertical.value() - delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    ##
    #  \brief End a drag, or report a click.
    #
    #       A left release without drag emits ctrl_clicked when Ctrl is held,
    #       clicked otherwise, with the image point. The cursor is then reset.
    #
    # @param event          mouse event
    #
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._press_pos is not None:
            if not self._dragged:
                point = self.to_image(_event_pos(event))
                if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self.ctrl_clicked.emit(point.x(), point.y())
                else:
                    self.clicked.emit(point.x(), point.y())
            self._press_pos = None
            self._last_pos = None
            self._dragged = False
            self._update_cursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    ##
    #  \brief Zoom with the mouse wheel, around the cursor.
    #
    #       Wheel deltas add up until a full notch, so touchpads work too. Each
    #       notch zooms by ZOOM_STEP, clamped to [MIN_ZOOM, MAX_ZOOM]. The
    #       view then scrolls so the image point under the cursor stays there.
    #
    # @param event          wheel event
    #
    def wheelEvent(self, event):
        angle = event.angleDelta()
        self._wheel_accumulator += angle.y() if angle.y() else angle.x()
        steps = int(self._wheel_accumulator / WHEEL_STEP)
        if steps and self._item is not None:
            self._wheel_accumulator -= steps * WHEEL_STEP
            pos = _event_pos(event)
            anchor = self.to_image(pos)
            current = self.zoom()
            target = min(MAX_ZOOM, max(MIN_ZOOM, current * ZOOM_STEP**steps))
            factor = target / current
            self.scale(factor, factor)
            # Scroll so that the image point under the cursor stays there.
            moved = self.viewportTransform().map(anchor) - pos
            horizontal = self.horizontalScrollBar()
            vertical = self.verticalScrollBar()
            horizontal.setValue(round(horizontal.value() + moved.x()))
            vertical.setValue(round(vertical.value() + moved.y()))
        event.accept()

    ##
    #  \brief Fit the image once the view gets a size.
    #
    #       Only applies a fit deferred while the view had no size; later
    #       resizes keep the current zoom.
    #
    # @param event          resize event
    #
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._needs_fit:
            self.fit()

    ##
    #  \brief Fit the image when the view is shown for the first time.
    #
    #       Applies a fit deferred while the view was hidden, as a hidden view
    #       has no meaningful size.
    #
    # @param event          show event
    #
    def showEvent(self, event):
        super().showEvent(event)
        if self._needs_fit:
            self.fit()

    # -------------------------------------------------------------- internals

    ##
    #  \brief Show the new image of the underlay, or none.
    #
    #       Replaces the pixmap item, sets the scene rectangle with its panning
    #       margin, fits the image and recreates the markers.
    #
    def _on_image_changed(self):
        scene = self.scene()
        if self._item is not None:
            scene.removeItem(self._item)
            self._item = None
        pixmap = self._underlay.pixmap()
        if pixmap is not None:
            self._item = QtWidgets.QGraphicsPixmapItem(pixmap)
            self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            scene.addItem(self._item)
            rect = self._item.boundingRect()
            margin_x = rect.width() * PAN_MARGIN
            margin_y = rect.height() * PAN_MARGIN
            self.setSceneRect(rect.adjusted(-margin_x, -margin_y, margin_x, margin_y))
            self.fit()
        self._refresh_markers()

    ##
    #  \brief Show a cross while an image click is expected, else the default cursor.
    #
    #       Leaves the closed hand alone during a drag; the release calls this
    #       again.
    #
    def _update_cursor(self):
        if self._dragged:
            return
        if self._underlay.is_picking():
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().unsetCursor()

    ##
    #  \brief Recreate the markers of the pairs and of the pending point.
    #
    #       Markers are labelled 1', 2', ... in pair order; the pending point
    #       takes the next number. No marker is shown without an image.
    #
    def _refresh_markers(self):
        scene = self.scene()
        for marker in self._markers:
            scene.removeItem(marker)
        self._markers = []
        if self._item is None:
            return
        points = [image_point for image_point, _ in self._underlay.pairs()]
        for number, (u, v) in enumerate(points, start=1):
            self._add_marker(f"{number}'", u, v)
        pending = self._underlay.pending()
        if pending is not None:
            self._add_marker(f"{len(points) + 1}'", *pending)

    ##
    #  \brief Add one marker.
    #
    #       The marker is a labelled cross that keeps its size whatever the
    #       zoom.
    #
    # @param label          marker text
    # @param u              image abscissa, pixels
    # @param v              image ordinate, pixels
    #
    def _add_marker(self, label, u, v):
        marker = make_marker(IMAGE_MARKER_COLOR, label)
        marker.setPos(u, v)
        self.scene().addItem(marker)
        self._markers.append(marker)

