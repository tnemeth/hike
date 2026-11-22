# Calibration computation tests (pure numpy, no Qt).

import math

import numpy as np
import pytest

from hike import calibration

IMAGE_POINTS = [(10.0, 20.0), (400.0, 50.0), (120.0, 300.0), (350.0, 280.0)]


##
#  \brief Build a reference transform: scale, rotation, translation.
#
# @param scale          world units per pixel
# @param angle          rotation, degrees
# @param shear          shape[0, 1] (0 for a similarity)
# @param aspect         shape[1, 1] (1 for a similarity)
# @return               2×3 transform
#
def reference(scale=0.01, angle=12.0, shear=0.0, aspect=1.0):
    shape = np.array([[1.0, shear], [0.0, aspect]])
    linear = calibration.recompose(scale, angle, shape)
    return calibration.make_transform(linear, (130.0, 90.0))


##
#  \brief Two pairs give back an exact similarity.
#
def test_similarity_from_two_pairs():
    truth = reference()
    world = calibration.apply(truth, IMAGE_POINTS[:2])
    fitted = calibration.fit_transform(IMAGE_POINTS[:2], world)
    assert fitted == pytest.approx(truth, abs=1e-12)


##
#  \brief Three pairs give back an exact affine transform with shear.
#
def test_affine_from_three_pairs():
    truth = reference(shear=0.2, aspect=0.9)
    world = calibration.apply(truth, IMAGE_POINTS[:3])
    fitted = calibration.fit_transform(IMAGE_POINTS[:3], world)
    assert fitted == pytest.approx(truth, abs=1e-12)


##
#  \brief With more pairs than needed, noise is averaged (least squares).
#
def test_least_squares_with_noise():
    truth = reference(shear=0.1)
    world = calibration.apply(truth, IMAGE_POINTS)
    noise = np.array([[1e-4, -1e-4], [-1e-4, 1e-4], [1e-4, 1e-4], [-1e-4, -1e-4]])
    fitted = calibration.fit_affine(IMAGE_POINTS, world + noise)
    # Errors stay of the order of the noise (1e-4 world units).
    assert calibration.apply(fitted, IMAGE_POINTS) == pytest.approx(world, abs=3e-4)
    assert fitted[:, :2] == pytest.approx(truth[:, :2], abs=1e-6)
    assert 0 < calibration.rms_residual(fitted, IMAGE_POINTS, world + noise) < 2e-4


##
#  \brief Degenerate inputs are refused.
#
def test_degenerate_points():
    with pytest.raises(ValueError):
        calibration.fit_similarity([(1, 1)], [(2, 2)])
    with pytest.raises(ValueError):
        calibration.fit_similarity([(1, 1), (1, 1)], [(2, 2), (3, 3)])
    with pytest.raises(ValueError):
        calibration.fit_affine([(0, 0), (1, 1), (2, 2)], [(0, 0), (1, 0), (2, 1)])


##
#  \brief invert() and compose() are consistent.
#
def test_invert_and_compose():
    truth = reference(shear=0.3)
    identity = calibration.compose(calibration.invert(truth), truth)
    assert identity == pytest.approx(calibration.make_transform(np.eye(2), (0, 0)), abs=1e-12)


##
#  \brief decompose() then recompose() gives back the linear part.
#
def test_decompose_recompose():
    truth = reference(scale=0.02, angle=-37.0, shear=0.15, aspect=1.1)
    scale, angle, shape = calibration.decompose(truth)
    assert scale == pytest.approx(0.02)
    assert angle == pytest.approx(-37.0)
    assert shape[1, 0] == pytest.approx(0.0, abs=1e-12)
    assert calibration.recompose(scale, angle, shape) == pytest.approx(truth[:, :2])


##
#  \brief Ground size of a world unit at the equator and at 60° latitude.
#
def test_metres_per_world_unit():
    from hike import geo

    _, equator = geo.latlon_to_world(0.0, 0.0)
    _, north = geo.latlon_to_world(60.0, 0.0)
    assert calibration.metres_per_world_unit(equator) == pytest.approx(156543.03, rel=1e-6)
    assert calibration.metres_per_world_unit(north) == pytest.approx(
        156543.03 * math.cos(math.radians(60.0)), rel=1e-6
    )
