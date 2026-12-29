# Image panel and main window image integration tests (no network).

import pytest

pytest.importorskip("pytestqt")

from hike.main_window import IMAGE_MAP_OPACITY, MainWindow  # noqa: E402
from hike.qt import QtCore, QtGui, QtWidgets  # noqa: E402

Qt = QtCore.Qt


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
#  \brief Provide a shown main window using fake services.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake tile server
# @param tmp_path       pytest temporary directory
# @return               MainWindow
#
@pytest.fixture
def window(qtbot, tile_loader, tmp_path):
    settings = QtCore.QSettings(str(tmp_path / "hike.ini"), QtCore.QSettings.Format.IniFormat)
    win = MainWindow(tile_loader=tile_loader, settings=settings)
    qtbot.addWidget(win)
    win.resize(1200, 800)
    win.show()
    qtbot.waitExposed(win)
    win.go_to(45.0, 5.0, 12)
    return win


##
#  \brief Enter two pairs placing the image around the view centre.
#
# @param window         main window with an image loaded
#
def calibrate(window):
    center = window.map_view.center_world()
    for image_point, offset in (((0, 0), (-0.01, -0.0075)), ((400, 300), (0.01, 0.0075))):
        window.image_panel.add_pair_button.click()
        window.image_view.clicked.emit(*image_point)
        window.underlay.handle_click(center.x() + offset[0], center.y() + offset[1])
    assert window.underlay.is_calibrated()


##
#  \brief Without image, the image controls are disabled and the image view hidden.
#
# @param window         main window under test
#
def test_controls_disabled_without_image(window):
    panel = window.image_panel
    assert not panel.merge_action.isEnabled()
    assert not panel.preview_action.isEnabled()
    assert not panel.above_box.isEnabled()
    assert not window.remove_image_action.isEnabled()
    assert not window.image_view.isVisible()


##
#  \brief Loading an image shows it beside the map, not on it.
#
# @param window         main window under test
# @param image_file     test image
#
def test_load_image(window, image_file):
    assert window.load_image(str(image_file))
    assert window.underlay.has_image()
    assert window.image_view.isVisible()
    sizes = window.splitter.sizes()
    assert abs(sizes[0] - sizes[1]) <= 2
    assert not window.underlay.is_on_map()
    assert window.opacity_slider.value() == 100
    assert not window.image_panel.merge_action.isEnabled()
    assert window.image_panel.add_pair_button.isEnabled()
    assert window.remove_image_action.isEnabled()
    assert "Add pair" in window.image_panel.hint_label.text()


##
#  \brief The image view fits the image once shown, even if loaded while hidden.
#
# @param window         main window under test
# @param image_file     test image (400×300)
#
def test_image_view_fits_after_load(window, image_file):
    window.load_image(str(image_file))
    view = window.image_view
    viewport = view.viewport().rect()
    expected = min(viewport.width() / 400, viewport.height() / 300)
    assert view.transform().m11() == pytest.approx(expected, rel=1e-3)
    assert view.zoom() == pytest.approx(1.0)


##
#  \brief A pair is entered by a click on the image view, then one on the map.
#
#       The entry starts with "Add pair". Esc cancels a pair entry.
#
# @param qtbot          pytest-qt helper
# @param window         main window under test
# @param image_file     test image
#
def test_pair_entry_between_views(qtbot, window, image_file):
    window.load_image(str(image_file))
    panel = window.image_panel
    window.image_view.clicked.emit(100.0, 50.0)
    assert not window.underlay.is_picking()
    panel.add_pair_button.click()
    assert not panel.add_pair_button.isEnabled()
    assert panel.cancel_button.isEnabled()
    window.image_view.clicked.emit(100.0, 50.0)
    assert window.underlay.waits_for_map()
    assert window._on_map_hovered(0.0, 0.0) == Qt.CursorShape.CrossCursor
    viewport = window.map_view.viewport()
    center = QtCore.QPoint(viewport.width() // 2, viewport.height() // 2)
    qtbot.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=center)
    assert len(window.underlay.pairs()) == 1
    assert panel.pair_list.count() == 1

    panel.add_pair_button.click()
    window.image_view.clicked.emit(200.0, 100.0)
    window.cancel_pair_action.trigger()
    assert not window.underlay.is_picking()
    assert len(window.underlay.pairs()) == 1


##
#  \brief Ctrl + click on the image view starts a pair at that point.
#
# @param window         main window under test
# @param image_file     test image
#
def test_ctrl_click_starts_pair(window, image_file):
    window.load_image(str(image_file))
    window.image_view.ctrl_clicked.emit(100.0, 50.0)
    assert window.underlay.waits_for_map()
    assert window.underlay.pending() == (100.0, 50.0)
    assert window.image_panel.cancel_button.isEnabled()


##
#  \brief The preview shows the image on the map and stops below two pairs.
#
#       The image view stays visible and the top layer is half transparent.
#
# @param window         main window under test
# @param image_file     test image
#
def test_preview(window, image_file):
    window.load_image(str(image_file))
    calibrate(window)
    panel = window.image_panel
    assert panel.preview_action.isEnabled()
    panel.preview_action.trigger()
    assert window.underlay.is_on_map()
    assert window.image_view.isVisible()
    assert window.opacity_slider.value() == IMAGE_MAP_OPACITY
    assert window.underlay.opacity() == pytest.approx(IMAGE_MAP_OPACITY / 100)
    panel.pair_list.setCurrentRow(0)
    panel.remove_pair_button.click()
    assert not panel.preview_action.isChecked()
    assert not window.underlay.is_on_map()


##
#  \brief Merging shows the image on the map, hides the image view and freezes the pairs.
#
#       A new press goes back to editing.
#
# @param window         main window under test
# @param image_file     test image
#
def test_merge(window, image_file):
    window.load_image(str(image_file))
    calibrate(window)
    panel = window.image_panel
    panel.merge_action.trigger()
    assert window.underlay.is_merged()
    assert window.underlay.is_on_map()
    assert not window.image_view.isVisible()
    assert not panel.preview_action.isEnabled()
    assert not panel.clear_pairs_button.isEnabled()
    assert window.image_panel.merge_action in window.main_toolbar.actions()
    panel.merge_action.trigger()
    assert not window.underlay.is_merged()
    assert window.image_view.isVisible()
    assert len(window.underlay.pairs()) == 2


##
#  \brief The opacity slider acts on the top layer.
#
#       This is the image by default, drawn above the map. It is the map when
#       the image is below it.
#
# @param window         main window under test
# @param image_file     test image
#
def test_opacity_on_top_layer(window, image_file):
    window.load_image(str(image_file))
    calibrate(window)
    window.image_panel.merge_action.trigger()
    window.opacity_slider.setValue(30)
    assert window.image_panel.above_box.isChecked()
    assert window.opacity_label.text() == "Image opacity:"
    assert window.map_view.map_opacity() == pytest.approx(1.0)
    assert window.underlay.opacity() == pytest.approx(0.3)
    window.image_panel.above_box.setChecked(False)
    assert window.opacity_label.text() == "Map opacity:"
    assert window.map_view.map_opacity() == pytest.approx(0.3)
    assert window.underlay.opacity() == pytest.approx(1.0)


##
#  \brief "Advanced" mode shows the retouch fields, usable once merged.
#
#       Both the fields and Ctrl / Shift + wheel retouch the image.
#
# @param window         main window under test
# @param image_file     test image
#
def test_advanced_mode(window, image_file):
    window.load_image(str(image_file))
    calibrate(window)
    panel = window.image_panel
    assert not panel.advanced_group.isVisibleTo(panel)
    panel.advanced_box.setChecked(True)
    assert panel.advanced_group.isVisibleTo(panel)
    assert not panel.advanced_group.isEnabled()
    x, y = window.underlay.center_world()
    assert not window.map_view.wheel_handler(1, Qt.KeyboardModifier.ControlModifier, x, y)

    panel.merge_action.trigger()
    assert panel.advanced_group.isEnabled()
    panel.rotation_box.setValue(15.0)
    assert window.underlay.scale_rotation()[1] == pytest.approx(15.0)
    mpp, angle = window.underlay.scale_rotation()
    assert window.map_view.wheel_handler(1, Qt.KeyboardModifier.ControlModifier, x, y)
    assert window.underlay.scale_rotation()[0] == pytest.approx(mpp * 1.02, rel=1e-6)
    assert window.map_view.wheel_handler(2, Qt.KeyboardModifier.ShiftModifier, x, y)
    assert window.underlay.scale_rotation()[1] == pytest.approx(angle + 1.0)
    assert "Retouched by hand" in panel.fit_label.text()


##
#  \brief "Remove image" drops the image and hides its view.
#
# @param window         main window under test
# @param image_file     test image
#
def test_remove_image(window, image_file):
    window.load_image(str(image_file))
    calibrate(window)
    window.remove_image_action.trigger()
    assert not window.underlay.has_image()
    assert not window.image_view.isVisible()
    assert not window.image_panel.merge_action.isEnabled()


##
#  \brief An unreadable file shows a warning and loads nothing.
#
# @param window         main window under test
# @param tmp_path       pytest temporary directory
# @param monkeypatch    pytest monkeypatch fixture
#
def test_load_unreadable_image(window, tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *args: warnings.append(args))
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"nope")
    assert not window.load_image(str(bad))
    assert warnings


##
#  \brief The calibration residual uses the decimal separator of the language.
#
# @param window         main window under test
# @param image_file     image to load
# @param language       language of the default QLocale
# @param residual       expected text of the residual
#
@pytest.mark.parametrize(("language", "residual"), [("en", "0.0 m"), ("fr", "0,0 m")])
def test_residual_follows_the_language(window, image_file, language, residual):
    window.load_image(str(image_file))
    calibrate(window)
    previous = QtCore.QLocale()
    QtCore.QLocale.setDefault(QtCore.QLocale(language))
    try:
        window.image_panel.refresh()
        assert window.image_panel.fit_label.text().endswith(residual)
    finally:
        QtCore.QLocale.setDefault(previous)
