# Slippy map view built on QGraphicsView (see D4).
#
# The scene uses world coordinates (see hike.geo): the whole map spans
# [0, TILE_SIZE] at any zoom level, and the view transform scales it by
# 2**zoom. Tiles of zoom z are scaled by 2**-z, so they show 1:1 on screen
# at their own zoom level. Later layers (underlay image, track) live in the
# same scene coordinates.

from hike import geo
from hike.qt import QtCore, QtGui, QtWidgets, Signal

Qt = QtCore.Qt

# Fraction of the viewport moved by one arrow key press.
KEY_PAN_FRACTION = 0.25
# Mouse travel (pixels, Manhattan distance) below which a press is a click.
CLICK_TOLERANCE = 4
# Angle delta of one standard mouse wheel notch.
WHEEL_STEP = 120
# Extra tiles kept around the visible area before being discarded.
TILE_MARGIN = 2
# Z values: tiles of the current zoom above those of the previous one.
Z_CURRENT_TILES = 0.0
Z_OLD_TILES = -1.0

ATTRIBUTION = "© OpenStreetMap contributors"


##
#  \brief Map view: OSM tiles, panning and zooming.
#
#       Panning: left-button drag or arrow keys. Zooming: mouse wheel
#       (centred on the cursor), "+" / "-" keys, or zoom_in() / zoom_out().
#
class MapView(QtWidgets.QGraphicsView):
    ## Emitted with the new zoom level after each zoom change.
    zoom_changed = Signal(int)
    ## Emitted with (lat, lon) when the mouse moves over the map.
    cursor_moved = Signal(float, float)
    ## Emitted after any change of centre or zoom.
    view_changed = Signal()
    ## Emitted with the world point (x, y) of a left click without drag.
    clicked = Signal(float, float)
    ## Emitted with the world point (x, y) of a right click.
    right_clicked = Signal(float, float)

    ##
    #  \brief Create the view.
    #
    # @param tile_loader    TileLoader providing the tiles
    # @param parent         parent widget
    #
    def __init__(self, tile_loader, parent=None):
        super().__init__(parent)
        self._loader = tile_loader
        self._zoom = 2
        self._center = QtCore.QPointF(geo.TILE_SIZE / 2.0, geo.TILE_SIZE / 2.0)
        self._tiles = {}
        self._drag_origin = None
        self._press_pos = None
        self._dragged = False
        self._wheel_accumulator = 0
        self._map_opacity = 1.0
        ## Callable (dx, dy) in world units replacing panning while dragging,
        #  or None to pan the map.
        self.drag_handler = None
        ## Callable (steps, modifiers, x, y) → bool, given wheel events with
        #  Ctrl or Shift held; returning True consumes the event.
        self.wheel_handler = None
        ## Callable (x, y) in world units, called on a left-button press. It
        #  returns a gesture object taking over the drag, or None to keep
        #  the normal behaviour. A gesture has move(x, y), called with the
        #  world position of the cursor while dragging, and release(),
        #  called when the button is released. A press taken by a gesture
        #  never emits clicked. An optional "cursor" attribute (cursor
        #  shape or QCursor) is shown while dragging, instead of the
        #  closed hand.
        self.press_handler = None
        ## Callable (x, y) in world units, called when the mouse moves
        #  without a drag. It returns the cursor (shape or QCursor) to show
        #  there, or None for the default cursor.
        self.hover_handler = None
        self._gesture = None

        scene = QtWidgets.QGraphicsScene(self)
        scene.setBackgroundBrush(QtGui.QColor("#e0dfdf"))
        self.setScene(scene)

        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QtWidgets.QGraphicsView.ViewportAnchor.NoAnchor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._attribution = QtWidgets.QLabel(ATTRIBUTION, self.viewport())
        self._attribution.setStyleSheet(
            "background: rgba(255, 255, 255, 180); color: #333; padding: 1px 4px;"
        )
        self._attribution.adjustSize()

        self._loader.tile_ready.connect(self._on_tile_ready)
        self._apply_view()

    # ----------------------------------------------------------------- state

    ##
    #  \brief Return the current zoom level.
    #
    # @return               zoom level, [geo.MIN_ZOOM, geo.MAX_ZOOM]
    #
    def zoom(self):
        return self._zoom

    ##
    #  \brief Return the geographic centre of the view.
    #
    # @return               (lat, lon) in degrees
    #
    def center(self):
        return geo.world_to_latlon(self._center.x(), self._center.y())

    ##
    #  \brief Return the world point at the centre of the view.
    #
    # @return               QPointF in world coordinates
    #
    def center_world(self):
        return QtCore.QPointF(self._center)

    ##
    #  \brief Centre the view on a place, optionally changing the zoom.
    #
    # @param lat            latitude in degrees, clamped to ±geo.MAX_LATITUDE
    # @param lon            longitude in degrees, [-180, 180]
    # @param zoom           new zoom level, [geo.MIN_ZOOM, geo.MAX_ZOOM];
    #                       None keeps the current one
    #
    def set_center(self, lat, lon, zoom=None):
        x, y = geo.latlon_to_world(lat, lon)
        self._center = self._clamped_world(QtCore.QPointF(x, y))
        if zoom is not None:
            self._set_zoom_value(zoom)
        self._apply_view()

    ##
    #  \brief Show a geographic rectangle as large as possible.
    #
    # @param south          south latitude, degrees
    # @param west           west longitude, degrees
    # @param north          north latitude, degrees (>= south)
    # @param east           east longitude, degrees (>= west)
    #
    def fit_bounds(self, south, west, north, east):
        left, bottom = geo.latlon_to_world(south, west)
        right, top = geo.latlon_to_world(north, east)
        viewport = self.viewport().rect()
        zoom = geo.fit_zoom(
            max(right - left, 1e-9),
            max(bottom - top, 1e-9),
            max(viewport.width(), 1),
            max(viewport.height(), 1),
        )
        self._center = self._clamped_world(
            QtCore.QPointF((left + right) / 2.0, (top + bottom) / 2.0)
        )
        self._set_zoom_value(zoom)
        self._apply_view()

    ##
    #  \brief Change the zoom level, keeping a viewport point fixed.
    #
    # @param zoom           new zoom level; clamped to the supported range
    # @param anchor         viewport point (QPointF) that keeps showing the
    #                       same place; None zooms around the view centre
    #
    def set_zoom(self, zoom, anchor=None):
        zoom = geo.clamp_zoom(zoom)
        if zoom == self._zoom:
            return
        if anchor is not None:
            world_anchor = self._viewport_to_world(anchor)
            offset = anchor - self._viewport_center()
            new_center = world_anchor - offset / geo.zoom_scale(zoom)
            self._center = self._clamped_world(new_center)
        self._set_zoom_value(zoom)
        self._apply_view()

    ##
    #  \brief Zoom in by one level around the view centre.
    #
    def zoom_in(self):
        self.set_zoom(self._zoom + 1)

    ##
    #  \brief Zoom out by one level around the view centre.
    #
    def zoom_out(self):
        self.set_zoom(self._zoom - 1)

    ##
    #  \brief Move the view by a number of screen pixels.
    #
    # @param dx             horizontal move, pixels (positive: east)
    # @param dy             vertical move, pixels (positive: south)
    #
    def pan_pixels(self, dx, dy):
        scale = geo.zoom_scale(self._zoom)
        self._center = self._clamped_world(self._center + QtCore.QPointF(dx, dy) / scale)
        self._apply_view()

    ##
    #  \brief Set the opacity of the map tiles.
    #
    #       Lowering it lets the underlay image show through (F8).
    #
    # @param opacity        opacity, [0.0, 1.0]
    #
    def set_map_opacity(self, opacity):
        self._map_opacity = min(1.0, max(0.0, float(opacity)))
        for item in self._tiles.values():
            item.setOpacity(self._map_opacity)

    ##
    #  \brief Return the opacity of the map tiles.
    #
    # @return               opacity, [0.0, 1.0]
    #
    def map_opacity(self):
        return self._map_opacity

    ##
    #  \brief Return the world rectangle shown by the viewport.
    #
    # @return               (left, top, right, bottom) in world units
    #
    def visible_world_rect(self):
        return self._visible_world_rect()

    ##
    #  \brief Return the tiles held by the scene.
    #
    # @return               set of (zoom, x, y) keys
    #
    def tile_keys(self):
        return set(self._tiles)

    # ---------------------------------------------------------------- events

    ##
    #  \brief Start a drag on left-button press.
    #
    #       The press_handler, if any, may take the drag over with a gesture.
    #
    # @param event          mouse event
    #
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = _event_pos(event)
            self._press_pos = self._drag_origin
            self._dragged = False
            self._gesture = None
            if self.press_handler is not None:
                world = self._viewport_to_world(self._press_pos)
                self._gesture = self.press_handler(world.x(), world.y())
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        super().mousePressEvent(event)

    ##
    #  \brief Drag (pan, gesture or drag_handler), update the hover cursor
    #         and report the cursor position.
    #
    #       A move shorter than CLICK_TOLERANCE pixels from the press does
    #       not start a drag, so a slightly shaky click stays a click.
    #
    # @param event          mouse event
    #
    def mouseMoveEvent(self, event):
        pos = _event_pos(event)
        world = self._viewport_to_world(pos)
        if self._drag_origin is not None:
            if not self._dragged:
                moved = pos - self._press_pos
                if abs(moved.x()) + abs(moved.y()) >= CLICK_TOLERANCE:
                    self._dragged = True
                    cursor = getattr(self._gesture, "cursor", None)
                    self._set_cursor(cursor or Qt.CursorShape.ClosedHandCursor)
            if self._dragged:
                delta = pos - self._drag_origin
                self._drag_origin = pos
                if self._gesture is not None:
                    self._gesture.move(world.x(), world.y())
                elif self.drag_handler is not None:
                    scale = geo.zoom_scale(self._zoom)
                    self.drag_handler(delta.x() / scale, delta.y() / scale)
                else:
                    self.pan_pixels(-delta.x(), -delta.y())
        else:
            self._update_hover_cursor(world)
        world = self._viewport_to_world(pos)
        self.cursor_moved.emit(*geo.world_to_latlon(world.x(), world.y()))
        super().mouseMoveEvent(event)

    ##
    #  \brief End a drag or a gesture, or report a click, on button release.
    #
    # @param event          mouse event
    #
    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_origin is not None:
            gesture, self._gesture = self._gesture, None
            if gesture is not None:
                gesture.release()
            elif not self._dragged:
                world = self._viewport_to_world(_event_pos(event))
                self.clicked.emit(world.x(), world.y())
            self._drag_origin = None
            self._press_pos = None
            self._dragged = False
            self._update_hover_cursor(self._viewport_to_world(_event_pos(event)))
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            world = self._viewport_to_world(_event_pos(event))
            self.right_clicked.emit(world.x(), world.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    ##
    #  \brief Zoom with the mouse wheel, centred on the cursor.
    #
    #       High-resolution wheels send small deltas: they are accumulated
    #       until a full notch is reached.
    #
    # @param event          wheel event
    #
    def wheelEvent(self, event):
        modifiers = event.modifiers()
        special = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        angle = event.angleDelta()
        # Some platforms turn Shift + wheel into a horizontal scroll.
        delta = angle.y() if angle.y() else angle.x()
        self._wheel_accumulator += delta
        steps = int(self._wheel_accumulator / WHEEL_STEP)
        if steps:
            self._wheel_accumulator -= steps * WHEEL_STEP
            pos = _event_pos(event)
            handled = False
            if self.wheel_handler is not None and modifiers & special:
                world = self._viewport_to_world(pos)
                handled = self.wheel_handler(steps, modifiers, world.x(), world.y())
            if not handled:
                self.set_zoom(self._zoom + steps, pos)
        event.accept()

    ##
    #  \brief Pan with the arrow keys, zoom with "+" and "-".
    #
    # @param event          key event
    #
    def keyPressEvent(self, event):
        key = event.key()
        step_x = self.viewport().width() * KEY_PAN_FRACTION
        step_y = self.viewport().height() * KEY_PAN_FRACTION
        moves = {
            Qt.Key.Key_Left: (-step_x, 0),
            Qt.Key.Key_Right: (step_x, 0),
            Qt.Key.Key_Up: (0, -step_y),
            Qt.Key.Key_Down: (0, step_y),
        }
        if key in moves:
            self.pan_pixels(*moves[key])
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_in()
        elif key == Qt.Key.Key_Minus:
            self.zoom_out()
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    ##
    #  \brief Keep the centre and refresh tiles when the view is resized.
    #
    # @param event          resize event
    #
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_attribution()
        self._apply_view()

    # -------------------------------------------------------------- internals

    ##
    #  \brief Store a new zoom level and announce it.
    #
    # @param zoom           zoom level; clamped to the supported range
    #
    def _set_zoom_value(self, zoom):
        zoom = geo.clamp_zoom(zoom)
        if zoom != self._zoom:
            self._zoom = zoom
            self.zoom_changed.emit(zoom)

    ##
    #  \brief Apply centre and zoom to the view transform, then load tiles.
    #
    #       The view's scene rectangle follows the centre and is twice the
    #       viewport size, so centerOn() is exact at every zoom level and
    #       scroll ranges stay small even at the deepest zoom.
    #
    def _apply_view(self):
        scale = geo.zoom_scale(self._zoom)
        rect = self.viewport().rect()
        half_w = max(rect.width(), 1) / scale
        half_h = max(rect.height(), 1) / scale
        left = self._center.x() - half_w
        top = self._center.y() - half_h
        self.setSceneRect(QtCore.QRectF(left, top, 2 * half_w, 2 * half_h))
        self.setTransform(QtGui.QTransform.fromScale(scale, scale))
        self.centerOn(self._center)
        self._update_tiles()
        self.view_changed.emit()

    ##
    #  \brief Show the cursor asked by the hover_handler for a world point.
    #
    # @param world          QPointF in world coordinates
    #
    def _update_hover_cursor(self, world):
        cursor = None
        if self.hover_handler is not None:
            cursor = self.hover_handler(world.x(), world.y())
        self._set_cursor(cursor)

    ##
    #  \brief Set the viewport cursor.
    #
    # @param cursor         cursor shape or QCursor; None restores the
    #                       default cursor
    #
    def _set_cursor(self, cursor):
        if cursor is None:
            self.viewport().unsetCursor()
        else:
            self.viewport().setCursor(cursor)

    ##
    #  \brief Keep a world point inside the map.
    #
    # @param point          QPointF in world coordinates
    # @return               QPointF limited to [0, TILE_SIZE] on both axes
    #
    def _clamped_world(self, point):
        size = float(geo.TILE_SIZE)
        return QtCore.QPointF(min(max(point.x(), 0.0), size), min(max(point.y(), 0.0), size))

    ##
    #  \brief Return the centre of the viewport, in viewport pixels.
    #
    # @return               QPointF
    #
    def _viewport_center(self):
        rect = self.viewport().rect()
        return QtCore.QPointF(rect.width() / 2.0, rect.height() / 2.0)

    ##
    #  \brief Convert a viewport point to world coordinates.
    #
    #       Computed from the stored centre rather than from mapToScene(),
    #       which rounds to whole viewport pixels.
    #
    # @param pos            QPointF in viewport pixels
    # @return               QPointF in world coordinates
    #
    def _viewport_to_world(self, pos):
        offset = QtCore.QPointF(pos) - self._viewport_center()
        return self._center + offset / geo.zoom_scale(self._zoom)

    ##
    #  \brief Return the world rectangle shown by the viewport.
    #
    # @return               (left, top, right, bottom) in world units
    #
    def _visible_world_rect(self):
        rect = self.viewport().rect()
        half_w = rect.width() / 2.0 / geo.zoom_scale(self._zoom)
        half_h = rect.height() / 2.0 / geo.zoom_scale(self._zoom)
        cx, cy = self._center.x(), self._center.y()
        return cx - half_w, cy - half_h, cx + half_w, cy + half_h

    ##
    #  \brief Show cached tiles, request missing ones, drop distant ones.
    #
    #       Tiles of the previous zoom level stay underneath until the new
    #       ones arrive, so the map never goes blank while zooming.
    #
    def _update_tiles(self):
        zoom = self._zoom
        x0, y0, x1, y1 = geo.tile_range(*self._visible_world_rect(), zoom)
        wanted = [(zoom, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
        self._loader.set_wanted(wanted)

        for key in wanted:
            if key in self._tiles:
                continue
            data = self._loader.cached(*key)
            if data is not None:
                self._add_tile(key, data)
            else:
                self._loader.request(*key)

        for key, item in list(self._tiles.items()):
            tile_zoom, x, y = key
            if tile_zoom == zoom:
                item.setZValue(Z_CURRENT_TILES)
                far = (
                    x < x0 - TILE_MARGIN
                    or x > x1 + TILE_MARGIN
                    or y < y0 - TILE_MARGIN
                    or y > y1 + TILE_MARGIN
                )
            else:
                item.setZValue(Z_OLD_TILES)
                far = abs(tile_zoom - zoom) > 1
            if far:
                self.scene().removeItem(item)
                del self._tiles[key]

    ##
    #  \brief Add a tile image to the scene.
    #
    # @param key            (zoom, x, y)
    # @param data           PNG data (bytes)
    #
    def _add_tile(self, key, data):
        pixmap = QtGui.QPixmap()
        if not pixmap.loadFromData(data):
            return
        zoom, x, y = key
        left, top, size = geo.tile_world_rect(zoom, x, y)
        item = QtWidgets.QGraphicsPixmapItem(pixmap)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setPos(left, top)
        item.setScale(size / pixmap.width())
        item.setZValue(Z_CURRENT_TILES if zoom == self._zoom else Z_OLD_TILES)
        item.setOpacity(self._map_opacity)
        self.scene().addItem(item)
        self._tiles[key] = item

    ##
    #  \brief Show a downloaded tile if it is still useful.
    #
    # @param zoom           zoom level of the tile
    # @param x              tile column
    # @param y              tile row
    # @param data           PNG data (bytes)
    #
    def _on_tile_ready(self, zoom, x, y, data):
        key = (zoom, x, y)
        if zoom != self._zoom or key in self._tiles:
            return
        self._add_tile(key, data)

    ##
    #  \brief Keep the attribution label in the bottom-right corner.
    #
    def _place_attribution(self):
        label = self._attribution
        rect = self.viewport().rect()
        label.move(rect.width() - label.width(), rect.height() - label.height())


##
#  \brief Return the position of a mouse or wheel event in viewport pixels.
#
#       Qt 6 provides position(); Qt 5 provides pos() only.
#
# @param event          QMouseEvent or QWheelEvent
# @return               QPointF
#
def _event_pos(event):
    if hasattr(event, "position"):
        return QtCore.QPointF(event.position())
    return QtCore.QPointF(event.pos())
