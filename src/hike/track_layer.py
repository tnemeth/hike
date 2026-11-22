# Track display and editing on the map (requirements F14 to F19).
#
# TrackLayer draws a Track in the map scene. TrackEditor turns mouse
# gestures into track operations, each one pushed to an undo stack (F18).

from hike import geo
from hike.qt import QtCore, QtGui, QtWidgets, QUndoCommand

Qt = QtCore.Qt

# Stacking order: above the map tiles, below the calibration markers.
Z_TRACK_LINE = 5.0
Z_TRACK_POINTS = 6.0
LINE_COLOR = "#e6550d"
LINE_WIDTH = 3
# Waypoint disc radius, screen pixels.
POINT_RADIUS = 5
START_COLOR = "#2ca02c"
END_COLOR = "#d62728"
MIDDLE_COLOR = "#ffffff"
OUTLINE_COLOR = "#333333"
# Distance (screen pixels) within which a click hits a waypoint or segment.
PICK_TOLERANCE = 8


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
    def redo(self):
        if self._applied:
            self._applied = False
            return
        self._track.restore(self._after)

    ##
    #  \brief Revert the change.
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
    # @param track          Track to draw
    # @param scene          QGraphicsScene of the map view
    # @param parent         parent QObject
    #
    def __init__(self, track, scene, parent=None):
        super().__init__(parent)
        self._track = track
        self._scene = scene
        self._items = []
        track.subscribe(self.refresh)
        self.refresh()

    ##
    #  \brief Return the waypoint discs, in track order.
    #
    # @return               list of QGraphicsEllipseItem
    #
    def point_items(self):
        return [item for item in self._items if isinstance(item, QtWidgets.QGraphicsEllipseItem)]

    ##
    #  \brief Return the line item.
    #
    # @return               QGraphicsPathItem, or None with fewer than two
    #                       waypoints
    #
    def line_item(self):
        for item in self._items:
            if isinstance(item, QtWidgets.QGraphicsPathItem):
                return item
        return None

    ##
    #  \brief Rebuild every item from the track.
    #
    def refresh(self):
        for item in self._items:
            self._scene.removeItem(item)
        self._items = []

        segments = self._track.segments()
        if segments:
            path = QtGui.QPainterPath()
            for segment in segments:
                world = [geo.latlon_to_world(*point) for point in segment.geometry]
                path.moveTo(*world[0])
                for x, y in world[1:]:
                    path.lineTo(x, y)
            item = QtWidgets.QGraphicsPathItem(path)
            pen = QtGui.QPen(QtGui.QColor(LINE_COLOR))
            pen.setWidth(LINE_WIDTH)
            pen.setCosmetic(True)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            item.setPen(pen)
            item.setZValue(Z_TRACK_LINE)
            self._add(item)

        points = self._track.points()
        last = len(points) - 1
        for index, point in enumerate(points):
            if index == 0:
                color = START_COLOR
            elif index == last:
                color = END_COLOR
            else:
                color = MIDDLE_COLOR
            self._add(_make_disc(color, geo.latlon_to_world(*point)))

    ##
    #  \brief Add an item to the scene and remember it.
    #
    # @param item           QGraphicsItem
    #
    def _add(self, item):
        self._scene.addItem(item)
        self._items.append(item)


##
#  \brief Create a waypoint disc with a constant screen size.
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
#  \brief Drag of one waypoint, pushed as a single command on release.
#
class _MoveGesture:
    ##
    #  \brief Start the drag.
    #
    # @param editor         TrackEditor
    # @param index          index of the dragged waypoint
    #
    def __init__(self, editor, index):
        self._editor = editor
        self._index = index
        self._before = editor.track.snapshot()
        self._moved = False

    ##
    #  \brief Follow the cursor.
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    #
    def move(self, x, y):
        self._moved = True
        self._editor.track.move(self._index, geo.world_to_latlon(x, y))

    ##
    #  \brief End the drag and record it for undo.
    #
    def release(self):
        if self._moved:
            self._editor.push(self._editor.tr("Move waypoint"), self._before)


##
#  \brief Turns map clicks and drags into undoable track operations.
#
#       Does nothing while disabled (outside the "Draw track" mode).
#
class TrackEditor(QtCore.QObject):
    ##
    #  \brief Create the editor.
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

    ##
    #  \brief Tell whether the editor reacts to the mouse.
    #
    # @return               True in "Draw track" mode
    #
    def is_enabled(self):
        return self._enabled

    ##
    #  \brief Turn the "Draw track" mode on or off.
    #
    # @param enabled        True to edit the track with the mouse
    #
    def set_enabled(self, enabled):
        self._enabled = bool(enabled)

    ##
    #  \brief Handle a left-button press: grab a waypoint under the cursor.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               gesture moving that waypoint, or None
    #
    def press(self, x, y):
        if not self._enabled:
            return None
        index = self.track.nearest_point(x, y, self._tolerance())
        if index is None:
            return None
        return _MoveGesture(self, index)

    ##
    #  \brief Handle a click: insert into a nearby segment, or append.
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
    #  \brief Handle a right click: delete the waypoint under the cursor.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               True when a waypoint was deleted
    #
    def right_click(self, x, y):
        if not self._enabled:
            return False
        index = self.track.nearest_point(x, y, self._tolerance())
        if index is None:
            return False
        before = self.track.snapshot()
        self.track.remove(index)
        self.push(self.tr("Delete waypoint"), before)
        return True

    ##
    #  \brief Remove every waypoint, as one undoable operation.
    #
    def clear(self):
        if not len(self.track):
            return
        before = self.track.snapshot()
        self.track.clear()
        self.push(self.tr("Clear track"), before)

    ##
    #  \brief Record a change already applied to the track.
    #
    # @param text           operation name
    # @param before         snapshot taken before the change
    #
    def push(self, text, before):
        self.undo_stack.push(TrackCommand(self.track, text, before, self.track.snapshot()))

    ##
    #  \brief Return the pick tolerance at the current zoom level.
    #
    # @return               PICK_TOLERANCE pixels, in world units
    #
    def _tolerance(self):
        return PICK_TOLERANCE / geo.zoom_scale(self._map_view.zoom())
