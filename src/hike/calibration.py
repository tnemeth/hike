# Underlay image calibration: transforms from image pixels to world
# coordinates (see D2).
#
# A transform is a 2×3 numpy array M: world = M[:, :2] @ (u, v) + M[:, 2],
# where (u, v) are image pixel coordinates and world coordinates follow
# hike.geo (y grows southwards, so a positive angle turns clockwise on
# screen).

import math

import numpy as np

from hike import geo

# Mean Earth circumference used by Web Mercator, metres.
EARTH_CIRCUMFERENCE = 40075016.686


##
#  \brief Build a transform from its linear part and translation.
#
#       Both parts are converted to floats and copied into a new 2×3 matrix.
#
# @param linear         2×2 array-like
# @param translation    (tx, ty) in world units
# @return               2×3 numpy array
#
def make_transform(linear, translation):
    matrix = np.zeros((2, 3))
    matrix[:, :2] = np.asarray(linear, dtype=float)
    matrix[:, 2] = np.asarray(translation, dtype=float)
    return matrix


##
#  \brief Apply a transform to points.
#
#       The input is reshaped to (n, 2), so a single (u, v) pair also works and
#       gives a (1, 2) result.
#
# @param matrix         2×3 transform
# @param points         (n, 2) array-like of image points
# @return               (n, 2) numpy array of world points
#
def apply(matrix, points):
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    return points @ matrix[:, :2].T + matrix[:, 2]


##
#  \brief Return the inverse transform (world → image).
#
#       The linear part is inverted and the translation is mapped back through
#       it. A linear part with a near-zero determinant is rejected.
#
# @param matrix         2×3 invertible transform
# @return               2×3 numpy array
# @retval ValueError    raised when the transform is not invertible
#
def invert(matrix):
    linear = matrix[:, :2]
    if abs(np.linalg.det(linear)) < 1e-300:
        raise ValueError("transform is not invertible")
    inverse = np.linalg.inv(linear)
    return make_transform(inverse, -inverse @ matrix[:, 2])


##
#  \brief Compose two transforms: first `inner`, then `outer`.
#
#       The result maps a point exactly as apply(outer, apply(inner, p)) does,
#       in a single matrix.
#
# @param outer          2×3 transform applied last
# @param inner          2×3 transform applied first
# @return               2×3 numpy array
#
def compose(outer, inner):
    linear = outer[:, :2] @ inner[:, :2]
    return make_transform(linear, outer[:, :2] @ inner[:, 2] + outer[:, 2])


##
#  \brief Fit a similarity (translation, uniform scale, rotation).
#
#       Exact with two pairs, least squares with more.
#
# @param image_points   (n, 2) image points, n >= 2
# @param world_points   (n, 2) matching world points
# @return               2×3 transform
# @retval ValueError    raised when the points are fewer than two or
#                       coincide
#
def fit_similarity(image_points, world_points):
    src = np.asarray(image_points, dtype=float).reshape(-1, 2)
    dst = np.asarray(world_points, dtype=float).reshape(-1, 2)
    if len(src) < 2 or len(src) != len(dst):
        raise ValueError("a similarity needs at least two point pairs")
    if np.ptp(src, axis=0).max() < 1e-9 or np.ptp(dst, axis=0).max() < 1e-12:
        raise ValueError("control points coincide")
    # Unknowns (a, b, tx, ty): x = a·u − b·v + tx, y = b·u + a·v + ty.
    rows = []
    values = []
    for (u, v), (x, y) in zip(src, dst, strict=True):
        rows.append((u, -v, 1.0, 0.0))
        values.append(x)
        rows.append((v, u, 0.0, 1.0))
        values.append(y)
    (a, b, tx, ty), *_ = np.linalg.lstsq(np.array(rows), np.array(values), rcond=None)
    return make_transform([[a, -b], [b, a]], [tx, ty])


##
#  \brief Fit a general affine transform.
#
#       Exact with three pairs, least squares with more.
#
# @param image_points   (n, 2) image points, n >= 3, not all aligned
# @param world_points   (n, 2) matching world points
# @return               2×3 transform
# @retval ValueError    raised when the points are fewer than three or
#                       aligned
#
def fit_affine(image_points, world_points):
    src = np.asarray(image_points, dtype=float).reshape(-1, 2)
    dst = np.asarray(world_points, dtype=float).reshape(-1, 2)
    if len(src) < 3 or len(src) != len(dst):
        raise ValueError("an affine transform needs at least three point pairs")
    design = np.hstack([src, np.ones((len(src), 1))])
    if np.linalg.matrix_rank(design, tol=1e-9 * max(1.0, np.abs(src).max())) < 3:
        raise ValueError("control points are aligned")
    solution, *_ = np.linalg.lstsq(design, dst, rcond=None)
    return solution.T.copy()


##
#  \brief Fit the transform suited to the number of pairs.
#
#       Two pairs give a similarity, three or more an affine transform.
#
# @param image_points   (n, 2) image points
# @param world_points   (n, 2) matching world points
# @return               2×3 transform
# @retval ValueError    raised with fewer than two pairs or degenerate
#                       points
#
def fit_transform(image_points, world_points):
    if len(image_points) >= 3:
        return fit_affine(image_points, world_points)
    return fit_similarity(image_points, world_points)


##
#  \brief Return the root-mean-square residual of a fit.
#
#       Each image point is transformed and compared with its world point.
#       An empty point list gives 0.
#
# @param matrix         2×3 transform
# @param image_points   (n, 2) image points
# @param world_points   (n, 2) matching world points
# @return               RMS distance in world units (0 for an exact fit)
#
def rms_residual(matrix, image_points, world_points):
    if len(image_points) == 0:
        return 0.0
    error = apply(matrix, image_points) - np.asarray(world_points, dtype=float)
    return float(np.sqrt(np.mean(np.sum(error**2, axis=1))))


##
#  \brief Split a linear part into scale, rotation and residual shape.
#
#       linear = scale · R(angle) · shape, where shape is upper triangular
#       with shape[0, 0] = 1 (it holds shear and aspect ratio; it is the
#       identity for a similarity).
#
# @param matrix         2×3 transform with an invertible linear part
# @return               (scale, angle in degrees, 2×2 shape array)
#
def decompose(matrix):
    linear = matrix[:, :2]
    column = linear[:, 0]
    scale = float(math.hypot(column[0], column[1]))
    angle = math.atan2(column[1], column[0])
    shape = _rotation(-angle) @ linear / scale
    return scale, math.degrees(angle), shape


##
#  \brief Rebuild a linear part from scale, rotation and shape.
#
#       This is the inverse of decompose(): linear = scale · R(angle) · shape.
#
# @param scale          world units per image pixel (> 0)
# @param angle          rotation in degrees (clockwise on screen)
# @param shape          2×2 shape from decompose()
# @return               2×2 numpy array
#
def recompose(scale, angle, shape):
    return scale * _rotation(math.radians(angle)) @ np.asarray(shape, dtype=float)


##
#  \brief Return a rotation matrix.
#
#       With world y growing southwards, a positive angle turns clockwise on
#       screen.
#
# @param angle          angle in radians
# @return               2×2 numpy array
#
def _rotation(angle):
    cos, sin = math.cos(angle), math.sin(angle)
    return np.array([[cos, -sin], [sin, cos]])


##
#  \brief Return the ground size of one world unit at a world ordinate.
#
#       The Mercator scale depends on latitude only: the Earth circumference is
#       shrunk by cos(latitude) and spread over the world width.
#
# @param world_y        world ordinate, [0, geo.TILE_SIZE]
# @return               metres per world unit
#
def metres_per_world_unit(world_y):
    lat, _ = geo.world_to_latlon(0.0, world_y)
    return EARTH_CIRCUMFERENCE * math.cos(math.radians(lat)) / geo.TILE_SIZE


##
#  \brief Return the mean ground size of an image pixel.
#
#       For a non-uniform (affine) transform, the geometric mean of the
#       two axes is used: sqrt(|det|).
#
# @param matrix         2×3 transform
# @param world_y        world ordinate where the size is measured
# @return               metres per image pixel
#
def metres_per_pixel(matrix, world_y):
    units = math.sqrt(abs(np.linalg.det(matrix[:, :2])))
    return units * metres_per_world_unit(world_y)
