# Track drawing tests: layer items, editor gestures, undo / redo and main
# window integration (no network).

import pytest

pytest.importorskip("pytestqt")

from hike import geo  # noqa: E402
from hike.dialogs import MarkDialog, kind_label, mark_icon  # noqa: E402
from hike.main_window import MainWindow  # noqa: E402
from hike.qt import QtCore, QtGui, QtWidgets, QUndoStack  # noqa: E402
from hike.track import IMPORTED, KINDS, ROUTED, STRAIGHT, Mark, Poi, Track  # noqa: E402
from hike.track_layer import (  # noqa: E402
    DELETE,
    END_COLOR,
    FAILED_COLOR,
    IMPORTED_COLOR,
    LINE_COLOR,
    NAME,
    PENDING_COLOR,
    POI,
    START_COLOR,
    SYMBOL_SIZE,
    UNNAME,
    WAYPOINT,
    TrackEditor,
    TrackLayer,
)

Qt = QtCore.Qt
EVENT = QtCore.QEvent.Type
LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
NONE = Qt.MouseButton.NoButton


##
#  \brief Send a mouse event to a widget.
#
#       QTest.mouseMove() does not carry the pressed button under Qt 5, so
#       events are built directly.
#
# @param widget         receiving widget
# @param kind           QEvent type (press, move or release)
# @param pos            QPoint in widget coordinates
# @param button         button that changed state
# @param buttons        buttons held during the event
#
def send_mouse(widget, kind, pos, button, buttons):
    local = QtCore.QPointF(pos)
    global_pos = QtCore.QPointF(widget.mapToGlobal(pos))
    event = QtGui.QMouseEvent(
        kind, local, global_pos, button, buttons, Qt.KeyboardModifier.NoModifier
    )
    QtWidgets.QApplication.sendEvent(widget, event)


##
#  \brief Click on the map view.
#
# @param view           MapView
# @param pos            QPoint in viewport pixels
# @param button         mouse button
#
def click(view, pos, button=LEFT):
    viewport = view.viewport()
    send_mouse(viewport, EVENT.MouseButtonPress, pos, button, button)
    send_mouse(viewport, EVENT.MouseButtonRelease, pos, button, NONE)


##
#  \brief Drag on the map view with the left button.
#
# @param view           MapView
# @param start          QPoint where the button is pressed
# @param end            QPoint where it is released
#
def drag(view, start, end):
    viewport = view.viewport()
    send_mouse(viewport, EVENT.MouseButtonPress, start, LEFT, LEFT)
    send_mouse(viewport, EVENT.MouseMove, end, NONE, LEFT)
    send_mouse(viewport, EVENT.MouseButtonRelease, end, LEFT, NONE)


##
#  \brief Convert a waypoint to viewport pixels.
#
# @param view           MapView
# @param point          (lat, lon)
# @return               QPoint
#
def to_pixels(view, point):
    x, y = geo.latlon_to_world(*point)
    center = view.center_world()
    scale = geo.zoom_scale(view.zoom())
    rect = view.viewport().rect()
    return QtCore.QPoint(
        round(rect.width() / 2.0 + (x - center.x()) * scale),
        round(rect.height() / 2.0 + (y - center.y()) * scale),
    )


##
#  \brief Return the world position of a viewport point.
#
# @param view           MapView
# @param pos            QPoint
# @return               (x, y) world coordinates
#
def to_world(view, pos):
    world = view._viewport_to_world(QtCore.QPointF(pos))
    return world.x(), world.y()


##
#  \brief Provide a shown main window using fake services.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake tile server
# @param tmp_path       pytest temporary directory
# @return               MainWindow, centred on (45, 5) at zoom 14
#
@pytest.fixture
def window(qtbot, tile_loader, tmp_path):
    settings = QtCore.QSettings(str(tmp_path / "hike.ini"), QtCore.QSettings.Format.IniFormat)
    win = MainWindow(tile_loader=tile_loader, settings=settings)
    qtbot.addWidget(win)
    win.resize(1200, 800)
    win.show()
    qtbot.waitExposed(win)
    win.go_to(45.0, 5.0, 14)
    return win


##
#  \brief Provide the window in "Draw track" mode with three waypoints.
#
#       The first segment is horizontal, the second one vertical, both
#       100 pixels long or more.
#
#       Under the offscreen platform with Qt 5, the window can be wider
#       than its size and is laid out again when the length label grows,
#       which moves the viewport centre. The world position of each click
#       is therefore recorded at click time, and the returned pixel
#       positions are computed again from the waypoints.
#
# @param window         main window
# @return               (window, pixel positions of the three waypoints)
#
@pytest.fixture
def drawn(window):
    window.draw_action.setChecked(True)
    view = window.map_view
    center = view.viewport().rect().center()
    offsets = ((-200, 0), (-100, 0), (-100, 150))
    window.clicked_world = []
    for dx, dy in offsets:
        pos = center + QtCore.QPoint(dx, dy)
        window.clicked_world.append(to_world(view, pos))
        click(view, pos)
    positions = [to_pixels(view, point) for point in window.track.points()]
    return window, positions


##
#  \brief The layer draws one disc per waypoint and one line per segment.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_layer_items(qapp):
    scene = QtWidgets.QGraphicsScene()
    track = Track()
    layer = TrackLayer(track, scene)
    assert layer.point_items() == []
    assert layer.line_items() == []
    track.append((45.0, 5.0))
    assert len(layer.point_items()) == 1
    assert layer.line_items() == []
    track.append((45.0, 5.1))
    track.append((45.1, 5.1))
    discs = layer.point_items()
    assert len(discs) == 3
    assert discs[0].brush().color() == QtGui.QColor(START_COLOR)
    assert discs[-1].brush().color() == QtGui.QColor(END_COLOR)
    assert len(layer.line_items()) == 2
    track.clear()
    assert set(scene.items()) == {layer.marker, layer.ring}


##
#  \brief Marked waypoints show their symbol and name, points of interest a badge.
#
#       Points without name have no label. Every kind has its icon.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_mark_items(qapp):
    scene = QtWidgets.QGraphicsScene()
    track = Track()
    layer = TrackLayer(track, scene)
    track.load(
        [(45.0, 5.0), (45.0, 5.1), (45.1, 5.1)],
        [],
        [None, Mark("Col du Coq", "pass"), Mark("", "bridge")],
        [Poi((45.05, 5.0), Mark("Source", "water"))],
    )
    symbols = layer.symbol_items()
    assert len(symbols) == 2
    assert all(not symbol.pixmap().isNull() for symbol in symbols)
    assert symbols[0].pos() == QtCore.QPointF(*geo.latlon_to_world(45.0, 5.1))
    labels = [item.childItems()[0].text() for item in layer.label_items()]
    assert labels == ["Col du Coq", "Source"]
    badges = layer.poi_items()
    assert len(badges) == 1
    assert badges[0].pos() == QtCore.QPointF(*geo.latlon_to_world(45.05, 5.0))
    assert len(layer.point_items()) == 3
    track.set_mark(1, Mark("x" * 50, "pass"))
    assert layer.label_items()[0].childItems()[0].text() == "x" * 29 + "…"
    for kind in KINDS:
        assert not mark_icon(kind).pixmap(SYMBOL_SIZE, SYMBOL_SIZE).isNull()


##
#  \brief The selected point is ringed on the map.
#
# @param drawn          window with three waypoints
#
def test_selection_ring(drawn):
    window, positions = drawn
    ring = window.track_layer.ring
    assert not ring.isVisible()
    click(window.map_view, positions[2])
    assert ring.isVisible()
    assert ring.pos() == QtCore.QPointF(*geo.latlon_to_world(*window.track.points()[2]))
    window.cancel_pair_action.trigger()
    assert not ring.isVisible()


##
#  \brief Segment lines follow their status: solid, dotted grey if pending, dashed red if failed.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_segment_styles(qapp):
    scene = QtWidgets.QGraphicsScene()
    track = Track()
    layer = TrackLayer(track, scene)
    track.append((45.0, 5.0))
    track.default_mode = ROUTED
    track.append((45.0, 5.1))
    track.default_mode = STRAIGHT
    track.append((45.1, 5.1))
    pens = [item.pen() for item in layer.line_items()]
    assert pens[0].style() == Qt.PenStyle.DotLine
    assert pens[0].color() == QtGui.QColor(PENDING_COLOR)
    assert pens[1].style() == Qt.PenStyle.SolidLine
    assert pens[1].color() == QtGui.QColor(LINE_COLOR)
    track.apply_route((45.0, 5.0), (45.0, 5.1), None)
    pen = layer.line_items()[0].pen()
    assert pen.style() == Qt.PenStyle.DashLine
    assert pen.color() == QtGui.QColor(FAILED_COLOR)


##
#  \brief Imported segments are drawn solid blue.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_imported_segment_style(qapp):
    scene = QtWidgets.QGraphicsScene()
    track = Track()
    layer = TrackLayer(track, scene)
    track.load([(45.0, 5.0), (45.1, 5.1)], [(IMPORTED, ((45.0, 5.0), (45.0, 5.1), (45.1, 5.1)))])
    pen = layer.line_items()[0].pen()
    assert pen.style() == Qt.PenStyle.SolidLine
    assert pen.color() == QtGui.QColor(IMPORTED_COLOR)


##
#  \brief The editor ignores the mouse while disabled.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_editor_disabled(qapp):
    track = Track()
    stack = QUndoStack()

    class FakeView:
        def zoom(self):
            return 14

    editor = TrackEditor(track, stack, FakeView())
    assert not editor.click(128.0, 90.0)
    assert len(track) == 0
    editor.set_enabled(True)
    assert editor.click(128.0, 90.0)
    assert len(track) == 1
    assert stack.count() == 1


##
#  \brief Outside "Draw track" mode, clicks do not add waypoints.
#
# @param window         main window under test
#
def test_click_without_draw_mode(window):
    click(window.map_view, QtCore.QPoint(300, 300))
    assert len(window.track) == 0


##
#  \brief Clicks in "Draw track" mode append waypoints.
#
# @param drawn          window with three waypoints
#
def test_click_appends(drawn):
    window, _ = drawn
    assert len(window.track) == 3
    for point, world in zip(window.track.points(), window.clicked_world, strict=True):
        assert geo.latlon_to_world(*point) == pytest.approx(world)
    assert len(window.track_layer.point_items()) == 3


##
#  \brief A click near a segment inserts a waypoint into it.
#
# @param drawn          window with three waypoints
#
def test_click_on_segment_inserts(drawn):
    window, positions = drawn
    middle = (positions[0] + positions[1]) / 2 + QtCore.QPoint(0, 3)
    click(window.map_view, middle)
    points = window.track.points()
    assert len(points) == 4
    # Projected onto the segment, between the first two waypoints.
    _, y = geo.latlon_to_world(*points[1])
    _, y0 = geo.latlon_to_world(*points[0])
    assert y == pytest.approx(y0)
    assert window.undo_stack.undoText() == "Insert waypoint"


##
#  \brief Dragging a waypoint moves it, as one undoable step.
#
# @param drawn          window with three waypoints
#
def test_drag_moves_point(drawn):
    window, positions = drawn
    view = window.map_view
    center_before = view.center_world()
    count = window.undo_stack.count()
    target = positions[1] + QtCore.QPoint(20, -40)
    expected = to_world(view, target)
    drag(view, positions[1], target)
    assert view.center_world() == center_before
    assert geo.latlon_to_world(*window.track.points()[1]) == pytest.approx(expected)
    assert window.undo_stack.count() == count + 1
    assert window.undo_stack.undoText() == "Move waypoint"


##
#  \brief Dragging the track inserts and moves a waypoint as one undoable step.
#
#       The map does not pan during the drag.
#
# @param drawn          window with three waypoints
#
def test_drag_track_inserts_point(drawn):
    window, positions = drawn
    view = window.map_view
    center_before = view.center_world()
    count = window.undo_stack.count()
    middle = (positions[0] + positions[1]) / 2
    target = middle + QtCore.QPoint(0, 60)
    expected = to_world(view, target)
    drag(view, middle, target)
    assert view.center_world() == center_before
    assert len(window.track) == 4
    assert geo.latlon_to_world(*window.track.points()[1]) == pytest.approx(expected)
    assert window.undo_stack.count() == count + 1
    assert window.undo_stack.undoText() == "Insert waypoint"
    window.undo_action.trigger()
    assert len(window.track) == 3


##
#  \brief In "Draw track" mode, the cursor shows what can be dragged.
#
# @param drawn          window with three waypoints
#
def test_hover_cursor(drawn):
    window, positions = drawn
    editor = window.track_editor
    middle = to_world(window.map_view, (positions[0] + positions[1]) / 2)
    point = to_world(window.map_view, positions[1])
    far = to_world(window.map_view, QtCore.QPoint(1000, 100))
    open_hand = QtCore.Qt.CursorShape.OpenHandCursor
    assert editor.hover(*middle) == open_hand
    assert editor.hover(*point) == open_hand
    assert editor.hover(*far) == QtCore.Qt.CursorShape.CrossCursor
    editor.set_enabled(False)
    assert editor.hover(*middle) is None


##
#  \brief Dragging away from waypoints still pans the map.
#
# @param drawn          window with three waypoints
#
def test_drag_elsewhere_pans(drawn):
    window, _ = drawn
    view = window.map_view
    before = view.center_world()
    drag(view, QtCore.QPoint(900, 600), QtCore.QPoint(850, 600))
    assert view.center_world() != before
    assert len(window.track) == 3


##
#  \brief A click on a waypoint selects it; Delete deletes it, Escape drops it.
#
#       The click adds no waypoint. Any change of the track drops the
#       selection.
#
# @param drawn          window with three waypoints
#
def test_click_selects_waypoint(drawn):
    window, positions = drawn
    view = window.map_view
    editor = window.track_editor
    assert not window.delete_point_action.isEnabled()
    click(view, positions[1])
    assert len(window.track) == 3
    assert editor.selection == (WAYPOINT, 1)
    assert window.delete_point_action.isEnabled()
    window.cancel_pair_action.trigger()
    assert editor.selection is None
    assert not window.delete_point_action.isEnabled()

    click(view, positions[1])
    window.delete_point_action.trigger()
    assert len(window.track) == 2
    assert len(window.track.segments()) == 1
    assert editor.selection is None
    assert window.undo_stack.undoText() == "Delete waypoint"

    click(view, positions[0])
    window.draw_action.setChecked(False)
    assert editor.selection is None


##
#  \brief A right click on a waypoint selects it and opens its menu.
#
#       "Name…" marks it, "Remove name" unmarks it and "Delete" deletes it,
#       each as one undoable step. A dismissed menu changes nothing.
#
# @param drawn          window with three waypoints
# @param monkeypatch    pytest monkeypatch fixture
#
def test_right_click_waypoint_menu(drawn, monkeypatch):
    window, positions = drawn
    view = window.map_view
    editor = window.track_editor
    offered = []
    monkeypatch.setattr(
        editor, "choose_point_action", lambda kind, mark: offered.append((kind, mark))
    )
    click(view, positions[1], RIGHT)
    assert offered == [(WAYPOINT, None)]
    assert editor.selection == (WAYPOINT, 1)
    assert len(window.track) == 3

    col = Mark("Col", "pass")
    monkeypatch.setattr(editor, "choose_point_action", lambda kind, mark: NAME)
    monkeypatch.setattr(editor, "edit_mark", lambda kind, mark: None)
    click(view, positions[1], RIGHT)
    assert window.track.marks() == [None, None, None]
    monkeypatch.setattr(editor, "edit_mark", lambda kind, mark: col)
    click(view, positions[1], RIGHT)
    assert window.track.marks() == [None, col, None]
    assert window.undo_stack.undoText() == "Name waypoint"
    assert editor.selection == (WAYPOINT, 1)

    monkeypatch.setattr(editor, "choose_point_action", lambda kind, mark: UNNAME)
    click(view, positions[1], RIGHT)
    assert window.track.marks() == [None, None, None]
    window.undo_action.trigger()
    assert window.track.marks() == [None, col, None]

    monkeypatch.setattr(editor, "choose_point_action", lambda kind, mark: DELETE)
    click(view, positions[1], RIGHT)
    assert len(window.track) == 2
    click(view, QtCore.QPoint(1000, 100), RIGHT)
    assert len(window.track) == 2


##
#  \brief Points of interest are selected, dragged, edited and deleted.
#
#       They win over a waypoint at the same place.
#
# @param drawn          window with three waypoints
# @param monkeypatch    pytest monkeypatch fixture
#
def test_poi_editing(drawn, monkeypatch):
    window, positions = drawn
    view = window.map_view
    editor = window.track_editor
    spring = Mark("Source", "water")
    window.track.add_poi(window.track.points()[2], spring)
    click(view, positions[2])
    assert editor.selection == (POI, 0)

    target = positions[2] + QtCore.QPoint(40, 0)
    expected = to_world(view, target)
    drag(view, positions[2], target)
    assert geo.latlon_to_world(*window.track.pois()[0].point) == pytest.approx(expected)
    assert window.track.points()[2] != window.track.pois()[0].point
    assert window.undo_stack.undoText() == "Move POI"
    assert editor.selection == (POI, 0)

    hut = Mark("Refuge", "shelter")
    monkeypatch.setattr(editor, "choose_point_action", lambda kind, mark: NAME)
    monkeypatch.setattr(editor, "edit_mark", lambda kind, mark: hut)
    click(view, target, RIGHT)
    assert window.track.pois()[0].mark == hut
    assert window.undo_stack.undoText() == "Edit POI"

    window.delete_point_action.trigger()
    assert window.track.pois() == []
    assert window.undo_stack.undoText() == "Delete POI"
    window.undo_action.trigger()
    assert window.track.pois()[0].mark == hut


##
#  \brief The point menu offers what fits the point.
#
# @param drawn          window with three waypoints
# @param monkeypatch    pytest monkeypatch fixture
#
def test_point_menu_entries(drawn, monkeypatch):
    window, _positions = drawn
    editor = window.track_editor
    shown = []

    def fake_exec(menu, *args):
        shown.append([action.text() for action in menu.actions() if not action.isSeparator()])
        return None

    monkeypatch.setattr(QtWidgets.QMenu, "exec", fake_exec)
    assert editor.choose_point_action(WAYPOINT, None) is None
    editor.choose_point_action(WAYPOINT, Mark("Col", "pass"))
    editor.choose_point_action(POI, Mark("Source", "water"))
    assert shown == [
        ["Name…", "Delete"],
        ["Name…", "Remove name", "Delete"],
        ["Edit…", "Delete"],
    ]


##
#  \brief A right click on a segment offers to change its mode.
#
#       The change can be undone. A dismissed menu changes nothing.
#
# @param drawn          window with three waypoints
# @param monkeypatch    pytest monkeypatch fixture
#
def test_right_click_segment_mode(drawn, monkeypatch):
    window, positions = drawn
    editor = window.track_editor
    middle = (positions[0] + positions[1]) / 2
    before = window.track.segments()[0].mode
    other = STRAIGHT if before == ROUTED else ROUTED
    offered = []
    monkeypatch.setattr(editor, "choose_segment_mode", lambda mode: offered.append(mode))
    click(window.map_view, middle, RIGHT)
    assert offered == [before]
    assert window.track.segments()[0].mode == before

    monkeypatch.setattr(editor, "choose_segment_mode", lambda mode: other)
    click(window.map_view, middle, RIGHT)
    assert window.track.segments()[0].mode == other
    assert len(window.track) == 3
    window.undo_action.trigger()
    assert window.track.segments()[0].mode == before


##
#  \brief Undo and redo walk through the operations.
#
# @param drawn          window with three waypoints
#
def test_undo_redo(drawn):
    window, positions = drawn
    full = window.track.points()
    click(window.map_view, positions[0])
    window.delete_point_action.trigger()
    assert len(window.track) == 2
    window.undo_action.trigger()
    assert window.track.points() == full
    window.undo_action.trigger()
    assert len(window.track) == 2
    window.redo_action.trigger()
    assert window.track.points() == full
    window.clear_track_action.trigger()
    assert len(window.track) == 0
    window.undo_action.trigger()
    assert window.track.points() == full


##
#  \brief The status bar shows the track length.
#
# @param drawn          window with three waypoints
#
def test_length_label(drawn):
    window, _ = drawn
    assert window.length_label.text().startswith("Length: ")
    assert window.length_label.text() != "Length: 0 m"
    window.clear_track_action.trigger()
    assert window.length_label.text() == "Length: 0 m"
    assert not window.clear_track_action.isEnabled()


##
#  \brief A calibration pair entry takes the clicks before the track.
#
# @param drawn          window with three waypoints
#
def test_pair_entry_has_priority(drawn, monkeypatch):
    window, positions = drawn
    used = []
    monkeypatch.setattr(window.underlay, "is_picking", lambda: True)
    monkeypatch.setattr(window.underlay, "handle_click", lambda x, y: used.append((x, y)) or True)
    click(window.map_view, QtCore.QPoint(1000, 100))
    click(window.map_view, positions[1])
    assert len(used) == 2
    assert len(window.track) == 3


##
#  \brief The mark dialog is pre-filled and returns the mark entered.
#
# @param qapp           pytest-qt application
#
def test_mark_dialog(qapp):
    dialog = MarkDialog("Name waypoint", Mark("Col", "pass"))
    assert dialog.name_edit.text() == "Col"
    assert dialog.kind_box.currentData() == "pass"
    assert dialog.kind_box.count() == len(KINDS)
    dialog.name_edit.setText("  Pont du Diable ")
    dialog.kind_box.setCurrentIndex(dialog.kind_box.findData("bridge"))
    assert dialog.mark() == Mark("Pont du Diable", "bridge")
    assert MarkDialog("POI").mark() == Mark("", "other")
    assert kind_label("water") == "Drinking water"
    assert kind_label("volcano") == "Other"


##
#  \brief "Add POI" places a point of interest at the next map click.
#
#       It works outside the "Draw track" mode too. The action unchecks
#       itself; a cancelled dialog adds nothing; Escape stops waiting. A
#       click on a waypoint places the point there instead of selecting it.
#
# @param drawn          window with three waypoints
# @param monkeypatch    pytest monkeypatch fixture
#
def test_add_poi(drawn, monkeypatch):
    window, positions = drawn
    view = window.map_view
    editor = window.track_editor
    spring = Mark("Source", "water")
    asked = []
    monkeypatch.setattr(editor, "edit_mark", lambda kind, mark: asked.append(kind) or spring)

    window.add_poi_action.trigger()
    assert window.add_poi_action.isChecked()
    assert window._on_map_hovered(*to_world(view, positions[1])) == Qt.CursorShape.CrossCursor
    click(view, positions[1])
    assert asked == [POI]
    assert not window.add_poi_action.isChecked()
    assert len(window.track) == 3
    assert [poi.mark for poi in window.track.pois()] == [spring]
    assert geo.latlon_to_world(*window.track.pois()[0].point) == pytest.approx(
        to_world(view, positions[1])
    )
    assert window.undo_stack.undoText() == "Add POI"
    assert editor.selection == (POI, 0)

    window.draw_action.setChecked(False)
    window.add_poi_action.trigger()
    click(view, QtCore.QPoint(1000, 100))
    assert len(window.track.pois()) == 2
    assert editor.selection is None

    monkeypatch.setattr(editor, "edit_mark", lambda kind, mark: None)
    window.add_poi_action.trigger()
    click(view, QtCore.QPoint(1000, 200))
    assert len(window.track.pois()) == 2
    assert not window.add_poi_action.isChecked()

    window.add_poi_action.trigger()
    window.cancel_pair_action.trigger()
    assert not window.add_poi_action.isChecked()
    window.undo_action.trigger()
    assert len(window.track.pois()) == 1


##
#  \brief The profile labels marked waypoints by name, else by kind.
#
# @param drawn          window with three waypoints
#
def test_profile_marks(drawn):
    window, _positions = drawn
    assert window.profile_view.marks == [None, None, None]
    window.track.set_mark(0, Mark("Col", "pass"))
    window.track.set_mark(1, Mark("", "water"))
    assert window.profile_view.marks == ["Col", "Drinking water", None]
