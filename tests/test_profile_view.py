# Elevation profile panel tests: drawing in every state, hover and axes.

import pytest

pytest.importorskip("pytestqt")

from hike.elevation import Profile  # noqa: E402
from hike.profile_view import ProfileView, axis_range, nice_step, ticks  # noqa: E402
from hike.profiler import EMPTY, FAILED, LOADING, READY  # noqa: E402
from hike.qt import QtCore, QtGui  # noqa: E402


##
#  \brief Build a 2 km profile climbing from 1000 m to 1200 m, then back to 1100 m.
#
# @return               elevation.Profile
#
def make_profile():
    distances = tuple(float(d) for d in range(0, 2001, 100))
    elevations = tuple(
        1000.0 + d / 7.5 if d <= 1500 else 1200.0 - (d - 1500) / 5.0 for d in distances
    )
    positions = tuple((45.0 + d / 1e5, 5.0) for d in distances)
    return Profile(
        distances=distances,
        elevations=elevations,
        positions=positions,
        waypoints=(0.0, 1500.0, 2000.0),
        climb=200.0,
        descent=100.0,
        minimum=min(elevations),
        maximum=max(elevations),
    )


##
#  \brief Provide a shown panel.
#
# @param qtbot          pytest-qt helper
# @return               ProfileView, 600 × 160 pixels
#
@pytest.fixture
def view(qtbot):
    widget = ProfileView()
    qtbot.addWidget(widget)
    widget.resize(600, 160)
    widget.show()
    return widget


##
#  \brief Render the panel into an image, which runs paintEvent().
#
# @param widget         ProfileView
# @return               QImage
#
def render(widget):
    image = QtGui.QImage(widget.size(), QtGui.QImage.Format.Format_ARGB32)
    widget.render(image)
    return image


##
#  \brief Send a mouse move to the panel.
#
# @param widget         ProfileView
# @param x              abscissa, pixels
#
def move_mouse(widget, x):
    point = QtCore.QPointF(x, widget.height() / 2)
    event = QtGui.QMouseEvent(
        QtCore.QEvent.Type.MouseMove,
        point,
        QtCore.QPointF(widget.mapToGlobal(point.toPoint())),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    widget.mouseMoveEvent(event)


##
#  \brief Steps are 1, 2 or 5 times a power of ten.
#
def test_nice_step():
    assert nice_step(1000, 4) == 500
    assert nice_step(230, 4) == 100
    assert nice_step(7, 6) == 2
    assert nice_step(0.9, 6) == 0.2


##
#  \brief Axis ranges are widened to round values, and to a smallest span.
#
def test_axis_range_and_ticks():
    assert axis_range(1012, 1188, 4, 20) == (1000, 1200, 50)
    low, high, step = axis_range(1000, 1001, 4, 20)
    assert high - low >= 20
    assert ticks(0, 2000, 500) == [0, 500, 1000, 1500, 2000]
    assert ticks(0, 1900, 500) == [0, 500, 1000, 1500]


##
#  \brief Without profile, the text follows the state, and drawing works.
#
# @param view           panel under test
#
def test_state_texts(view):
    texts = {}
    for state in (EMPTY, LOADING, FAILED):
        view.set_state(state)
        texts[state] = view.message()
        assert not render(view).isNull()
    assert "two waypoints" in texts[EMPTY]
    assert "Loading" in texts[LOADING]
    assert "unavailable" in texts[FAILED]


##
#  \brief A profile is drawn without state text.
#
# @param view           panel under test
#
def test_draw_profile(view):
    view.set_profile(make_profile())
    view.set_state(READY)
    assert view.message() == ""
    assert not render(view).isNull()


##
#  \brief Marked waypoints show their label beside their number.
#
#       A label list shorter than the waypoints leaves the others
#       unmarked; the profile is still drawn.
#
# @param view           panel under test
#
def test_marked_waypoints(view):
    view.set_profile(make_profile())
    view.set_state(READY)
    view.set_marks([None, "Col du Coq " * 10])
    assert view.waypoint_text(1) == ("1", False)
    assert view.waypoint_text(2) == ("2 · " + "Col du Coq " * 10, True)
    assert view.waypoint_text(3) == ("3", False)
    assert not render(view).isNull()


##
#  \brief Hovering emits the position under the mouse; leaving clears it.
#
# @param qtbot          pytest-qt helper
# @param view           panel under test
#
def test_hover(qtbot, view):
    profile = make_profile()
    view.set_profile(profile)
    view.set_state(READY)
    with qtbot.waitSignal(view.hovered) as blocker:
        move_mouse(view, view.width() - 20)
    lat, lon = blocker.args
    distance = view.hover_distance()
    assert 0 < distance <= profile.length
    assert (lat, lon) == pytest.approx(profile.at(distance)[:2])
    assert "km" in view.hover_text(distance)
    assert not render(view).isNull()
    with qtbot.waitSignal(view.left):
        view.set_profile(None)
    assert view.hover_distance() is None
