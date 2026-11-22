# Underlay image tests: loading, transform, lock and pair entry.

import numpy as np
import pytest

pytest.importorskip("pytestqt")

from hike import calibration  # noqa: E402
from hike.qt import QtGui, QtWidgets  # noqa: E402
from hike.underlay import PICK_IMAGE, PICK_MAP, PICK_NONE, UnderlayImage  # noqa: E402

VIEW_RECT = (100.0, 50.0, 140.0, 80.0)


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
#  \brief Provide an underlay with the test image loaded.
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
    assert layer.load(image_file, VIEW_RECT)
    return layer


##
#  \brief A loaded image is centred on the view and fills 80 % of it.
#
# @param underlay       loaded underlay
#
def test_initial_placement(underlay):
    assert underlay.has_image()
    assert underlay.image_size() == (400, 300)
    assert underlay.center_world() == pytest.approx((120.0, 65.0))
    scale, angle, _ = calibration.decompose(underlay.transform())
    assert angle == pytest.approx(0.0)
    # 0.8 × min(40 / 400, 30 / 300) = 0.08 world units per pixel.
    assert scale == pytest.approx(0.08)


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
    assert not layer.load(bad, VIEW_RECT)
    assert not layer.has_image()


##
#  \brief image_to_world() and world_to_image() are inverse.
#
# @param underlay       loaded underlay
#
def test_conversions(underlay):
    x, y = underlay.image_to_world(123.0, 45.0)
    assert underlay.world_to_image(x, y) == pytest.approx((123.0, 45.0))


##
#  \brief translate() and scale_rotate_about() move the image.
#
# @param underlay       loaded underlay
#
def test_manual_adjustments(underlay):
    underlay.translate(1.0, -2.0)
    assert underlay.center_world() == pytest.approx((121.0, 63.0))
    underlay.scale_rotate_about(2.0, 90.0, *underlay.center_world())
    assert underlay.center_world() == pytest.approx((121.0, 63.0))
    scale, angle, _ = calibration.decompose(underlay.transform())
    assert scale == pytest.approx(0.16)
    assert angle == pytest.approx(90.0)


##
#  \brief The scale and rotation fields keep the image centre in place.
#
# @param underlay       loaded underlay
#
def test_set_scale_rotation(underlay):
    center = underlay.center_world()
    mpp, _ = underlay.scale_rotation()
    underlay.set_scale_rotation(mpp * 2, 30.0)
    new_mpp, angle = underlay.scale_rotation()
    assert new_mpp == pytest.approx(mpp * 2)
    assert angle == pytest.approx(30.0)
    assert underlay.center_world() == pytest.approx(center)


##
#  \brief Enter one pair: image click, then map click.
#
# @param layer          underlay
# @param image_point    (u, v) image pixel clicked first
# @param world_point    (x, y) world point clicked second
#
def enter_pair(layer, image_point, world_point):
    assert layer.begin_pair()
    assert layer.pick_step() == PICK_IMAGE
    assert layer.handle_click(*layer.image_to_world(*image_point))
    assert layer.pick_step() == PICK_MAP
    assert layer.handle_click(*world_point)
    assert layer.pick_step() == PICK_NONE


##
#  \brief Two pairs calibrate the image exactly (similarity).
#
# @param underlay       loaded underlay
#
def test_two_pairs_calibrate(underlay):
    enter_pair(underlay, (0.0, 0.0), (110.0, 60.0))
    assert len(underlay.pairs()) == 1
    enter_pair(underlay, (400.0, 0.0), (110.0, 70.0))
    assert underlay.image_to_world(0.0, 0.0) == pytest.approx((110.0, 60.0))
    assert underlay.image_to_world(400.0, 0.0) == pytest.approx((110.0, 70.0))
    _, angle, _ = calibration.decompose(underlay.transform())
    assert angle == pytest.approx(90.0)
    assert underlay.residual_metres() == pytest.approx(0.0, abs=1e-6)


##
#  \brief Three pairs give an affine fit; removing one goes back to two.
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
    underlay.clear_pairs()
    assert underlay.pairs() == []


##
#  \brief A first click outside the image is refused.
#
# @param underlay       loaded underlay
#
def test_click_outside_image(underlay):
    underlay.begin_pair()
    messages = []
    underlay.message.connect(messages.append)
    assert underlay.handle_click(*underlay.image_to_world(-50.0, 10.0))
    assert underlay.pick_step() == PICK_IMAGE
    assert messages and "Outside" in messages[-1]


##
#  \brief Clicks are ignored outside a pair entry.
#
# @param underlay       loaded underlay
#
def test_clicks_ignored_without_entry(underlay):
    assert not underlay.handle_click(120.0, 65.0)


##
#  \brief A locked image cannot be changed; unlocking allows it again.
#
# @param underlay       loaded underlay
#
def test_lock(underlay):
    before = underlay.transform()
    underlay.set_locked(True)
    underlay.translate(5.0, 5.0)
    underlay.set_scale_rotation(1.0, 45.0)
    assert not underlay.begin_pair()
    assert np.array_equal(underlay.transform(), before)
    underlay.set_locked(False)
    underlay.translate(5.0, 5.0)
    assert not np.array_equal(underlay.transform(), before)


##
#  \brief Locking cancels a pair entry in progress.
#
# @param underlay       loaded underlay
#
def test_lock_cancels_entry(underlay):
    underlay.begin_pair()
    underlay.set_locked(True)
    assert underlay.pick_step() == PICK_NONE


##
#  \brief Hiding and removing the image.
#
# @param underlay       loaded underlay
#
def test_hide_and_remove(underlay):
    underlay.set_visible(False)
    assert not underlay.is_visible()
    underlay.set_visible(True)
    assert underlay.is_visible()
    enter_pair(underlay, (0.0, 0.0), (110.0, 60.0))
    underlay.remove()
    assert not underlay.has_image()
    assert underlay.pairs() == []
    assert underlay._test_scene.items() == []


##
#  \brief One marker per pair point, plus one for a pending image point.
#
# @param underlay       loaded underlay
#
def test_markers(underlay):
    enter_pair(underlay, (0.0, 0.0), (110.0, 60.0))
    assert len(underlay._markers) == 2
    underlay.begin_pair()
    underlay.handle_click(*underlay.image_to_world(10.0, 10.0))
    assert len(underlay._markers) == 3
