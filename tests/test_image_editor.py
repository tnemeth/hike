# Image editor tests: dragging the merged image in "advanced" mode and
# hover cursor (no network).

import pytest

pytest.importorskip("pytestqt")

from hike import geo  # noqa: E402
from hike.image_editor import ImageEditor  # noqa: E402
from hike.map_view import MapView  # noqa: E402
from hike.qt import QtCore, QtGui, QtWidgets  # noqa: E402
from hike.underlay import UnderlayImage  # noqa: E402

Qt = QtCore.Qt
EVENT = QtCore.QEvent.Type
LEFT = Qt.MouseButton.LeftButton
NONE = Qt.MouseButton.NoButton


##
#  \brief Send a mouse event to a widget.
#
# @param widget         receiving widget
# @param kind           QEvent type (press, move or release)
# @param pos            QPoint in widget coordinates
# @param button         button that changed state
# @param buttons        buttons held during the event
#
def send_mouse(widget, kind, pos, button, buttons):
    event = QtGui.QMouseEvent(
        kind,
        QtCore.QPointF(pos),
        QtCore.QPointF(widget.mapToGlobal(pos)),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(widget, event)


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
#  \brief Move the mouse over the map view without button.
#
# @param view           MapView
# @param pos            QPoint in viewport pixels
# @return               cursor shape shown afterwards
#
def hover(view, pos):
    send_mouse(view.viewport(), EVENT.MouseMove, pos, NONE, NONE)
    return view.viewport().cursor().shape()


##
#  \brief Convert a viewport point to world coordinates.
#
# @param view           MapView
# @param x              viewport abscissa, pixels
# @param y              viewport ordinate, pixels
# @return               (x, y) world coordinates
#
def to_world(view, x, y):
    center = view.center_world()
    scale = geo.zoom_scale(view.zoom())
    rect = view.viewport().rect()
    return (
        center.x() + (x - rect.width() / 2.0) / scale,
        center.y() + (y - rect.height() / 2.0) / scale,
    )


##
#  \brief Provide a map view with a merged 400×300 image and its editor.
#
#       The image is in "advanced" mode and the editor is hooked to the view.
#       The 800×600 view is centred on (45, 5) at zoom 14. Two pairs put
#       the image corners at viewport pixels (80, 60) and (720, 540).
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake tile server
# @param tmp_path       pytest temporary directory
# @return               (view, underlay)
#
@pytest.fixture
def setup(qtbot, tile_loader, tmp_path):
    image = QtGui.QImage(400, 300, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#ccaa77"))
    path = tmp_path / "scan.png"
    assert image.save(str(path))

    view = MapView(tile_loader)
    qtbot.addWidget(view)
    view.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    view.resize(800, 600)
    view.show()
    qtbot.waitExposed(view)
    view.set_center(45.0, 5.0, 14)
    underlay = UnderlayImage(view.scene())
    assert underlay.load(path)
    for image_point, pixel in (((0, 0), (80, 60)), ((400, 300), (720, 540))):
        underlay.begin_pair()
        underlay.handle_image_click(*image_point)
        underlay.handle_click(*to_world(view, *pixel))
    underlay.set_merged(True)
    underlay.set_advanced(True)
    editor = ImageEditor(underlay)
    view.press_handler = editor.press
    view.hover_handler = editor.hover
    return view, underlay


##
#  \brief Dragging inside the image moves it; the map stays.
#
# @param setup          view and underlay
#
def test_drag_inside_moves_image(setup):
    view, underlay = setup
    view_center = view.center_world()
    image_center = underlay.center_world()
    drag(view, QtCore.QPoint(400, 300), QtCore.QPoint(450, 280))
    scale = geo.zoom_scale(view.zoom())
    assert view.center_world() == view_center
    assert underlay.center_world() == pytest.approx(
        (image_center[0] + 50 / scale, image_center[1] - 20 / scale)
    )
    assert len(underlay.pairs()) == 2
    assert underlay.is_retouched()


##
#  \brief Dragging outside the image pans the map; the image stays.
#
# @param setup          view and underlay
#
def test_drag_outside_pans_map(setup):
    view, underlay = setup
    view_center = view.center_world()
    image_center = underlay.center_world()
    drag(view, QtCore.QPoint(40, 300), QtCore.QPoint(10, 300))
    scale = geo.zoom_scale(view.zoom())
    assert view.center_world().x() == pytest.approx(view_center.x() + 30 / scale)
    assert underlay.center_world() == pytest.approx(image_center)


##
#  \brief Without "advanced" mode, dragging the image pans the map.
#
# @param setup          view and underlay
#
def test_no_drag_without_advanced(setup):
    view, underlay = setup
    underlay.set_advanced(False)
    image_center = underlay.center_world()
    drag(view, QtCore.QPoint(400, 300), QtCore.QPoint(450, 300))
    assert underlay.center_world() == pytest.approx(image_center)
    assert not underlay.is_retouched()


##
#  \brief The cursor shows an open hand over a movable image only.
#
# @param setup          view and underlay
#
def test_hover_cursor(setup):
    view, underlay = setup
    assert hover(view, QtCore.QPoint(400, 300)) == Qt.CursorShape.OpenHandCursor
    assert hover(view, QtCore.QPoint(40, 300)) == Qt.CursorShape.ArrowCursor
    underlay.set_advanced(False)
    assert hover(view, QtCore.QPoint(400, 300)) == Qt.CursorShape.ArrowCursor
