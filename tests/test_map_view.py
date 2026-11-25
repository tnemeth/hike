# Map view tests: centre, zoom, panning and tile loading (no network).

import pytest

pytest.importorskip("pytestqt")

from hike import geo  # noqa: E402
from hike.map_view import MapView  # noqa: E402
from hike.qt import QtCore  # noqa: E402

Qt = QtCore.Qt


##
#  \brief Provide a shown 800×600 map view using the fake tile server.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake server
# @return               MapView
#
@pytest.fixture
def view(qtbot, tile_loader):
    map_view = MapView(tile_loader)
    qtbot.addWidget(map_view)
    map_view.resize(800, 600)
    map_view.show()
    qtbot.waitExposed(map_view)
    return map_view


##
#  \brief set_center() moves the view and changes the zoom.
#
# @param view           map view under test
#
def test_set_center(view):
    view.set_center(45.2, 5.7, 12)
    assert view.zoom() == 12
    assert view.center() == pytest.approx((45.2, 5.7), abs=1e-9)


##
#  \brief Zooming in and out changes the level by one and is announced.
#
# @param qtbot          pytest-qt helper
# @param view           map view under test
#
def test_zoom_in_out(qtbot, view):
    view.set_center(45.0, 5.0, 10)
    with qtbot.waitSignal(view.zoom_changed) as blocker:
        view.zoom_in()
    assert blocker.args == [11]
    view.zoom_out()
    view.zoom_out()
    assert view.zoom() == 9


##
#  \brief Zoom stays within the supported range.
#
# @param view           map view under test
#
def test_zoom_limits(view):
    view.set_center(0.0, 0.0, geo.MAX_ZOOM)
    view.zoom_in()
    assert view.zoom() == geo.MAX_ZOOM
    view.set_center(0.0, 0.0, geo.MIN_ZOOM)
    view.zoom_out()
    assert view.zoom() == geo.MIN_ZOOM


##
#  \brief Zooming around a viewport point keeps that point in place.
#
# @param view           map view under test
#
def test_zoom_keeps_anchor(view):
    view.set_center(45.0, 5.0, 10)
    anchor = QtCore.QPointF(600, 150)
    before = view._viewport_to_world(anchor)
    view.set_zoom(13, anchor)
    after = view._viewport_to_world(anchor)
    assert (after.x(), after.y()) == pytest.approx((before.x(), before.y()), abs=1e-9)


##
#  \brief The wheel zooms in by one level per notch.
#
# @param qtbot          pytest-qt helper
# @param view           map view under test
#
def test_wheel_zoom(view):
    view.set_center(45.0, 5.0, 8)
    from hike.qt import QtGui

    event = QtGui.QWheelEvent(
        QtCore.QPointF(400, 300),
        QtCore.QPointF(view.mapToGlobal(QtCore.QPoint(400, 300))),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    view.wheelEvent(event)
    assert view.zoom() == 9


##
#  \brief Arrow keys pan by a quarter of the viewport; "+" zooms in.
#
# @param qtbot          pytest-qt helper
# @param view           map view under test
#
def test_keyboard(qtbot, view):
    view.set_center(45.0, 5.0, 10)
    start = view.center_world()
    qtbot.keyClick(view, Qt.Key.Key_Right)
    moved = view.center_world()
    expected = view.viewport().width() * 0.25 / geo.zoom_scale(10)
    assert moved.x() - start.x() == pytest.approx(expected)
    assert moved.y() == pytest.approx(start.y())
    qtbot.keyClick(view, Qt.Key.Key_Plus)
    assert view.zoom() == 11


##
#  \brief Send a mouse event to a widget.
#
#       QTest.mouseMove() does not carry the pressed button under Qt 5, so
#       drag tests build their events directly.
#
# @param widget         receiving widget
# @param kind           QEvent type (press, move or release)
# @param pos            QPoint in widget coordinates
# @param button         button that changed state
# @param buttons        buttons held during the event
#
def send_mouse(widget, kind, pos, button, buttons):
    from hike.qt import QtGui, QtWidgets

    local = QtCore.QPointF(pos)
    global_pos = QtCore.QPointF(widget.mapToGlobal(pos))
    event = QtGui.QMouseEvent(
        kind, local, global_pos, button, buttons, Qt.KeyboardModifier.NoModifier
    )
    QtWidgets.QApplication.sendEvent(widget, event)


##
#  \brief Dragging with the left button pans the map.
#
# @param view           map view under test
#
def test_drag_pans(view):
    view.set_center(45.0, 5.0, 10)
    start = view.center_world()
    viewport = view.viewport()
    left = Qt.MouseButton.LeftButton
    none = Qt.MouseButton.NoButton
    event_type = QtCore.QEvent.Type
    send_mouse(viewport, event_type.MouseButtonPress, QtCore.QPoint(400, 300), left, left)
    send_mouse(viewport, event_type.MouseMove, QtCore.QPoint(300, 250), none, left)
    send_mouse(viewport, event_type.MouseButtonRelease, QtCore.QPoint(300, 250), left, none)
    moved = view.center_world()
    scale = geo.zoom_scale(10)
    assert moved.x() - start.x() == pytest.approx(100 / scale)
    assert moved.y() - start.y() == pytest.approx(50 / scale)


##
#  \brief The hover_handler chooses the cursor shown over the map.
#
# @param view           map view under test
#
def test_hover_handler_sets_cursor(view):
    view.set_center(45.0, 5.0, 10)
    viewport = view.viewport()
    none = Qt.MouseButton.NoButton
    move = QtCore.QEvent.Type.MouseMove
    seen = []

    def hover(x, y):
        seen.append((x, y))
        return Qt.CursorShape.OpenHandCursor if x > view.center_world().x() else None

    view.hover_handler = hover
    send_mouse(viewport, move, QtCore.QPoint(500, 300), none, none)
    assert viewport.cursor().shape() == Qt.CursorShape.OpenHandCursor
    send_mouse(viewport, move, QtCore.QPoint(300, 300), none, none)
    assert viewport.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert len(seen) == 2


##
#  \brief A gesture taking a drag shows its own cursor while dragging.
#
# @param view           map view under test
#
def test_gesture_cursor(view):
    view.set_center(45.0, 5.0, 10)
    viewport = view.viewport()
    left = Qt.MouseButton.LeftButton
    none = Qt.MouseButton.NoButton
    event_type = QtCore.QEvent.Type
    moves = []

    class Gesture:
        cursor = Qt.CursorShape.SizeFDiagCursor

        def move(self, x, y):
            moves.append((x, y))

        def release(self):
            pass

    view.press_handler = lambda x, y: Gesture()
    start = view.center_world()
    send_mouse(viewport, event_type.MouseButtonPress, QtCore.QPoint(400, 300), left, left)
    send_mouse(viewport, event_type.MouseMove, QtCore.QPoint(420, 300), none, left)
    assert viewport.cursor().shape() == Qt.CursorShape.SizeFDiagCursor
    send_mouse(viewport, event_type.MouseButtonRelease, QtCore.QPoint(420, 300), left, none)
    assert viewport.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert view.center_world() == start
    assert len(moves) == 1


##
#  \brief The visible tiles are downloaded then shown.
#
# @param qtbot          pytest-qt helper
# @param view           map view under test
# @param tile_loader    loader using the fake server
#
def test_visible_tiles_are_loaded(qtbot, view, tile_loader):
    view.set_center(45.0, 5.0, 10)
    x0, y0, x1, y1 = geo.tile_range(*view._visible_world_rect(), 10)
    expected = {(10, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}
    qtbot.waitUntil(lambda: expected <= view.tile_keys(), timeout=5000)
    assert all(tile_loader.cached(*key) for key in expected)


##
#  \brief Missing tiles are requested from the view centre outwards.
#
# @param view           map view under test
# @param tile_loader    loader using the fake server
# @param monkeypatch    pytest helper, records the requests
#
def test_tiles_requested_from_centre(view, tile_loader, monkeypatch):
    requested = []
    monkeypatch.setattr(tile_loader, "request", lambda *key: requested.append(key))
    view.set_center(45.0, 5.0, 12)
    centre = view.center_world()
    scale = geo.zoom_scale(12) / geo.TILE_SIZE

    def distance(key):
        left, top, size = geo.tile_world_rect(*key)
        return (left + size / 2 - centre.x()) ** 2 + (top + size / 2 - centre.y()) ** 2

    assert len(requested) > 4
    assert requested[0] == (12, int(centre.x() * scale), int(centre.y() * scale))
    distances = [distance(key) for key in requested]
    assert distances == sorted(distances)


##
#  \brief Cached tiles are shown at once, without downloading.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake server
# @param tile_server    fake server recording calls
# @param png_tile       PNG data
#
def test_cached_tiles_show_without_download(qtbot, tile_loader, tile_server, png_tile):
    for x in range(0, 4):
        for y in range(0, 4):
            tile_loader.cache.put(2, x, y, png_tile)
    map_view = MapView(tile_loader)
    qtbot.addWidget(map_view)
    map_view.resize(800, 600)
    map_view.show()
    qtbot.waitExposed(map_view)
    map_view.set_center(0.0, 0.0, 2)
    assert {(2, x, y) for x in range(4) for y in range(4)} <= map_view.tile_keys()
    assert tile_server.calls == []


##
#  \brief fit_bounds() shows the whole rectangle at the deepest zoom.
#
# @param view           map view under test
#
def test_fit_bounds(view):
    view.fit_bounds(45.0, 5.0, 45.5, 6.0)
    lat, lon = view.center()
    assert lon == pytest.approx(5.5)
    assert 45.0 < lat < 45.5
    left, top, right, bottom = view._visible_world_rect()
    x_west, y_north = geo.latlon_to_world(45.5, 5.0)
    x_east, y_south = geo.latlon_to_world(45.0, 6.0)
    assert left <= x_west and right >= x_east and top <= y_north and bottom >= y_south
    view.zoom_in()
    left, top, right, bottom = view._visible_world_rect()
    assert not (left <= x_west and right >= x_east and top <= y_north and bottom >= y_south)


##
#  \brief A margin keeps free space around the rectangle.
#
# @param view           map view under test
#
def test_fit_bounds_margin(view):
    view.fit_bounds(45.0, 5.0, 45.5, 6.0)
    zoom = view.zoom()
    view.fit_bounds(45.0, 5.0, 45.5, 6.0, margin=0.5)
    assert view.zoom() < zoom
    left, top, right, bottom = view._visible_world_rect()
    x_west, y_north = geo.latlon_to_world(45.5, 5.0)
    x_east, y_south = geo.latlon_to_world(45.0, 6.0)
    width, height = x_east - x_west, y_south - y_north
    assert left <= x_west - width / 2 and right >= x_east + width / 2
    assert top <= y_north - height / 2 and bottom >= y_south + height / 2


##
#  \brief Moving the mouse reports the geographic position of the cursor.
#
# @param qtbot          pytest-qt helper
# @param view           map view under test
#
def test_cursor_position(qtbot, view):
    view.set_center(45.0, 5.0, 10)
    center = QtCore.QPoint(view.viewport().width() // 2, view.viewport().height() // 2)
    with qtbot.waitSignal(view.cursor_moved) as blocker:
        qtbot.mouseMove(view.viewport(), center)
    assert blocker.args == pytest.approx([45.0, 5.0], abs=1e-3)
