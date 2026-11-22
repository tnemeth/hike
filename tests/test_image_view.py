# Image view tests: fit, clicks in image pixels, pan, zoom and markers.

import pytest

pytest.importorskip("pytestqt")

from hike.image_view import MAX_ZOOM, ImageView  # noqa: E402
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
# @param modifiers      keyboard modifiers held
#
def send_mouse(widget, kind, pos, button, buttons, modifiers=Qt.KeyboardModifier.NoModifier):
    event = QtGui.QMouseEvent(
        kind,
        QtCore.QPointF(pos),
        QtCore.QPointF(widget.mapToGlobal(pos)),
        button,
        buttons,
        modifiers,
    )
    QtWidgets.QApplication.sendEvent(widget, event)


##
#  \brief Send a wheel event to a widget.
#
# @param widget         receiving widget
# @param pos            QPoint in widget coordinates
# @param delta          vertical angle delta (120 per notch)
#
def send_wheel(widget, pos, delta):
    event = QtGui.QWheelEvent(
        QtCore.QPointF(pos),
        QtCore.QPointF(widget.mapToGlobal(pos)),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, delta),
        NONE,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(widget, event)


##
#  \brief Provide a 400×300 view showing an 800×600 image.
#
#       The whole image fits at half size: image pixel (u, v) shows at
#       viewport pixel (u / 2, v / 2).
#
# @param qtbot          pytest-qt helper
# @param tmp_path       pytest temporary directory
# @return               (view, underlay)
#
@pytest.fixture
def setup(qtbot, tmp_path):
    image = QtGui.QImage(800, 600, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#ccaa77"))
    path = tmp_path / "scan.png"
    assert image.save(str(path))

    scene = QtWidgets.QGraphicsScene()
    underlay = UnderlayImage(scene)
    underlay._test_scene = scene  # keep the scene alive
    view = ImageView(underlay)
    qtbot.addWidget(view)
    view.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    view.resize(400, 300)
    view.show()
    qtbot.waitExposed(view)
    assert underlay.load(path)
    view.fit()
    return view, underlay


##
#  \brief The whole image fits the view.
#
# @param setup          view and underlay
#
def test_fit(setup):
    view, _ = setup
    assert view.zoom() == pytest.approx(1.0)
    assert view.to_image(QtCore.QPointF(200, 150)).x() == pytest.approx(400, abs=1)
    assert view.to_image(QtCore.QPointF(200, 150)).y() == pytest.approx(300, abs=1)


##
#  \brief During a pair entry, the cursor is a cross and a click reports
#         the image pixel.
#
# @param qtbot          pytest-qt helper
# @param setup          view and underlay
#
def test_click_reports_image_point(qtbot, setup):
    view, underlay = setup
    view.clicked.connect(underlay.handle_image_click)
    underlay.begin_pair()
    assert view.viewport().cursor().shape() == Qt.CursorShape.CrossCursor
    with qtbot.waitSignal(view.clicked) as blocker:
        send_mouse(view.viewport(), EVENT.MouseButtonPress, QtCore.QPoint(50, 25), LEFT, LEFT)
        send_mouse(view.viewport(), EVENT.MouseButtonRelease, QtCore.QPoint(50, 25), LEFT, NONE)
    assert blocker.args == pytest.approx([100, 50], abs=1)
    assert underlay.waits_for_map()
    assert len(view.marker_items()) == 1
    underlay.cancel_pair()
    assert view.viewport().cursor().shape() == Qt.CursorShape.ArrowCursor


##
#  \brief A Ctrl + click is reported by its own signal, not as a click.
#
# @param qtbot          pytest-qt helper
# @param setup          view and underlay
#
def test_ctrl_click(qtbot, setup):
    view, _ = setup
    clicks = []
    view.clicked.connect(lambda u, v: clicks.append((u, v)))
    ctrl = Qt.KeyboardModifier.ControlModifier
    pos = QtCore.QPoint(50, 25)
    with qtbot.waitSignal(view.ctrl_clicked) as blocker:
        send_mouse(view.viewport(), EVENT.MouseButtonPress, pos, LEFT, LEFT, ctrl)
        send_mouse(view.viewport(), EVENT.MouseButtonRelease, pos, LEFT, NONE, ctrl)
    assert blocker.args == pytest.approx([100, 50], abs=1)
    assert clicks == []


##
#  \brief Dragging pans the image without emitting a click.
#
# @param setup          view and underlay
#
def test_drag_pans(setup):
    view, _ = setup
    clicks = []
    view.clicked.connect(lambda u, v: clicks.append((u, v)))
    before = view.to_image(QtCore.QPointF(200, 150))
    viewport = view.viewport()
    send_mouse(viewport, EVENT.MouseButtonPress, QtCore.QPoint(200, 150), LEFT, LEFT)
    send_mouse(viewport, EVENT.MouseMove, QtCore.QPoint(150, 130), NONE, LEFT)
    send_mouse(viewport, EVENT.MouseButtonRelease, QtCore.QPoint(150, 130), LEFT, NONE)
    after = view.to_image(QtCore.QPointF(200, 150))
    # 50 × 20 viewport pixels at half size: 100 × 40 image pixels.
    assert after.x() - before.x() == pytest.approx(100, abs=2)
    assert after.y() - before.y() == pytest.approx(40, abs=2)
    assert clicks == []


##
#  \brief The wheel zooms around the cursor, within limits.
#
# @param setup          view and underlay
#
def test_wheel_zoom(setup):
    view, _ = setup
    pos = QtCore.QPoint(100, 75)
    under_cursor = view.to_image(QtCore.QPointF(pos))
    send_wheel(view.viewport(), pos, 120)
    assert view.zoom() == pytest.approx(1.25)
    still = view.to_image(QtCore.QPointF(pos))
    assert still.x() == pytest.approx(under_cursor.x(), abs=2)
    assert still.y() == pytest.approx(under_cursor.y(), abs=2)
    for _ in range(40):
        send_wheel(view.viewport(), pos, 120)
    assert view.zoom() == pytest.approx(MAX_ZOOM)


##
#  \brief Markers show the pairs and the pending point.
#
# @param setup          view and underlay
#
def test_markers(setup):
    view, underlay = setup
    underlay.begin_pair()
    underlay.handle_image_click(10.0, 10.0)
    underlay.handle_click(100.0, 100.0)
    underlay.begin_pair()
    underlay.handle_image_click(700.0, 500.0)
    assert len(view.marker_items()) == 2
    underlay.cancel_pair()
    assert len(view.marker_items()) == 1
    underlay.remove()
    assert view.marker_items() == []
