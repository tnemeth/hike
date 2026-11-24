# Track display and editing on the map.
#
# TrackLayer draws a Track in the map scene. TrackEditor turns mouse
# gestures into track operations, each one pushed to an undo stack.

from hike import geo
from hike.dialogs import MarkDialog, mark_icon
from hike.qt import QtCore, QtGui, QtWidgets, QUndoCommand, Signal
from hike.track import FAILED, IMPORTED, PENDING, ROUTED, STRAIGHT

Qt = QtCore.Qt

# Stacking order: above the map tiles, below the calibration markers.
Z_TRACK_LINE = 5.0
Z_TRACK_POINTS = 6.0
Z_MARKS = 6.3
Z_SELECTION = 6.6
Z_MARKER = 7.0
# Symbols of the marked points, screen pixels; a point of interest shows its
# symbol on a white badge.
SYMBOL_SIZE = 20
BADGE_RADIUS = 13
# Name labels: text colour, background opacity (0-255), longest name shown.
LABEL_COLOR = "#222222"
LABEL_ALPHA = 200
LABEL_MAX_LENGTH = 30
# Ring around the selected point.
SELECTION_COLOR = "#1f78b4"
SELECTION_WIDTH = 3
LINE_COLOR = "#e6550d"
LINE_WIDTH = 3
# Segment waiting for its route: dotted grey. No route found: dashed red.
PENDING_COLOR = "#7f7f7f"
FAILED_COLOR = "#d62728"
# Segment imported from a GPX file: solid blue.
IMPORTED_COLOR = "#3182bd"
# Waypoint disc radius, screen pixels.
POINT_RADIUS = 5
START_COLOR = "#2ca02c"
END_COLOR = "#d62728"
MIDDLE_COLOR = "#ffffff"
OUTLINE_COLOR = "#333333"
# Position marker shown while the elevation profile is hovered, screen pixels.
MARKER_RADIUS = 6
MARKER_WIDTH = 3
# Distance (screen pixels) within which a click hits a waypoint or segment.
PICK_TOLERANCE = 8
# Kinds of selected points.
WAYPOINT = "waypoint"
POI = "poi"
# Actions of the point menu.
NAME = "name"
UNNAME = "unname"
DELETE = "delete"


##
#  \brief Undoable change of a track, stored as two snapshots.
#
#       The change is already applied when the command is pushed, so the
#       first redo() does nothing.
#
class TrackCommand(QUndoCommand):
    ##
    #  \brief Create the command.
    #
    #       The command is marked as applied, so that the redo() call made by
    #       QUndoStack.push() leaves the track as it is.
    #
    # @param track          Track changed
    # @param text           operation name shown in the Edit menu
    # @param before         snapshot before the change
    # @param after          snapshot after the change
    #
    def __init__(self, track, text, before, after):
        super().__init__(text)
        self._track = track
        self._before = before
        self._after = after
        self._applied = True

    ##
    #  \brief Apply the change again.
    #
    #       The first call, made by the push, only clears the "applied" flag.
    #       Later calls restore the "after" snapshot, which notifies the
    #       track subscribers.
    #
    def redo(self):
        if self._applied:
            self._applied = False
            return
        self._track.restore(self._after)

    ##
    #  \brief Revert the change.
    #
    #       Restores the "before" snapshot, which notifies the track
    #       subscribers (the layer then redraws).
    #
    def undo(self):
        self._track.restore(self._before)


##
#  \brief Draws a track in the map scene.
#
#       Items are rebuilt after every change of the track.
#
class TrackLayer(QtCore.QObject):
    ##
    #  \brief Create the layer and draw the track.
    #
    #       The layer subscribes to the track, so that every later change
    #       rebuilds its items.
    #
    # @param track          Track to draw
    # @param scene          QGraphicsScene of the map view
    # @param parent         parent QObject
    #
    def __init__(self, track, scene, parent=None):
        super().__init__(parent)
        self._track = track
        self._scene = scene
        self._items = []
        self._lines = []
        self._discs = []
        self._symbols = []
        self._labels = []
        self._pois = []
        self._selection = None
        ## Position marker (QGraphicsEllipseItem), hidden until show_marker().
        self.marker = _make_marker()
        self.marker.hide()
        scene.addItem(self.marker)
        ## Ring around the selected point, hidden without selection.
        self.ring = _make_ring()
        self.ring.hide()
        scene.addItem(self.ring)
        track.subscribe(self.refresh)
        self.refresh()

    ##
    #  \brief Show which point is selected.
    #
    # @param selection      (WAYPOINT or POI, index), or None
    #
    def set_selection(self, selection):
        self._selection = selection
        self._place_ring()

    ##
    #  \brief Show the position marker at a place of the track.
    #
    #       Used while the mouse hovers the elevation profile.
    #
    # @param lat            latitude, degrees
    # @param lon            longitude, degrees
    #
    def show_marker(self, lat, lon):
        self.marker.setPos(*geo.latlon_to_world(lat, lon))
        self.marker.show()

    ##
    #  \brief Hide the position marker.
    #
    def hide_marker(self):
        self.marker.hide()

    ##
    #  \brief Return the waypoint discs, in track order.
    #
    # @return               list of QGraphicsEllipseItem
    #
    def point_items(self):
        return list(self._discs)

    ##
    #  \brief Return the line items, one per segment.
    #
    # @return               list of QGraphicsPathItem, in track order
    #
    def line_items(self):
        return list(self._lines)

    ##
    #  \brief Return the symbols of the marked waypoints, in track order.
    #
    # @return               list of QGraphicsPixmapItem
    #
    def symbol_items(self):
        return list(self._symbols)

    ##
    #  \brief Return the name labels of the marked waypoints and points of
    #         interest, waypoints first.
    #
    #       Points without name have no label.
    #
    # @return               list of QGraphicsRectItem, each holding a
    #                       QGraphicsSimpleTextItem
    #
    def label_items(self):
        return list(self._labels)

    ##
    #  \brief Return the badges of the points of interest, in order.
    #
    # @return               list of QGraphicsEllipseItem, each holding the
    #                       symbol as a child QGraphicsPixmapItem
    #
    def poi_items(self):
        return list(self._pois)

    ##
    #  \brief Rebuild every item from the track.
    #
    #       Old items are removed from the scene. Each segment geometry
    #       becomes a path in world coordinates, styled by its status. Then
    #       one disc per waypoint is added: green start, red end, white
    #       between. A marked waypoint gets its symbol above the disc, and
    #       its name beside the symbol. A point of interest is drawn as its
    #       symbol on a white badge, with its name beside it.
    #
    def refresh(self):
        for item in self._items:
            self._scene.removeItem(item)
        self._items = []
        self._lines = []
        self._discs = []
        self._symbols = []
        self._labels = []
        self._pois = []

        for segment in self._track.segments():
            world = [geo.latlon_to_world(*point) for point in segment.geometry]
            path = QtGui.QPainterPath()
            path.moveTo(*world[0])
            for x, y in world[1:]:
                path.lineTo(x, y)
            item = QtWidgets.QGraphicsPathItem(path)
            item.setPen(_segment_pen(segment))
            item.setZValue(Z_TRACK_LINE)
            self._lines.append(self._add(item))

        points = self._track.points()
        last = len(points) - 1
        for index, point in enumerate(points):
            if index == 0:
                color = START_COLOR
            elif index == last:
                color = END_COLOR
            else:
                color = MIDDLE_COLOR
            self._discs.append(self._add(_make_disc(color, geo.latlon_to_world(*point))))

        for point, mark in zip(points, self._track.marks(), strict=True):
            if mark is None:
                continue
            world = geo.latlon_to_world(*point)
            top = -POINT_RADIUS - SYMBOL_SIZE - 1
            self._symbols.append(self._add(_make_symbol(mark.kind, world, top)))
            if mark.name:
                label = _make_label(mark.name, world, SYMBOL_SIZE / 2 + 2, top)
                self._labels.append(self._add(label))

        for poi in self._track.pois():
            world = geo.latlon_to_world(*poi.point)
            self._pois.append(self._add(_make_badge(poi.mark.kind, world)))
            if poi.mark.name:
                label = _make_label(poi.mark.name, world, BADGE_RADIUS + 2, -SYMBOL_SIZE / 2)
                self._labels.append(self._add(label))

        self._place_ring()

    ##
    #  \brief Put the selection ring around the selected point.
    #
    #       The ring is hidden without selection, or when the selected point
    #       no longer exists.
    #
    def _place_ring(self):
        kind, index = self._selection or (None, None)
        if kind == POI and index < len(self._track.pois()):
            point, radius = self._track.pois()[index].point, BADGE_RADIUS + 4
        elif kind == WAYPOINT and index < len(self._track):
            point, radius = self._track.points()[index], POINT_RADIUS + 4
        else:
            self.ring.hide()
            return
        self.ring.setRect(-radius, -radius, 2 * radius, 2 * radius)
        self.ring.setPos(*geo.latlon_to_world(*point))
        self.ring.show()

    ##
    #  \brief Add an item to the scene and remember it.
    #
    #       Remembered items are removed by the next refresh().
    #
    # @param item           QGraphicsItem
    # @return               the item
    #
    def _add(self, item):
        self._scene.addItem(item)
        self._items.append(item)
        return item


##
#  \brief Create the pen of a segment line.
#
#       The pen is cosmetic, so its width stays in screen pixels at any zoom,
#       with round caps and joins.
#
# @param segment        hike.track.Segment
# @return               QPen: solid orange, solid blue when imported,
#                       dotted grey while pending, dashed red after a
#                       routing failure
#
def _segment_pen(segment):
    status = segment.status
    color = {PENDING: PENDING_COLOR, FAILED: FAILED_COLOR}.get(status, LINE_COLOR)
    if segment.mode == IMPORTED and status not in (PENDING, FAILED):
        color = IMPORTED_COLOR
    pen = QtGui.QPen(QtGui.QColor(color))
    pen.setWidth(LINE_WIDTH)
    pen.setCosmetic(True)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    if status == PENDING:
        pen.setStyle(Qt.PenStyle.DotLine)
    elif status == FAILED:
        pen.setStyle(Qt.PenStyle.DashLine)
    return pen


##
#  \brief Create a waypoint disc with a constant screen size.
#
#       The disc ignores the view transformations, so its radius stays
#       POINT_RADIUS screen pixels. It is drawn above the track lines.
#
# @param color          fill colour
# @param world_point    (x, y) world position
# @return               QGraphicsEllipseItem, not yet in a scene
#
def _make_disc(color, world_point):
    r = POINT_RADIUS
    item = QtWidgets.QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
    item.setBrush(QtGui.QColor(color))
    pen = QtGui.QPen(QtGui.QColor(OUTLINE_COLOR))
    pen.setWidthF(1.5)
    pen.setCosmetic(True)
    item.setPen(pen)
    item.setZValue(Z_TRACK_POINTS)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    item.setPos(*world_point)
    return item


##
#  \brief Create the symbol of a kind of mark, with a constant screen size.
#
# @param kind           key of hike.track.KINDS
# @param world_point    (x, y) world position of the point
# @param top            screen offset of the top of the symbol, pixels
# @return               QGraphicsPixmapItem, not yet in a scene
#
def _make_symbol(kind, world_point, top):
    item = QtWidgets.QGraphicsPixmapItem(_symbol_pixmap(kind))
    item.setOffset(-SYMBOL_SIZE / 2.0, top)
    item.setZValue(Z_MARKS)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    item.setPos(*world_point)
    return item


##
#  \brief Create the badge of a point of interest: its symbol on a white disc.
#
# @param kind           key of hike.track.KINDS
# @param world_point    (x, y) world position
# @return               QGraphicsEllipseItem holding a QGraphicsPixmapItem,
#                       not yet in a scene
#
def _make_badge(kind, world_point):
    r = BADGE_RADIUS
    item = QtWidgets.QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
    item.setBrush(QtGui.QColor(MIDDLE_COLOR))
    pen = QtGui.QPen(QtGui.QColor(OUTLINE_COLOR))
    pen.setWidthF(1.5)
    pen.setCosmetic(True)
    item.setPen(pen)
    item.setZValue(Z_MARKS)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    item.setPos(*world_point)
    symbol = QtWidgets.QGraphicsPixmapItem(_symbol_pixmap(kind), item)
    symbol.setOffset(-SYMBOL_SIZE / 2.0, -SYMBOL_SIZE / 2.0)
    return item


##
#  \brief Create a name label on a translucent white background.
#
#       Long names are cut with an ellipsis. The label keeps its screen
#       size at any zoom.
#
# @param text           name
# @param world_point    (x, y) world position of the point
# @param left           screen offset of the left edge, pixels
# @param top            screen offset of the top edge, pixels
# @return               QGraphicsRectItem holding a QGraphicsSimpleTextItem,
#                       not yet in a scene
#
def _make_label(text, world_point, left, top):
    if len(text) > LABEL_MAX_LENGTH:
        text = text[: LABEL_MAX_LENGTH - 1].rstrip() + "…"
    item = QtWidgets.QGraphicsRectItem()
    child = QtWidgets.QGraphicsSimpleTextItem(text, item)
    child.setBrush(QtGui.QColor(LABEL_COLOR))
    bounds = child.boundingRect()
    pad = 2.0
    height = max(bounds.height(), SYMBOL_SIZE)
    item.setRect(left, top, bounds.width() + 2 * pad, height)
    child.setPos(left + pad, top + (height - bounds.height()) / 2.0)
    item.setBrush(QtGui.QColor(255, 255, 255, LABEL_ALPHA))
    item.setPen(QtGui.QPen(Qt.PenStyle.NoPen))
    item.setZValue(Z_MARKS)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    item.setPos(*world_point)
    return item


##
#  \brief Return the pixmap of a symbol, at the symbol size.
#
# @param kind           key of hike.track.KINDS
# @return               QPixmap
#
def _symbol_pixmap(kind):
    return mark_icon(kind).pixmap(SYMBOL_SIZE, SYMBOL_SIZE)


##
#  \brief Create the selection ring.
#
#       Its rectangle is set when a point is selected.
#
# @return               QGraphicsEllipseItem, not yet in a scene
#
def _make_ring():
    item = QtWidgets.QGraphicsEllipseItem()
    pen = QtGui.QPen(QtGui.QColor(SELECTION_COLOR))
    pen.setWidth(SELECTION_WIDTH)
    pen.setCosmetic(True)
    item.setPen(pen)
    item.setZValue(Z_SELECTION)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    return item


##
#  \brief Create the position marker: a white disc with a thick track-coloured ring.
#
#       Like the waypoint discs, it keeps its screen size at any zoom. It is
#       drawn above the waypoints.
#
# @return               QGraphicsEllipseItem, not yet in a scene
#
def _make_marker():
    r = MARKER_RADIUS
    item = QtWidgets.QGraphicsEllipseItem(-r, -r, 2 * r, 2 * r)
    item.setBrush(QtGui.QColor(MIDDLE_COLOR))
    pen = QtGui.QPen(QtGui.QColor(LINE_COLOR))
    pen.setWidth(MARKER_WIDTH)
    pen.setCosmetic(True)
    item.setPen(pen)
    item.setZValue(Z_MARKER)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    return item


##
#  \brief Press on a waypoint or a point of interest: selects it, or drags it.
#
#       The track is changed live while dragging, and the drag is pushed as
#       a single command on release. Either way, the point is selected on
#       release.
#
class _MoveGesture:
    ##
    #  \brief Start the gesture.
    #
    #       A snapshot of the track is taken, to be the "before" state of the
    #       undo command.
    #
    # @param editor         TrackEditor
    # @param kind           WAYPOINT or POI
    # @param index          index of the pressed point
    #
    def __init__(self, editor, kind, index):
        self._editor = editor
        self._kind = kind
        self._index = index
        self._before = editor.track.snapshot()
        self._moved = False

    ##
    #  \brief Follow the cursor.
    #
    #       The point is moved to the cursor, converted to (lat, lon); the
    #       track notifies its subscribers at each move.
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    #
    def move(self, x, y):
        self._moved = True
        point = geo.world_to_latlon(x, y)
        if self._kind == POI:
            self._editor.track.move_poi(self._index, point)
        else:
            self._editor.track.move(self._index, point)

    ##
    #  \brief End the gesture: record the drag for undo, select the point.
    #
    #       A "Move waypoint" or "Move POI" command is pushed only if the
    #       point moved.
    #
    def release(self):
        if self._moved:
            translate = QtCore.QCoreApplication.translate
            if self._kind == POI:
                text = translate("TrackEditor", "Move POI")
            else:
                text = translate("TrackEditor", "Move waypoint")
            self._editor.push(text, self._before)
        self._editor.select(self._kind, self._index)


##
#  \brief Press on a segment: inserts a waypoint there, then drags it.
#
#       A press released without moving inserts the waypoint where the
#       segment was clicked. Pushed as a single command on release.
#
class _InsertGesture:
    ## Cursor shown during the drag.
    cursor = QtCore.Qt.CursorShape.ClosedHandCursor

    ##
    #  \brief Start the gesture.
    #
    #       Nothing is inserted yet. The new waypoint will take the index after
    #       the pressed segment, and a snapshot is kept for the undo command.
    #
    # @param editor         TrackEditor
    # @param index          index of the pressed segment
    # @param point          point of the segment under the cursor (lat, lon)
    #
    def __init__(self, editor, index, point):
        self._editor = editor
        self._index = index + 1
        self._point = point
        self._before = editor.track.snapshot()
        self._inserted = False

    ##
    #  \brief Follow the cursor, inserting the waypoint on the first move.
    #
    #       The inserted waypoint is then moved to the cursor, converted to
    #       (lat, lon).
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    #
    def move(self, x, y):
        self._insert()
        self._editor.track.move(self._index, geo.world_to_latlon(x, y))

    ##
    #  \brief End the gesture and record it for undo.
    #
    #       Without a move, the waypoint is inserted now, at the pressed point.
    #       An "Insert waypoint" command is always pushed.
    #
    def release(self):
        self._insert()
        text = QtCore.QCoreApplication.translate("TrackEditor", "Insert waypoint")
        self._editor.push(text, self._before)

    ##
    #  \brief Insert the waypoint, once.
    #
    #       The first call inserts the pressed point into the track; later
    #       calls do nothing.
    #
    def _insert(self):
        if not self._inserted:
            self._inserted = True
            self._editor.track.insert(self._index, self._point)


##
#  \brief Turns map clicks and drags into undoable track operations.
#
#       Does nothing while disabled (outside the "Draw track" mode). One
#       waypoint or point of interest at a time may be selected. Any change
#       of the track drops the selection, so that it never points to a
#       shifted index; the gestures select their point after their change.
#
class TrackEditor(QtCore.QObject):
    ## Emitted when the selection changes.
    selection_changed = Signal()

    ##
    #  \brief Create the editor.
    #
    #       The editor starts disabled, without selection. The track and the
    #       undo stack are public attributes, used by the gestures.
    #
    # @param track          Track to edit
    # @param undo_stack     QUndoStack receiving the operations
    # @param map_view       MapView, used for the current zoom level
    # @param parent         parent QObject
    #
    def __init__(self, track, undo_stack, map_view, parent=None):
        super().__init__(parent)
        self.track = track
        self.undo_stack = undo_stack
        self._map_view = map_view
        self._enabled = False
        ## Selected point: (WAYPOINT or POI, index), or None.
        self.selection = None
        track.subscribe(self.clear_selection)

    ##
    #  \brief Select a waypoint or a point of interest.
    #
    # @param kind           WAYPOINT or POI
    # @param index          index of the point
    #
    def select(self, kind, index):
        if self.selection != (kind, index):
            self.selection = (kind, index)
            self.selection_changed.emit()

    ##
    #  \brief Drop the selection.
    #
    # @return               True when a point was selected
    #
    def clear_selection(self):
        if self.selection is None:
            return False
        self.selection = None
        self.selection_changed.emit()
        return True

    ##
    #  \brief Tell whether the editor reacts to the mouse.
    #
    #       While disabled, the mouse handlers ignore every event.
    #
    # @return               True in "Draw track" mode
    #
    def is_enabled(self):
        return self._enabled

    ##
    #  \brief Turn the "Draw track" mode on or off.
    #
    #       The track is left as it is. Leaving the mode drops the
    #       selection.
    #
    # @param enabled        True to edit the track with the mouse
    #
    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        if not self._enabled:
            self.clear_selection()

    ##
    #  \brief Handle a left-button press: grab a point or a segment.
    #
    #       A point of interest, then a waypoint, within the pick tolerance
    #       is selected or dragged. Otherwise, a nearby segment gets a new
    #       waypoint at the pressed point. The track is not changed until the
    #       gesture moves or is released.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               gesture selecting, moving or inserting a point,
    #                       or None
    #
    def press(self, x, y):
        if not self._enabled:
            return None
        hit = self._point_at(x, y)
        if hit is not None:
            return _MoveGesture(self, *hit)
        hit = self.track.nearest_segment(x, y, self._tolerance())
        if hit is not None:
            return _InsertGesture(self, *hit)
        return None

    ##
    #  \brief Return the cursor to show over the map in "Draw track" mode.
    #
    #       Waypoints and segments are looked up with the pick tolerance of the
    #       current zoom, as for a press.
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               open hand over a waypoint or a segment (they can
    #                       be dragged), cross elsewhere; None when disabled
    #
    def hover(self, x, y):
        if not self._enabled:
            return None
        if (
            self._point_at(x, y) is not None
            or self.track.nearest_segment(x, y, self._tolerance()) is not None
        ):
            return QtCore.Qt.CursorShape.OpenHandCursor
        return QtCore.Qt.CursorShape.CrossCursor

    ##
    #  \brief Handle a click: insert into a nearby segment, or append.
    #
    #       Near a segment, the closest point of it becomes a new waypoint.
    #       Elsewhere, the click point is appended to the track. Either way,
    #       one undo command is pushed.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               True when the click was used
    #
    def click(self, x, y):
        if not self._enabled:
            return False
        before = self.track.snapshot()
        hit = self.track.nearest_segment(x, y, self._tolerance())
        if hit is not None:
            index, point = hit
            self.track.insert(index + 1, point)
            self.push(self.tr("Insert waypoint"), before)
        else:
            self.track.append(geo.world_to_latlon(x, y))
            self.push(self.tr("Add waypoint"), before)
        return True

    ##
    #  \brief Handle a right click: menu of a point, or mode of a segment.
    #
    #       A point under the cursor is selected, and its menu offers to
    #       name, edit or delete it. Otherwise, a menu offers the mode of the
    #       segment under the cursor. An undo command is pushed only when the
    #       track really changed.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               True when the track changed
    #
    def right_click(self, x, y):
        if not self._enabled:
            return False
        hit = self._point_at(x, y)
        if hit is not None:
            kind, index = hit
            self.select(kind, index)
            action = self.choose_point_action(kind, self._mark_of(kind, index))
            if action == DELETE:
                return self.delete_selection()
            if action == UNNAME:
                return self._set_mark(kind, index, None)
            if action == NAME:
                mark = self.edit_mark(kind, self._mark_of(kind, index))
                return mark is not None and self._set_mark(kind, index, mark)
            return False
        hit = self.track.nearest_segment(x, y, self._tolerance())
        if hit is None:
            return False
        index = hit[0]
        mode = self.choose_segment_mode(self.track.segments()[index].mode)
        if mode is None:
            return False
        before = self.track.snapshot()
        if not self.track.set_mode(index, mode):
            return False
        text = self.tr("Follow paths") if mode == ROUTED else self.tr("Straight line")
        self.push(text, before)
        return True

    ##
    #  \brief Ask the mode of a segment with a menu at the mouse cursor.
    #
    #       The menu is modal and has the current mode checked. An imported
    #       segment has no entry checked: it comes back only through Undo.
    #
    # @param current        current mode of the segment
    # @return               chosen mode (STRAIGHT or ROUTED), or None when
    #                       the menu is dismissed
    #
    def choose_segment_mode(self, current):
        menu = QtWidgets.QMenu(self._map_view)
        routed = menu.addAction(self.tr("Follow paths"))
        straight = menu.addAction(self.tr("Straight line"))
        for action, mode in ((routed, ROUTED), (straight, STRAIGHT)):
            action.setCheckable(True)
            action.setChecked(mode == current)
        chosen = menu.exec(QtGui.QCursor.pos())
        if chosen is routed:
            return ROUTED
        if chosen is straight:
            return STRAIGHT
        return None

    ##
    #  \brief Ask what to do with a point, with a menu at the mouse cursor.
    #
    #       A waypoint offers "Name…", "Remove name" when it is marked, and
    #       "Delete". A point of interest offers "Edit…" and "Delete".
    #
    # @param kind           WAYPOINT or POI
    # @param mark           current hike.track.Mark of the point, or None
    # @return               NAME, UNNAME or DELETE, or None when the menu is
    #                       dismissed
    #
    def choose_point_action(self, kind, mark):
        menu = QtWidgets.QMenu(self._map_view)
        actions = {}
        if kind == POI:
            actions[menu.addAction(self.tr("Edit…"))] = NAME
        else:
            actions[menu.addAction(self.tr("Name…"))] = NAME
            if mark is not None:
                actions[menu.addAction(self.tr("Remove name"))] = UNNAME
        menu.addSeparator()
        actions[menu.addAction(self.tr("Delete"))] = DELETE
        return actions.get(menu.exec(QtGui.QCursor.pos()))

    ##
    #  \brief Ask the name and kind of a point.
    #
    # @param kind           WAYPOINT or POI
    # @param mark           current hike.track.Mark, or None
    # @return               new hike.track.Mark, or None when cancelled
    #
    def edit_mark(self, kind, mark):
        title = self.tr("Point of interest") if kind == POI else self.tr("Name waypoint")
        dialog = MarkDialog(title, mark, self._map_view)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        return dialog.mark()

    ##
    #  \brief Delete the selected point, as one undoable operation.
    #
    # @return               True when a point was deleted
    #
    def delete_selection(self):
        if self.selection is None:
            return False
        kind, index = self.selection
        before = self.track.snapshot()
        if kind == POI:
            self.track.remove_poi(index)
            self.push(self.tr("Delete POI"), before)
        else:
            self.track.remove(index)
            self.push(self.tr("Delete waypoint"), before)
        return True

    ##
    #  \brief Remove every waypoint and point of interest, as one undoable
    #         operation.
    #
    #       An empty track is left alone, so no command is pushed.
    #
    def clear(self):
        if not len(self.track) and not self.track.pois():
            return
        before = self.track.snapshot()
        self.track.clear()
        self.push(self.tr("Clear track"), before)

    ##
    #  \brief Record a change already applied to the track.
    #
    #       A TrackCommand with the current snapshot as "after" state is pushed
    #       to the undo stack; the push does not change the track again.
    #
    # @param text           operation name
    # @param before         snapshot taken before the change
    #
    def push(self, text, before):
        self.undo_stack.push(TrackCommand(self.track, text, before, self.track.snapshot()))

    ##
    #  \brief Return the pick tolerance at the current zoom level.
    #
    #       The screen distance is divided by the zoom scale (2**zoom) of
    #       the map view, so it stays constant on screen.
    #
    # @return               PICK_TOLERANCE pixels, in world units
    #
    def _tolerance(self):
        return PICK_TOLERANCE / geo.zoom_scale(self._map_view.zoom())

    ##
    #  \brief Find the point under a world position.
    #
    #       Points of interest come first, as they are drawn on top. Their
    #       whole badge can be picked.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               (POI or WAYPOINT, index), or None
    #
    def _point_at(self, x, y):
        scale = geo.zoom_scale(self._map_view.zoom())
        index = self.track.nearest_poi(x, y, max(BADGE_RADIUS, PICK_TOLERANCE) / scale)
        if index is not None:
            return POI, index
        index = self.track.nearest_point(x, y, self._tolerance())
        if index is not None:
            return WAYPOINT, index
        return None

    ##
    #  \brief Return the mark of a point.
    #
    # @param kind           WAYPOINT or POI
    # @param index          index of the point
    # @return               hike.track.Mark, or None
    #
    def _mark_of(self, kind, index):
        if kind == POI:
            return self.track.pois()[index].mark
        return self.track.marks()[index]

    ##
    #  \brief Change the mark of a point, as one undoable operation.
    #
    #       The point stays selected.
    #
    # @param kind           WAYPOINT or POI
    # @param index          index of the point
    # @param mark           new hike.track.Mark; None removes the mark of a
    #                       waypoint
    # @return               True when the mark changed
    #
    def _set_mark(self, kind, index, mark):
        before = self.track.snapshot()
        if kind == POI:
            changed = self.track.set_poi_mark(index, mark)
            text = self.tr("Edit POI")
        else:
            changed = self.track.set_mark(index, mark)
            text = self.tr("Name waypoint") if mark is not None else self.tr("Remove name")
        if changed:
            self.push(text, before)
        self.select(kind, index)
        return changed
