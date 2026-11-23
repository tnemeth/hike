# Elevation tests (no Qt, no network).

import numpy
import pytest

from hike import elevation, geo
from hike.elevation import (
    Profile,
    build_profile,
    climb,
    decode_terrarium,
    elevation_at,
    elevations_at,
    sample,
    tile_keys,
    track_samples,
)
from hike.track import distance_metres

ZOOM = elevation.ELEVATION_ZOOM


##
#  \brief Elevation of a global pixel in the synthetic slope.
#
# @param row            global pixel row
# @param col            global pixel column
# @return               elevation, metres
#
def slope(row, col):
    return 1000.0 + 0.01 * col - 0.005 * row


##
#  \brief Tile source of the synthetic slope, recording the tiles asked.
#
class SlopeGrid:
    ##
    #  \brief Create the source.
    #
    # @param missing        keys of the tiles reported as missing
    #
    def __init__(self, missing=()):
        self.missing = set(missing)
        self.asked = set()

    ##
    #  \brief Return the elevations of a tile.
    #
    # @param key            (zoom, x, y)
    # @return               256×256 array, or None for a missing tile
    #
    def __call__(self, key):
        self.asked.add(key)
        if key in self.missing:
            return None
        _zoom, x, y = key
        rows = y * 256 + numpy.arange(256)[:, None]
        cols = x * 256 + numpy.arange(256)[None, :]
        return slope(rows, cols)


##
#  \brief Return the exact slope elevation at a position.
#
# @param lat            latitude, degrees
# @param lon            longitude, degrees
# @return               elevation, metres
#
def exact(lat, lon):
    x, y = geo.latlon_to_world(lat, lon)
    scale = geo.zoom_scale(ZOOM)
    return slope(y * scale - 0.5, x * scale - 0.5)


##
#  \brief Return the position of a global pixel centre.
#
# @param row            global pixel row
# @param col            global pixel column
# @return               (lat, lon)
#
def pixel_centre(row, col):
    scale = geo.zoom_scale(ZOOM)
    return geo.world_to_latlon((col + 0.5) / scale, (row + 0.5) / scale)


##
#  \brief Terrarium colours decode to metres.
#
def test_decode_terrarium():
    rgb = numpy.array([[[128, 0, 0], [129, 44, 128], [127, 255, 0]]], dtype=numpy.uint8)
    assert decode_terrarium(rgb).tolist() == [[0.0, 300.5, -1.0]]


##
#  \brief Interpolation is exact on a plane, inside a tile.
#
def test_elevation_inside_tile():
    lat, lon = 45.2, 5.73
    assert elevation_at(lat, lon, SlopeGrid()) == pytest.approx(exact(lat, lon))


##
#  \brief A pixel centre gives the pixel elevation.
#
def test_elevation_at_pixel_centre():
    row, col = 300 * 256 + 17, 4200 * 256 + 99
    lat, lon = pixel_centre(row, col)
    assert elevation_at(lat, lon, SlopeGrid()) == pytest.approx(slope(row, col))


##
#  \brief Near a tile corner, the four tiles around it are used.
#
def test_elevation_across_tile_edges():
    row, col = 300 * 256, 4200 * 256
    lat, lon = pixel_centre(row - 0.5, col - 0.5)
    grid = SlopeGrid()
    assert elevation_at(lat, lon, grid) == pytest.approx(exact(lat, lon))
    expected = {(ZOOM, 4199, 299), (ZOOM, 4200, 299), (ZOOM, 4199, 300), (ZOOM, 4200, 300)}
    assert grid.asked == expected
    assert tile_keys([(lat, lon)]) == expected


##
#  \brief Inside a tile, only that tile is needed.
#
def test_tile_keys_inside_tile():
    lat, lon = pixel_centre(300 * 256 + 100, 4200 * 256 + 100)
    assert tile_keys([(lat, lon)]) == {(ZOOM, 4200, 300)}


##
#  \brief A missing tile gives no elevation.
#
def test_missing_tile():
    lat, lon = pixel_centre(300 * 256 + 100, 4200 * 256 + 100)
    grid = SlopeGrid(missing={(ZOOM, 4200, 300)})
    assert elevation_at(lat, lon, grid) is None
    assert elevations_at([(lat, lon)], grid) is None


##
#  \brief Samples are placed every step, then on the last point.
#
def test_sample_steps():
    a, b = (45.0, 5.0), (45.0, 5.001)
    length = distance_metres(a, b)
    samples = sample([a, b], step=20.0)
    distances = [distance for distance, _lat, _lon in samples]
    assert distances[:4] == pytest.approx([0.0, 20.0, 40.0, 60.0])
    assert distances[-1] == pytest.approx(length)
    assert samples[-1][1:] == b
    assert all(later > earlier for earlier, later in zip(distances, distances[1:], strict=False))
    _distance, lat, lon = samples[1]
    assert distance_metres(a, (lat, lon)) == pytest.approx(20.0, rel=1e-6)


##
#  \brief A sample falling on the last point is not repeated.
#
def test_sample_exact_end():
    a = (45.0, 5.0)
    b = (45.0, 5.0 + 0.001)
    step = distance_metres(a, b) / 2
    assert len(sample([a, b], step)) == 3


##
#  \brief Sampling follows bends and skips repeated points.
#
def test_sample_bent_line():
    points = [(45.0, 5.0), (45.0, 5.0), (45.001, 5.0), (45.001, 5.001)]
    length = distance_metres(points[1], points[2]) + distance_metres(points[2], points[3])
    samples = sample(points, step=50.0)
    assert samples[-1][0] == pytest.approx(length)
    assert len(samples) == int(length // 50.0) + 2


##
#  \brief Empty and zero-length lines.
#
def test_sample_short_lines():
    assert sample([]) == []
    assert sample([(45.0, 5.0)]) == [(0.0, 45.0, 5.0)]
    assert sample([(45.0, 5.0), (45.0, 5.0)]) == [(0.0, 45.0, 5.0)]


##
#  \brief Segments are joined, and each waypoint gets its distance.
#
def test_track_samples():
    first = [(45.0, 5.0), (45.0, 5.001)]
    second = [(45.0, 5.001), (45.001, 5.001)]
    samples, waypoints = track_samples([first, second], step=30.0)
    lengths = distance_metres(*first), distance_metres(*second)
    assert waypoints == pytest.approx([0.0, lengths[0], sum(lengths)])
    assert samples[-1][0] == pytest.approx(sum(lengths))
    assert track_samples([]) == ([], [])


##
#  \brief Noise below the threshold is ignored.
#
def test_climb_ignores_noise():
    assert climb([100, 104, 99, 103, 100], threshold=5) == (0.0, 0.0)


##
#  \brief A climb then a descent, made of small steps.
#
def test_climb_and_descent():
    up = [100 + 2 * index for index in range(51)]
    down = [200 - 3 * index for index in range(1, 31)]
    gain, loss = climb(up + down, threshold=5)
    assert gain == pytest.approx(100, abs=5)
    assert loss == pytest.approx(90, abs=10)


##
#  \brief Short series.
#
def test_climb_short():
    assert climb([]) == (0.0, 0.0)
    assert climb([500]) == (0.0, 0.0)


##
#  \brief The profile holds the samples, their elevations and the totals.
#
def test_build_profile():
    samples = [(0.0, 45.0, 5.0), (20.0, 45.0, 5.0002), (30.0, 45.0, 5.0003)]
    profile = build_profile(samples, [0.0, 30.0], SlopeGrid())
    assert profile.distances == (0.0, 20.0, 30.0)
    assert profile.elevations == pytest.approx([exact(lat, lon) for _d, lat, lon in samples])
    assert profile.waypoints == (0.0, 30.0)
    assert profile.minimum == min(profile.elevations)
    assert profile.maximum == max(profile.elevations)
    assert profile.length == 30.0
    missing = SlopeGrid(missing=tile_keys([(45.0, 5.0)]))
    assert build_profile(samples, [0.0, 30.0], missing) is None


##
#  \brief at() interpolates between samples and clamps the distance.
#
def test_profile_at():
    profile = Profile(
        distances=(0.0, 10.0, 20.0),
        elevations=(100.0, 110.0, 90.0),
        positions=((45.0, 5.0), (45.0, 5.1), (45.0, 5.2)),
        waypoints=(0.0, 20.0),
        climb=10.0,
        descent=20.0,
        minimum=90.0,
        maximum=110.0,
    )
    assert profile.at(5.0) == pytest.approx((45.0, 5.05, 105.0))
    assert profile.at(15.0) == pytest.approx((45.0, 5.15, 100.0))
    assert profile.at(-3.0) == pytest.approx((45.0, 5.0, 100.0))
    assert profile.at(25.0) == pytest.approx((45.0, 5.2, 90.0))
