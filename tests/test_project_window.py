# Project tests in the main window: save, reopen, close, unsaved changes
# and GPX export and import (no network).

from pathlib import Path

import gpxpy
import numpy as np
import pytest

pytest.importorskip("pytestqt")

from hike import geo, main_window  # noqa: E402
from hike import project as project_io  # noqa: E402
from hike.main_window import MainWindow  # noqa: E402
from hike.qt import QtCore, QtGui  # noqa: E402
from hike.tiles import TileCache, TileLoader  # noqa: E402
from hike.track import Mark  # noqa: E402


##
#  \brief Write a 400×300 PNG image.
#
# @param qapp           QApplication fixture from pytest-qt
# @param tmp_path       pytest temporary directory
# @return               path of the image file
#
@pytest.fixture
def image_file(qapp, tmp_path):
    image = QtGui.QImage(400, 300, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#ccaa77"))
    path = tmp_path / "scan.png"
    assert image.save(str(path))
    return path


##
#  \brief Provide a factory of main windows sharing temporary settings.
#
#       Each window has its own scratch tile cache. Elevation tiles come
#       from the fake elevation server when asked, otherwise downloads fail
#       as if offline.
#
# @param qtbot          pytest-qt helper
# @param tile_server    fake tile server
# @param elevation_server fake elevation tile server
# @param tmp_path       pytest temporary directory
# @return               callable (name, elevation) → MainWindow
#
@pytest.fixture
def make_window(qtbot, tile_server, elevation_server, tmp_path):
    settings = QtCore.QSettings(str(tmp_path / "hike.ini"), QtCore.QSettings.Format.IniFormat)
    loaders = []

    def make(name="scratch", elevation=False):
        loader = TileLoader(TileCache(tmp_path / name), fetch=tile_server)
        loaders.append(loader)
        elevation_loader = None
        if elevation:
            elevation_loader = TileLoader(
                TileCache(tmp_path / f"{name}-elevation"), fetch=elevation_server
            )
            loaders.append(elevation_loader)
        win = MainWindow(tile_loader=loader, settings=settings, elevation_loader=elevation_loader)
        qtbot.addWidget(win)
        win.go_to(45.0, 5.0, 12)
        return win

    yield make
    for loader in loaders:
        loader.shutdown()


##
#  \brief Load and calibrate the image, merge it, and draw a track.
#
# @param window         main window
# @param image_file     path of the test image
#
def build_work(window, image_file):
    assert window.load_image(image_file)
    center = window.map_view.center_world()
    for image_point, offset in (((0, 0), (-0.01, -0.0075)), ((400, 300), (0.01, 0.0075))):
        window.underlay.begin_pair()
        window.underlay.handle_image_click(*image_point)
        window.underlay.handle_click(center.x() + offset[0], center.y() + offset[1])
    window.image_panel.merge_action.setChecked(True)
    window.image_panel.above_box.setChecked(False)
    window.opacity_slider.setValue(30)
    window.track.append((45.0, 5.0))
    window.track.append((45.01, 5.02))
    window.track.append((45.02, 5.0))


##
#  \brief "Save project as" creates the project folder and names the window.
#
#       Without a project, work already marks the window modified. Saving
#       creates the folder, copies the image and moves the tiles.
#
# @param make_window    window factory
# @param image_file     path of the test image
# @param tmp_path       pytest temporary directory
#
def test_save_project_as(make_window, image_file, tmp_path):
    window = make_window()
    (tmp_path / "scratch" / "12" / "1").mkdir(parents=True)
    (tmp_path / "scratch" / "12" / "1" / "2.png").write_bytes(b"tile")
    scratch_overpass = window.router.cache
    scratch_overpass.put((900, 100), '{"elements": []}')
    assert not window.isWindowModified()
    build_work(window, image_file)
    assert window.is_modified()
    assert window.isWindowModified()

    folder = tmp_path / "Mont Aiguille"
    assert window.save_project_to(folder)
    assert window.project_dir == folder.resolve()
    assert window.windowTitle() == "Hike — Mont Aiguille[*]"
    assert not window.isWindowModified()
    assert window.close_project_action.isEnabled()
    assert window.underlay.path() == folder.resolve() / "image.png"
    assert (folder / "image.png").is_file()
    assert (folder / "cache" / "tiles" / "12" / "1" / "2.png").read_bytes() == b"tile"
    assert not any((tmp_path / "scratch").iterdir())
    assert window.tile_loader.cache.directory == project_io.tiles_dir(folder.resolve())
    assert (folder / "cache" / "overpass" / "900_100.json").is_file()
    assert scratch_overpass.get((900, 100)) is None
    assert window.router.cache.directory == project_io.overpass_dir(folder.resolve())
    assert project_io.read_project(folder).start == pytest.approx((45.0, 5.0, 12))


##
#  \brief "Save project as" refuses a folder that is not empty.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_save_refuses_non_empty_folder(make_window, tmp_path, monkeypatch):
    window = make_window()
    errors = []
    monkeypatch.setattr(window, "show_error", lambda title, text: errors.append(text))
    folder = tmp_path / "busy"
    folder.mkdir()
    (folder / "notes.txt").write_text("x")
    assert not window.save_project_to(folder)
    assert window.project_dir is None
    assert len(errors) == 1


##
#  \brief A saved project reopens in another window in the same state and start position.
#
# @param make_window    window factory
# @param image_file     path of the test image
# @param tmp_path       pytest temporary directory
#
def test_reopen_project(make_window, image_file, tmp_path):
    first = make_window()
    build_work(first, image_file)
    folder = tmp_path / "hike-project"
    assert first.save_project_to(folder)

    second = make_window("scratch2")
    second.go_to(10.0, 10.0, 5)
    assert second.open_project_from(folder)
    assert second.project_state() == first.project_state()
    assert second.underlay.is_merged()
    assert not second.underlay.is_above()
    assert second.opacity_slider.value() == 30
    assert np.allclose(second.underlay.transform(), first.underlay.transform())
    assert second.track.points() == first.track.points()
    assert second.map_view.zoom() == 12
    assert second.map_view.center() == pytest.approx((45.0, 5.0))
    assert not second.isWindowModified()
    assert second.windowTitle() == "Hike — hike-project[*]"


##
#  \brief With a project open, the start position belongs to the project.
#
#       It is saved with the project. The settings keep their own start
#       position.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
#
def test_project_start_position(make_window, tmp_path):
    window = make_window()
    folder = tmp_path / "p"
    assert window.save_project_to(folder)
    window.go_to(44.84, 5.55, 14)
    window.save_start_position()
    assert window.isWindowModified()
    assert not window.settings.contains(main_window.START_LAT_KEY)
    window.go_to(0.0, 0.0, 3)
    assert window.go_to_start_position()
    assert window.map_view.center() == pytest.approx((44.84, 5.55))
    assert window.save_project()
    assert project_io.read_project(folder).start == pytest.approx((44.84, 5.55, 14))


##
#  \brief Undoing back to the saved state clears the "modified" mark.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
#
def test_modified_follows_undo(make_window, tmp_path):
    window = make_window()
    assert window.save_project_to(tmp_path / "p")
    window.draw_action.setChecked(True)
    center = window.map_view.center_world()
    window.track_editor.click(center.x(), center.y())
    assert window.isWindowModified()
    window.undo_action.trigger()
    assert not window.isWindowModified()


##
#  \brief Closing the project empties the window and goes back to the scratch cache.
#
# @param make_window    window factory
# @param image_file     path of the test image
# @param tmp_path       pytest temporary directory
#
def test_close_project(make_window, image_file, tmp_path):
    window = make_window()
    scratch = window.tile_loader.cache
    build_work(window, image_file)
    assert window.save_project_to(tmp_path / "p")
    assert window.close_project()
    assert window.project_dir is None
    assert not window.underlay.has_image()
    assert len(window.track) == 0
    assert window.tile_loader.cache is scratch
    assert window.windowTitle() == "Hike[*]"
    assert not window.close_project_action.isEnabled()


##
#  \brief The unsaved-changes prompt honours "Cancel", "Save" and "Discard".
#
#       "Cancel" keeps the work, "Save" saves it first and "Discard" drops it.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_unsaved_changes(make_window, tmp_path, monkeypatch):
    window = make_window()
    folder = tmp_path / "p"
    assert window.save_project_to(folder)
    window.track.append((45.0, 5.0))

    monkeypatch.setattr(window, "ask_save_changes", lambda: main_window.CANCEL)
    assert not window.close_project()
    assert window.project_dir is not None

    monkeypatch.setattr(window, "ask_save_changes", lambda: main_window.SAVE)
    assert window.close_project()
    assert project_io.read_project(folder).waypoints == [(45.0, 5.0)]

    window.track.append((45.0, 5.0))
    monkeypatch.setattr(window, "ask_save_changes", lambda: main_window.DISCARD)
    assert window.open_project_from(folder)
    assert window.track.points() == [(45.0, 5.0)]


##
#  \brief A damaged project is reported and nothing changes.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_open_damaged_project(make_window, tmp_path, monkeypatch):
    window = make_window()
    errors = []
    monkeypatch.setattr(window, "show_error", lambda title, text: errors.append(text))
    folder = tmp_path / "bad"
    folder.mkdir()
    (folder / project_io.PROJECT_FILE).write_text("{", encoding="utf-8")
    window.track.append((45.0, 5.0))
    assert not window.open_project_from(folder, confirm=False)
    assert len(errors) == 1
    assert window.project_dir is None
    assert len(window.track) == 1


##
#  \brief The GPX export writes the track, with waypoints on request.
#
#       The export action needs two waypoints.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_export_gpx(make_window, tmp_path, monkeypatch):
    window = make_window()
    assert not window.export_gpx_action.isEnabled()
    window.track.append((45.0, 5.0))
    window.track.append((45.01, 5.02))
    assert window.export_gpx_action.isEnabled()

    path = tmp_path / "track.gpx"
    monkeypatch.setattr(window, "choose_gpx_file", lambda proposed, waypoints: (path, True))
    assert window.export_gpx_dialog()
    gpx = gpxpy.parse(path.read_text(encoding="utf-8"))
    assert len(gpx.tracks[0].segments[0].points) == 2
    assert len(gpx.waypoints) == 2

    assert window.export_gpx(path, waypoints=False)
    assert gpxpy.parse(path.read_text(encoding="utf-8")).waypoints == []
    assert "<ele>" not in path.read_text(encoding="utf-8")
    assert "without elevations" in window.statusBar().currentMessage()


##
#  \brief The GPX export proposes the documents folder, then the project folder.
#
# @param qtbot          pytest-qt helper
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_export_gpx_proposed_file(qtbot, make_window, tmp_path, monkeypatch):
    window = make_window(elevation=True)
    window.track.append((45.0, 5.0))
    window.track.append((45.01, 5.02))
    qtbot.waitUntil(lambda: window.profile_view.profile is not None, timeout=5000)
    documents = tmp_path / "Documents"
    monkeypatch.setattr(main_window, "documents_dir", lambda: documents)
    proposed = []
    monkeypatch.setattr(
        window, "choose_gpx_file", lambda path, waypoints: proposed.append(path) or None
    )
    assert not window.export_gpx_dialog()
    assert proposed[-1] == documents / "track.gpx"

    folder = tmp_path / "walk"
    assert window.save_project_to(folder)
    window.export_gpx_dialog()
    assert proposed[-1] == folder / "walk.gpx"


##
#  \brief The documents folder falls back on the home folder when missing.
#
# @param qapp           QApplication fixture from pytest-qt
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_documents_dir(qapp, tmp_path, monkeypatch):
    standard = main_window.QtCore.QStandardPaths
    monkeypatch.setattr(standard, "writableLocation", lambda location: str(tmp_path))
    assert main_window.documents_dir() == tmp_path
    monkeypatch.setattr(standard, "writableLocation", lambda location: str(tmp_path / "none"))
    assert main_window.documents_dir() == Path.home()


##
#  \brief Calibration points never become track waypoints nor reach the GPX file.
#
#       This holds even when the points are entered in "Draw track" mode.
#
# @param make_window    window factory
# @param image_file     path of the test image
# @param tmp_path       pytest temporary directory
#
def test_calibration_stays_out_of_track_and_gpx(make_window, image_file, tmp_path):
    window = make_window()
    window.follow_paths_action.setChecked(False)
    window.draw_action.setChecked(True)
    assert window.load_image(image_file)
    center = window.map_view.center_world()
    for image_point, offset in (((0, 0), (-0.01, -0.0075)), ((400, 300), (0.01, 0.0075))):
        window.underlay.begin_pair()
        window.underlay.handle_image_click(*image_point)
        window._on_map_clicked(center.x() + offset[0], center.y() + offset[1])
    assert len(window.underlay.pairs()) == 2
    assert len(window.track) == 0

    window._on_map_clicked(center.x() - 0.002, center.y())
    window._on_map_clicked(center.x() + 0.002, center.y())
    waypoints = window.track.points()
    assert len(waypoints) == 2

    path = tmp_path / "track.gpx"
    assert window.export_gpx(path, waypoints=True)
    gpx = gpxpy.parse(path.read_text(encoding="utf-8"))
    exported = [(p.latitude, p.longitude) for p in gpx.waypoints]
    exported += [(p.latitude, p.longitude) for p in gpx.tracks[0].segments[0].points]
    assert len(exported) == 4
    for point in exported:
        assert any(point == pytest.approx(w) for w in waypoints)


##
#  \brief The GPX file dialog carries the "Include waypoints" option.
#
# @param qtbot          pytest-qt helper
# @param tmp_path       pytest temporary directory
#
def test_gpx_file_dialog(qtbot, tmp_path):
    from hike.dialogs import GpxFileDialog

    dialog = GpxFileDialog(tmp_path / "walk.gpx", waypoints=True)
    qtbot.addWidget(dialog)
    assert dialog.include_waypoints()
    assert dialog.waypoints_box.parent() is not None
    dialog.waypoints_box.setChecked(False)
    assert not dialog.include_waypoints()


##
#  \brief Elevation tiles move into the project, and the GPX gets elevations.
#
# @param qtbot          pytest-qt helper
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
#
def test_elevation_cache_and_export(qtbot, make_window, tmp_path):
    window = make_window(elevation=True)
    window.track.append((45.0, 5.0))
    window.track.append((45.01, 5.02))
    qtbot.waitUntil(lambda: window.profile_view.profile is not None, timeout=5000)

    folder = tmp_path / "Mont Aiguille"
    assert window.save_project_to(folder)
    assert list((folder / "cache" / "elevation").rglob("*.png"))
    assert not list((tmp_path / "scratch-elevation").rglob("*.png"))
    assert window.elevation_loader.cache.directory == project_io.elevation_dir(folder.resolve())

    path = tmp_path / "track.gpx"
    assert window.export_gpx(path, waypoints=True)
    gpx = gpxpy.parse(path.read_text(encoding="utf-8"))
    assert all(point.elevation is not None for point in gpx.tracks[0].segments[0].points)
    assert all(waypoint.elevation is not None for waypoint in gpx.waypoints)
    assert "without elevations" not in window.statusBar().currentMessage()


DATA_GPX = Path(__file__).parent / "data" / "gpx"


##
#  \brief Importing a GPX file replaces or extends the track, as one undoable step.
#
#       With several tracks in the file, the chosen one is imported. The
#       file name is then proposed by the export.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_import_gpx(make_window, tmp_path, monkeypatch):
    window = make_window()
    asked = []

    def choose(candidates):
        asked.append([candidate.name for candidate in candidates])
        return candidates[2]

    monkeypatch.setattr(window, "choose_gpx_candidate", choose)
    assert window.import_gpx(DATA_GPX / "several.gpx")
    assert asked == [["Morning", "", "Planned"]]
    assert window.track.points() == [(44.0, 4.0), (44.01, 4.0), (44.01, 4.01)]
    assert all(segment.mode == "imported" for segment in window.track.segments())
    assert "3" in window.statusBar().currentMessage()

    monkeypatch.setattr(window, "ask_import_mode", lambda: main_window.APPEND)
    assert window.import_gpx(DATA_GPX / "several.gpx")
    assert len(window.track) == 6
    assert window.track.segments()[2].geometry == ((44.01, 4.01), (44.0, 4.0))

    window.undo_stack.undo()
    assert len(window.track) == 3
    monkeypatch.setattr(window, "ask_import_mode", lambda: main_window.REPLACE)
    assert window.import_gpx(DATA_GPX / "several.gpx")
    assert len(window.track) == 3
    monkeypatch.setattr(window, "ask_import_mode", lambda: None)
    assert not window.import_gpx(DATA_GPX / "several.gpx")
    window.undo_stack.undo()
    window.undo_stack.undo()
    assert len(window.track) == 0

    proposed = []
    monkeypatch.setattr(
        window, "choose_gpx_file", lambda path, waypoints: proposed.append(path) or None
    )
    window.track.append((45.0, 5.0))
    window.track.append((45.01, 5.0))
    window.export_gpx_dialog()
    assert proposed[-1].name == "several.gpx"


##
#  \brief After an import, the map shows the whole track and its points of interest.
#
#       Undoing the import leaves the map where it is.
#
# @param make_window    window factory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_import_gpx_frames_track(make_window, monkeypatch):
    window = make_window()
    window.map_view.set_center(10.0, 20.0, 12)
    monkeypatch.setattr(window, "choose_gpx_candidate", lambda candidates: candidates[2])
    assert window.import_gpx(DATA_GPX / "several.gpx")
    # The "Parking" waypoint of the file becomes a point of interest.
    assert [poi.point for poi in window.track.pois()] == [(45.0, 5.0)]
    lat, lon = window.map_view.center()
    assert 44.0 < lat < 45.0 and 4.0 < lon < 5.0
    left, top, right, bottom = window.map_view._visible_world_rect()
    for point in [(44.0, 4.0), (44.01, 4.0), (44.01, 4.01), (45.0, 5.0)]:
        x, y = geo.latlon_to_world(*point)
        assert left < x < right and top < y < bottom
    zoom = window.map_view.zoom()
    window.undo_stack.undo()
    assert window.map_view.zoom() == zoom
    assert window.map_view.center() == pytest.approx((lat, lon))


##
#  \brief Framing includes the points of interest; a single point is centred.
#
# @param make_window    window factory
#
def test_frame_track(make_window):
    window = make_window()
    window.map_view.set_center(10.0, 20.0, 12)
    window.frame_track()
    assert window.map_view.center() == pytest.approx((10.0, 20.0))

    window.track.append((45.0, 5.0))
    window.frame_track()
    assert window.map_view.center() == pytest.approx((45.0, 5.0))
    assert window.map_view.zoom() == main_window.PLACE_ZOOM

    window.track.add_poi((45.2, 5.4), Mark("", "water"))
    window.frame_track()
    left, top, right, bottom = window.map_view._visible_world_rect()
    for point in [(45.0, 5.0), (45.2, 5.4)]:
        x, y = geo.latlon_to_world(*point)
        assert left < x < right and top < y < bottom


##
#  \brief A file that cannot be imported shows an error and leaves the track alone.
#
# @param make_window    window factory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_import_gpx_error(make_window, monkeypatch):
    window = make_window()
    errors = []
    monkeypatch.setattr(window, "show_error", lambda title, text: errors.append(text))
    assert not window.import_gpx(DATA_GPX / "no_track.gpx")
    assert errors and "no track or route" in errors[0]
    assert len(window.track) == 0
    assert window.undo_stack.count() == 0


##
#  \brief A track exported with its waypoints is imported back with the same waypoints.
#
# @param make_window    window factory
# @param tmp_path       pytest temporary directory
#
def test_export_then_import(make_window, tmp_path):
    window = make_window()
    for point in ((45.0, 5.0), (45.003, 5.002), (45.004, 5.01), (45.01, 5.0)):
        window.track.append(point)
    path = tmp_path / "loop.gpx"
    assert window.export_gpx(path, waypoints=True)
    before = window.track.points()
    window.track.clear()
    assert window.import_gpx(path)
    assert window.track.points() == pytest.approx(before)
