# Web Mercator projection and slippy-map tile arithmetic.
#
# "World" coordinates are the projected plane at zoom level 0: x and y both
# range over [0, TILE_SIZE), x growing eastwards and y southwards. At zoom
# level z, one world unit spans 2**z screen pixels.

import math

TILE_SIZE = 256
MIN_ZOOM = 0
MAX_ZOOM = 19
MAX_LATITUDE = 85.0511287798


##
#  \brief Clamp a latitude to the range covered by Web Mercator.
#
#       Beyond about ±85.05°, the projected y would leave the square world, and
#       at the poles it would be infinite.
#
# @param lat            latitude in degrees
# @return               latitude limited to [-MAX_LATITUDE, MAX_LATITUDE]
#
def clamp_latitude(lat):
    return max(-MAX_LATITUDE, min(MAX_LATITUDE, lat))


##
#  \brief Project geographic coordinates to world coordinates.
#
#       Uses the spherical Web Mercator formulas: x is linear in longitude, y is
#       derived from the sine of the clamped latitude and grows southwards.
#
# @param lat            latitude in degrees; clamped to ±MAX_LATITUDE
# @param lon            longitude in degrees, [-180, 180]
# @return               (x, y) world coordinates, each in [0, TILE_SIZE]
#
def latlon_to_world(lat, lon):
    sin_lat = math.sin(math.radians(clamp_latitude(lat)))
    x = (lon + 180.0) / 360.0 * TILE_SIZE
    y = (0.5 - math.log((1.0 + sin_lat) / (1.0 - sin_lat)) / (4.0 * math.pi)) * TILE_SIZE
    return x, y


##
#  \brief Convert world coordinates back to geographic coordinates.
#
#       This is the inverse of latlon_to_world(). Values outside the world are
#       not clamped, so the longitude may leave [-180, 180].
#
# @param x              world abscissa, [0, TILE_SIZE]
# @param y              world ordinate, [0, TILE_SIZE]
# @return               (lat, lon) in degrees
#
def world_to_latlon(x, y):
    lon = x / TILE_SIZE * 360.0 - 180.0
    n = math.pi - 2.0 * math.pi * y / TILE_SIZE
    lat = math.degrees(math.atan(math.sinh(n)))
    return lat, lon


##
#  \brief Clamp a zoom level to the supported range.
#
#       A fractional zoom is truncated towards zero before clamping.
#
# @param zoom           requested zoom level
# @return               integer zoom level in [MIN_ZOOM, MAX_ZOOM]
#
def clamp_zoom(zoom):
    return max(MIN_ZOOM, min(MAX_ZOOM, int(zoom)))


##
#  \brief Return the number of screen pixels per world unit.
#
#       Each zoom level doubles the scale. The result is a float, ready for use
#       in coordinate arithmetic.
#
# @param zoom           zoom level, [MIN_ZOOM, MAX_ZOOM]
# @return               scale factor 2**zoom
#
def zoom_scale(zoom):
    return float(2**zoom)


##
#  \brief Return the world-coordinate rectangle covered by a tile.
#
#       Tiles are square, so a single size gives both width and height. The
#       indices are not checked against the zoom level.
#
# @param zoom           zoom level of the tile
# @param x              tile column, [0, 2**zoom - 1]
# @param y              tile row, [0, 2**zoom - 1]
# @return               (left, top, size) in world units
#
def tile_world_rect(zoom, x, y):
    size = TILE_SIZE / zoom_scale(zoom)
    return x * size, y * size, size


##
#  \brief Return the tiles covering a world-coordinate rectangle.
#
#       The range is clamped to the existing tiles of the zoom level.
#
# @param left           west edge, world units
# @param top            north edge, world units
# @param right          east edge, world units
# @param bottom         south edge, world units
# @param zoom           zoom level, [MIN_ZOOM, MAX_ZOOM]
# @return               (x0, y0, x1, y1) inclusive tile index bounds
#
def tile_range(left, top, right, bottom, zoom):
    count = 2**zoom
    size = TILE_SIZE / count

    def clamp(index):
        return max(0, min(count - 1, index))

    return (
        clamp(math.floor(left / size)),
        clamp(math.floor(top / size)),
        clamp(math.floor(right / size)),
        clamp(math.floor(bottom / size)),
    )


##
#  \brief Find the largest zoom level at which a rectangle fits a viewport.
#
#       Zoom levels are tried from MAX_ZOOM downwards. When nothing fits, the
#       result is MIN_ZOOM.
#
# @param width          rectangle width, world units (> 0)
# @param height         rectangle height, world units (> 0)
# @param view_width     viewport width, pixels (> 0)
# @param view_height    viewport height, pixels (> 0)
# @return               zoom level in [MIN_ZOOM, MAX_ZOOM]
#
def fit_zoom(width, height, view_width, view_height):
    zoom = MAX_ZOOM
    while zoom > MIN_ZOOM:
        scale = zoom_scale(zoom)
        if width * scale <= view_width and height * scale <= view_height:
            break
        zoom -= 1
    return zoom
