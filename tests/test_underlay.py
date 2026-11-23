# Underlay image tests: loading, pair entry, preview, merge, stacking and
# manual retouch.

import numpy as np
import pytest

pytest.importorskip("pytestqt")

from hike import calibration  # noqa: E402
from hike.qt import QtGui, QtWidgets  # noqa: E402
from hike.underlay import Z_IMAGE_ABOVE, Z_IMAGE_BELOW, UnderlayImage  # noqa: E402

# Two pairs placing the 400×300 image at 0.08 world units per pixel,
# without rotation, centred on (120, 65): corners (104, 53) and (136, 77).
PAIRS = (((0.0, 0.0), (104.0, 53.0)), ((400.0, 300.0), (136.0, 77.0)))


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
#  \brief Provide an underlay with the test image loaded, without pairs.
#
# @param qapp           QApplication fixture from pytest-qt
# @param image_file     path of the test image
# @return               UnderlayImage
#
@pytest.fixture
def underlay(qapp, image_file):
    scene = QtWidgets.QGraphicsScene()
    layer = UnderlayImage(scene)
    layer._test_scene = scene  # keep the scene alive
    assert layer.load(image_file)
    return layer


##
#  \brief Enter one pair: image click, then map click.
#
# @param layer          underlay
# @param image_point    (u, v) image pixel clicked first
# @param world_point    (x, y) world point clicked second
#
def enter_pair(layer, image_point, world_point):
    assert layer.begin_pair()
    assert layer.is_picking()
    assert not layer.waits_for_map()
    assert layer.handle_image_click(*image_point)
    assert layer.waits_for_map()
    assert layer.pending() == image_point
    assert layer.handle_click(*world_point)
    assert not layer.is_picking()


##
#  \brief Provide the loaded underlay calibrated by PAIRS.
#
# @param underlay       loaded underlay
# @return               UnderlayImage
#
@pytest.fixture
def calibrated(underlay):
    for image_point, world_point in PAIRS:
        enter_pair(underlay, image_point, world_point)
    return underlay


##
#  \brief A loaded image waits for its pairs: no transform, not on the map.
#
# @param underlay       loaded underlay
#
def test_load(underlay):
    assert underlay.has_image()
    assert underlay.image_size() == (400, 300)
    assert underlay.transform() is None
    assert not underlay.is_calibrated()
    assert not underlay.is_on_map()
    assert underlay.can_edit_pairs()


##
#  \brief An unreadable file is refused and nothing is loaded.
#
# @param qapp           QApplication fixture
# @param tmp_path       pytest temporary directory
#
def test_unreadable_file(qapp, tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    layer = UnderlayImage(QtWidgets.QGraphicsScene())
    assert not layer.load(bad)
    assert not layer.has_image()


##
#  \brief Two pairs calibrate the image exactly (similarity).
#
# @param calibrated     calibrated underlay
#
def test_two_pairs_calibrate(calibrated):
    assert calibrated.is_calibrated()
    assert calibrated.center_world() == pytest.approx((120.0, 65.0))
    scale, angle, _ = calibration.decompose(calibrated.transform())
    assert scale == pytest.approx(0.08)
    assert angle == pytest.approx(0.0, abs=1e-9)
    assert calibrated.residual_metres() == pytest.approx(0.0, abs=1e-6)
    x, y = calibrated.image_to_world(123.0, 45.0)
    assert calibrated.world_to_image(x, y) == pytest.approx((123.0, 45.0))


##
#  \brief Three pairs give an affine fit.
#
#       Removing pairs falls back to a fit on fewer pairs, and drops the
#       transform below two.
#
# @param underlay       loaded underlay
#
def test_three_pairs_and_removal(underlay):
    targets = {(0.0, 0.0): (110.0, 60.0), (400.0, 0.0): (130.0, 61.0), (0.0, 300.0): (111.0, 75.0)}
    for image_point, world_point in targets.items():
        enter_pair(underlay, image_point, world_point)
    for image_point, world_point in targets.items():
        assert underlay.image_to_world(*image_point) == pytest.approx(world_point)
    underlay.remove_pair(2)
    assert len(underlay.pairs()) == 2
    assert underlay.is_calibrated()
    underlay.remove_pair(0)
    assert not underlay.is_calibrated()
    underlay.clear_pairs()
    assert underlay.pairs() == []


##
#  \brief A new image click replaces the pending point; cancel drops it.
#
# @param underlay       loaded underlay
#
def test_pending_point(underlay):
    underlay.begin_pair()
    underlay.handle_image_click(10.0, 20.0)
    underlay.handle_image_click(30.0, 40.0)
    assert underlay.pending() == (30.0, 40.0)
    underlay.cancel_pair()
    assert not underlay.is_picking()
    assert underlay.pairs() == []


##
#  \brief start_pair_at() starts a pair at once (Ctrl + click shortcut).
#
#       During an entry in progress, it replaces the image point instead.
#
# @param underlay       loaded underlay
#
def test_start_pair_at(underlay):
    assert underlay.start_pair_at(10.0, 20.0)
    assert underlay.waits_for_map()
    assert underlay.start_pair_at(30.0, 40.0)
    assert underlay.pending() == (30.0, 40.0)
    assert underlay.handle_click(120.0, 65.0)
    assert len(underlay.pairs()) == 1
    assert not underlay.start_pair_at(-5.0, 10.0)


##
#  \brief An image click outside the image is refused.
#
# @param underlay       loaded underlay
#
def test_click_outside_image(underlay):
    underlay.begin_pair()
    messages = []
    underlay.message.connect(messages.append)
    assert not underlay.handle_image_click(-50.0, 10.0)
    assert not underlay.waits_for_map()
    assert messages and "Outside" in messages[-1]


##
#  \brief Clicks are ignored outside a pair entry.
#
#       A map click before the image click is used but enters nothing.
#
# @param underlay       loaded underlay
#
def test_clicks_need_an_entry(underlay):
    assert not underlay.handle_image_click(10.0, 10.0)
    assert not underlay.handle_click(120.0, 65.0)
    underlay.begin_pair()
    messages = []
    underlay.message.connect(messages.append)
    assert underlay.handle_click(120.0, 65.0)
    assert underlay.pairs() == []
    assert underlay.is_picking()
    assert "image first" in messages[-1]


##
#  \brief The preview needs two pairs, shows the image on the map and stops below two pairs.
#
# @param calibrated     calibrated underlay
#
def test_preview(calibrated):
    calibrated.set_preview(True)
    assert calibrated.is_preview()
    assert calibrated.is_on_map()
    assert calibrated.can_edit_pairs()
    calibrated.remove_pair(0)
    assert not calibrated.is_preview()
    assert not calibrated.is_on_map()


##
#  \brief Without two pairs, neither preview nor merge starts.
#
# @param underlay       loaded underlay
#
def test_modes_need_calibration(underlay):
    underlay.set_preview(True)
    underlay.set_merged(True)
    assert not underlay.is_preview()
    assert not underlay.is_merged()


##
#  \brief Merging shows the image, freezes the pairs and cancels a pair entry.
#
#       Unmerging keeps the pairs.
#
# @param calibrated     calibrated underlay
#
def test_merge(calibrated):
    calibrated.begin_pair()
    calibrated.handle_image_click(10.0, 10.0)
    calibrated.set_merged(True)
    assert calibrated.is_merged()
    assert calibrated.is_on_map()
    assert not calibrated.is_picking()
    assert not calibrated.can_edit_pairs()
    assert not calibrated.begin_pair()
    calibrated.clear_pairs()
    calibrated.remove_pair(0)
    assert len(calibrated.pairs()) == 2
    calibrated.set_merged(False)
    assert not calibrated.is_on_map()
    assert len(calibrated.pairs()) == 2


##
#  \brief The image is drawn above the tiles by default, or below them, and can be hidden.
#
# @param calibrated     calibrated underlay
#
def test_stacking_and_visibility(calibrated):
    calibrated.set_merged(True)
    item = calibrated._item
    assert calibrated.is_above()
    assert item.zValue() == Z_IMAGE_ABOVE
    calibrated.set_above(False)
    assert item.zValue() == Z_IMAGE_BELOW
    calibrated.set_opacity(0.3)
    assert calibrated.opacity() == pytest.approx(0.3)
    calibrated.set_visible(False)
    assert not calibrated.is_on_map()
    calibrated.set_visible(True)
    assert calibrated.is_on_map()


##
#  \brief Manual retouches only apply when merged in "advanced" mode.
#
#       They keep the pairs. Changing the pairs drops them.
#
# @param calibrated     calibrated underlay
#
def test_retouch(calibrated):
    before = calibrated.transform()
    calibrated.translate(1.0, -2.0)
    calibrated.set_merged(True)
    calibrated.translate(1.0, -2.0)
    assert np.array_equal(calibrated.transform(), before)

    calibrated.set_advanced(True)
    assert calibrated.can_retouch()
    calibrated.translate(1.0, -2.0)
    assert calibrated.center_world() == pytest.approx((121.0, 63.0))
    calibrated.scale_rotate_about(2.0, 90.0, *calibrated.center_world())
    assert calibrated.center_world() == pytest.approx((121.0, 63.0))
    scale, angle, _ = calibration.decompose(calibrated.transform())
    assert scale == pytest.approx(0.16)
    assert angle == pytest.approx(90.0)
    assert calibrated.is_retouched()
    assert calibrated.residual_metres() > 0
    assert len(calibrated.pairs()) == 2

    calibrated.set_merged(False)
    calibrated.remove_pair(1)
    enter_pair(calibrated, *PAIRS[1])
    assert not calibrated.is_retouched()
    assert np.allclose(calibrated.transform(), before)


##
#  \brief The scale and rotation fields keep the image centre in place.
#
# @param calibrated     calibrated underlay
#
def test_set_scale_rotation(calibrated):
    calibrated.set_merged(True)
    calibrated.set_advanced(True)
    center = calibrated.center_world()
    mpp, _ = calibrated.scale_rotation()
    calibrated.set_scale_rotation(mpp * 2, 30.0)
    new_mpp, angle = calibrated.scale_rotation()
    assert new_mpp == pytest.approx(mpp * 2)
    assert angle == pytest.approx(30.0)
    assert calibrated.center_world() == pytest.approx(center)


##
#  \brief corners_world() and contains_world() follow the transform.
#
# @param calibrated     calibrated underlay
#
def test_corners_and_contains(calibrated):
    expected = [104.0, 53.0, 136.0, 53.0, 136.0, 77.0, 104.0, 77.0]
    corners = [value for corner in calibrated.corners_world() for value in corner]
    assert corners == pytest.approx(expected)
    assert calibrated.contains_world(120.0, 65.0)
    assert not calibrated.contains_world(103.0, 65.0)
    calibrated.remove()
    assert calibrated.corners_world() == []
    assert not calibrated.contains_world(120.0, 65.0)


##
#  \brief The map markers depend on the image mode.
#
#       Edit mode shows the map points of the pairs. The preview adds the
#       image points. Merged mode shows none.
#
# @param calibrated     calibrated underlay
#
def test_markers(calibrated):
    assert len(calibrated._markers) == 2
    calibrated.set_preview(True)
    assert len(calibrated._markers) == 4
    calibrated.set_merged(True)
    assert calibrated._markers == []


##
#  \brief Removing the image clears the scene.
#
# @param calibrated     calibrated underlay
#
def test_remove(calibrated):
    calibrated.set_preview(True)
    calibrated.remove()
    assert not calibrated.has_image()
    assert calibrated.pairs() == []
    assert not calibrated.is_preview()
    assert calibrated._test_scene.items() == []


##
#  \brief restore() keeps a saved (retouched) transform and the mode.
#
#       With no saved transform, it fits one from the pairs.
#
# @param underlay       loaded underlay
# @param image_file     path of the test image
#
def test_restore(underlay, image_file):
    matrix = [[0.16, 0.0, 90.0], [0.0, 0.16, 40.0]]
    assert underlay.restore(image_file, PAIRS, matrix, retouched=True, merged=True)
    assert np.allclose(underlay.transform(), matrix)
    assert underlay.is_retouched()
    assert underlay.is_merged()
    assert underlay.pairs() == list(PAIRS)
    assert underlay._markers == []

    assert underlay.restore(image_file, PAIRS, preview=True)
    assert not underlay.is_retouched()
    assert underlay.is_preview() and not underlay.is_merged()
    assert underlay.center_world() == pytest.approx((120.0, 65.0))
    assert len(underlay._markers) == 4

    assert not underlay.restore(image_file.with_name("missing.png"), PAIRS)


##
#  \brief set_path() renames the loaded image only.
#
# @param underlay       loaded underlay
# @param tmp_path       pytest temporary directory
#
def test_set_path(underlay, tmp_path):
    underlay.set_path(tmp_path / "image.png")
    assert underlay.path() == tmp_path / "image.png"
    underlay.remove()
    underlay.set_path(tmp_path / "other.png")
    assert underlay.path() is None
