# Main window tests with pytest-qt (no network).

import pytest

pytest.importorskip("pytestqt")

from hike import __version__  # noqa: E402
from hike.geocoder import Place, PlaceSearch  # noqa: E402
from hike.main_window import (  # noqa: E402
    PLACE_ZOOM,
    START_LAT_KEY,
    START_LON_KEY,
    START_ZOOM_KEY,
    MainWindow,
)
from hike.qt import QT_API, QtCore, QtGui  # noqa: E402

PLACES = [
    Place("Mont Aiguille", 44.8417, 5.5536, (44.83, 5.54, 44.85, 5.57)),
    Place("Somewhere", 10.0, 20.0, None),
]


##
#  \brief Provide settings stored in a temporary file.
#
#       Tests never read or write the user's real settings.
#
# @param tmp_path       pytest temporary directory
# @return               QSettings in INI format
#
@pytest.fixture
def settings(tmp_path):
    return QtCore.QSettings(str(tmp_path / "hike.ini"), QtCore.QSettings.Format.IniFormat)


##
#  \brief Provide a main window using fake tile and search services.
#
# @param qtbot          pytest-qt helper, closes the window after the test
# @param tile_loader    loader using the fake tile server
# @param settings       temporary settings
# @return               fresh MainWindow instance
#
@pytest.fixture
def window(qtbot, tile_loader, settings):
    search = PlaceSearch(search=lambda query: list(PLACES))
    win = MainWindow(tile_loader=tile_loader, place_search=search, settings=settings)
    qtbot.addWidget(win)
    return win


##
#  \brief Without a project, the title is the app name with the "modified" placeholder.
#
# @param window         main window under test
#
def test_window_title(window):
    assert window.windowTitle() == "Hike[*]"
    assert not window.isWindowModified()


##
#  \brief The menu bar holds the File, Edit, View and Help menus, in this order.
#
# @param window         main window under test
#
def test_menus_exist(window):
    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == ["&File", "&Edit", "&View", "&Help"]


##
#  \brief The main toolbar is fixed: it can be neither moved nor detached.
#
# @param window         main window under test
#
def test_toolbar_is_fixed(window):
    assert not window.main_toolbar.isMovable()
    assert not window.main_toolbar.isFloatable()


## Theme icon names of the toolbar actions.
TOOLBAR_ICONS = [
    "zoom-in",
    "zoom-out",
    "draw-path",
    "mark-location",
    "routeplanning",
    "edit-undo",
    "edit-redo",
    "merge",
]


##
#  \brief Install a small icon theme holding the toolbar icons.
#
#       The desktop theme is restored after the test.
#
# @param qapp           pytest-qt application
# @param tmp_path       pytest temporary directory
#
@pytest.fixture
def icon_theme(qapp, tmp_path):
    folder = tmp_path / "icons" / "hike-test" / "actions"
    folder.mkdir(parents=True)
    (tmp_path / "icons" / "hike-test" / "index.theme").write_text(
        "[Icon Theme]\nName=hike-test\nDirectories=actions\n\n"
        "[actions]\nSize=22\nType=Scalable\nMinSize=8\nMaxSize=256\n"
    )
    image = QtGui.QImage(22, 22, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtGui.QColor("red"))
    for name in TOOLBAR_ICONS:
        assert image.save(str(folder / f"{name}.png"))
    paths = QtGui.QIcon.themeSearchPaths()
    theme = QtGui.QIcon.themeName()
    QtGui.QIcon.setThemeSearchPaths([str(tmp_path / "icons")])
    QtGui.QIcon.setThemeName("hike-test")
    yield
    QtGui.QIcon.setThemeSearchPaths(paths)
    QtGui.QIcon.setThemeName(theme)


##
#  \brief The toolbar buttons follow the desktop style setting.
#
# @param window         main window under test
#
def test_toolbar_follows_desktop_style(window):
    style = window.main_toolbar.toolButtonStyle()
    assert style == QtCore.Qt.ToolButtonStyle.ToolButtonFollowStyle


##
#  \brief Every toolbar action takes its icon from the desktop icon theme.
#
# @param icon_theme     theme holding the toolbar icons
# @param window         main window under test
#
def test_toolbar_icons_come_from_theme(icon_theme, window):
    actions = [action for action in window.main_toolbar.actions() if not action.isSeparator()]
    with_icon = [action for action in actions if not action.icon().isNull()]
    assert len(with_icon) == len(TOOLBAR_ICONS)


##
#  \brief The status bar shows the drawing help and the zoom level after start-up.
#
# @param window         main window under test
#
def test_status_bar(window):
    assert "Draw track" in window.hint_label.text()
    assert window.zoom_label.text() == f"Zoom {window.map_view.zoom()}"


##
#  \brief In "Draw track" mode, the status bar keeps the drawing help and the cursor is a cross.
#
# @param window         main window under test
#
def test_draw_mode_hint_and_cursor(window):
    assert window._on_map_hovered(100.0, 100.0) is None
    window.draw_action.setChecked(True)
    assert window.hint_label.text() == window.draw_action.toolTip()
    assert window._on_map_hovered(100.0, 100.0) == QtCore.Qt.CursorShape.CrossCursor
    window.draw_action.setChecked(False)
    assert "Draw track" in window.hint_label.text()
    assert window._on_map_hovered(100.0, 100.0) is None


##
#  \brief The zoom actions change the map zoom and the status bar.
#
# @param window         main window under test
#
def test_zoom_actions(window):
    start = window.map_view.zoom()
    window.zoom_in_action.trigger()
    assert window.map_view.zoom() == start + 1
    assert window.zoom_label.text() == f"Zoom {start + 1}"
    window.zoom_out_action.trigger()
    assert window.map_view.zoom() == start


##
#  \brief go_to() centres the map on the given coordinates.
#
# @param window         main window under test
#
def test_go_to(window):
    window.go_to(45.5, 6.25, 13)
    assert window.map_view.zoom() == 13
    assert window.map_view.center() == pytest.approx((45.5, 6.25))


##
#  \brief A place with an extent is fitted; one without uses PLACE_ZOOM.
#
# @param window         main window under test
#
def test_show_place(window):
    window.map_view.resize(800, 600)
    window.show_place(PLACES[0])
    lat, lon = window.map_view.center()
    assert 44.83 < lat < 44.85 and 5.54 < lon < 5.57
    window.show_place(PLACES[1])
    assert window.map_view.zoom() == PLACE_ZOOM
    assert window.map_view.center() == pytest.approx((10.0, 20.0))


##
#  \brief A search with several results asks the user, then moves the map.
#
# @param qtbot          pytest-qt helper
# @param window         main window under test
# @param monkeypatch    pytest monkeypatch fixture
#
def test_search_with_choice(qtbot, window, monkeypatch):
    monkeypatch.setattr(window, "choose_place", lambda places: places[1])
    window.search_field.setText("anything")
    with qtbot.waitSignal(window.place_search.finished, timeout=5000):
        window.search_place()
    assert window.map_view.center() == pytest.approx((10.0, 20.0))


##
#  \brief A search without result leaves the map and says so.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake tile server
# @param settings       temporary settings
#
def test_search_without_result(qtbot, tile_loader, settings):
    win = MainWindow(
        tile_loader=tile_loader,
        place_search=PlaceSearch(search=lambda q: []),
        settings=settings,
    )
    qtbot.addWidget(win)
    before = win.map_view.center()
    win.search_field.setText("nowhere")
    with qtbot.waitSignal(win.place_search.finished, timeout=5000):
        win.search_place()
    assert win.map_view.center() == before
    assert "nowhere" in win.statusBar().currentMessage()


##
#  \brief Without a saved start position, nothing is applied.
#
# @param window         main window under test
#
def test_no_start_position(window):
    assert window.start_position() is None
    assert not window.go_to_start_position()


##
#  \brief The current view is saved, then restored by "Go to start".
#
# @param window         main window under test
# @param settings       temporary settings
#
def test_save_and_go_to_start_position(window, settings):
    window.go_to(45.18, 5.72, 15)
    window.save_start_position()
    assert settings.contains(START_LAT_KEY)
    window.go_to(0.0, 0.0, 3)
    window.go_to_start_action.trigger()
    assert window.map_view.zoom() == 15
    assert window.map_view.center() == pytest.approx((45.18, 5.72))


##
#  \brief A new window opens on the saved start position.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake tile server
# @param settings       temporary settings
#
def test_window_opens_on_start_position(qtbot, tile_loader, settings):
    settings.setValue(START_LAT_KEY, 44.84)
    settings.setValue(START_LON_KEY, 5.55)
    settings.setValue(START_ZOOM_KEY, 13)
    win = MainWindow(tile_loader=tile_loader, settings=settings)
    qtbot.addWidget(win)
    assert win.map_view.zoom() == 13
    assert win.map_view.center() == pytest.approx((44.84, 5.55))


##
#  \brief Unreadable saved values are ignored.
#
# @param window         main window under test
# @param settings       temporary settings
#
def test_corrupt_start_position_is_ignored(window, settings):
    settings.setValue(START_LAT_KEY, "north")
    settings.setValue(START_LON_KEY, 5.55)
    settings.setValue(START_ZOOM_KEY, 13)
    assert window.start_position() is None


##
#  \brief The "About" text gives the versions and the map attribution.
#
# @param window         main window under test
#
def test_about_text(window):
    text = window.about_text()
    assert __version__ in text
    assert QT_API in text
    assert "OpenStreetMap" in text
    assert "Terrain Tiles" in text


##
#  \brief The profile panel sits below the map, with its toggle in the View menu.
#
# @param window         main window under test
#
def test_profile_dock(window):
    dock = window.profile_dock
    assert window.dockWidgetArea(dock) == QtCore.Qt.DockWidgetArea.BottomDockWidgetArea
    assert dock.widget() is window.profile_view
    view_menu = window.menuBar().actions()[2].menu()
    assert dock.toggleViewAction() in view_menu.actions()


##
#  \brief The status bar shows the climb once the profile is ready.
#
#       The label is hidden without profile. Hovering the profile shows the
#       marker on the map.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake tile server
# @param elevation_loader loader using the fake elevation server
# @param settings       temporary settings
#
def test_elevation_in_status_bar(qtbot, tile_loader, elevation_loader, settings):
    win = MainWindow(tile_loader=tile_loader, settings=settings, elevation_loader=elevation_loader)
    qtbot.addWidget(win)
    assert win.elevation_label.isHidden()
    win.track.append((45.0, 5.0))
    win.track.append((45.01, 5.01))
    qtbot.waitUntil(lambda: win.profile_view.profile is not None, timeout=5000)
    assert not win.elevation_label.isHidden()
    assert "↑" in win.elevation_label.text()
    win.profile_view.hovered.emit(45.005, 5.005)
    assert win.track_layer.marker.isVisible()
    win.profile_view.left.emit()
    assert not win.track_layer.marker.isVisible()
    win.track.clear()
    assert win.elevation_label.isHidden()
