# Web Mercator projection and tile arithmetic tests.

import pytest

from hike import geo


##
#  \brief The origin of the coordinates is at the centre of the world.
#
def test_origin_is_world_centre():
    x, y = geo.latlon_to_world(0.0, 0.0)
    assert x == pytest.approx(geo.TILE_SIZE / 2)
    assert y == pytest.approx(geo.TILE_SIZE / 2)


##
#  \brief Projecting then unprojecting returns the original coordinates.
#
# @param lat            latitude, degrees
# @param lon            longitude, degrees
#
@pytest.mark.parametrize(
    "lat, lon", [(45.0, 5.0), (-33.9, 151.2), (85.0, -179.9), (0.0, 0.0), (44.789, 5.567)]
)
def test_round_trip(lat, lon):
    back = geo.world_to_latlon(*geo.latlon_to_world(lat, lon))
    assert back == pytest.approx((lat, lon), abs=1e-9)


##
#  \brief Latitudes beyond the Web Mercator limit are clamped.
#
def test_latitude_is_clamped():
    assert geo.latlon_to_world(90.0, 0.0)[1] == pytest.approx(0.0, abs=1e-6)
    assert geo.latlon_to_world(-90.0, 0.0)[1] == pytest.approx(geo.TILE_SIZE, abs=1e-6)


##
#  \brief A known tile: Grenoble at zoom 10 is tile (528, 367).
#
#       Reference: xtile = (lon + 180) / 360 · 2^z,
#       ytile = (1 − asinh(tan(lat)) / π) / 2 · 2^z.
#
def test_known_tile():
    x, y = geo.latlon_to_world(45.188, 5.724)
    size = geo.TILE_SIZE / geo.zoom_scale(10)
    assert (int(x // size), int(y // size)) == (528, 367)


##
#  \brief The whole world at zoom 1 is covered by the four tiles.
#
def test_tile_range_whole_world():
    assert geo.tile_range(0, 0, geo.TILE_SIZE, geo.TILE_SIZE, 1) == (0, 0, 1, 1)


##
#  \brief Tile ranges are clamped to the existing tiles.
#
def test_tile_range_is_clamped():
    assert geo.tile_range(-50, -50, 500, 500, 2) == (0, 0, 3, 3)


##
#  \brief A tile rectangle matches its index and zoom.
#
def test_tile_world_rect():
    assert geo.tile_world_rect(2, 1, 3) == (64.0, 192.0, 64.0)


##
#  \brief fit_zoom picks the deepest zoom where the rectangle fits.
#
def test_fit_zoom():
    # 1 world unit is 2**z pixels: 1 unit fits 800 px up to zoom 9 (512 px).
    assert geo.fit_zoom(1.0, 1.0, 800, 600) == 9
    assert geo.fit_zoom(geo.TILE_SIZE, geo.TILE_SIZE, 100, 100) == geo.MIN_ZOOM
    assert geo.fit_zoom(1e-9, 1e-9, 800, 600) == geo.MAX_ZOOM


##
#  \brief Zoom levels are clamped to the supported range.
#
def test_clamp_zoom():
    assert geo.clamp_zoom(-3) == geo.MIN_ZOOM
    assert geo.clamp_zoom(42) == geo.MAX_ZOOM
    assert geo.clamp_zoom(7) == 7
