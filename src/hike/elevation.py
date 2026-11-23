# Elevations along the track, from the Terrarium elevation tiles.
#
# Terrarium tiles are PNG images cut like the map tiles. Each pixel holds an
# elevation in its colour: R × 256 + G + B / 256 − 32768 metres. The tiles are
# decoded elsewhere (hike.profiler, with Qt); this module only gets arrays of
# elevations, so it can be tested without a display.
#
# The track is sampled every SAMPLE_STEP metres. The elevation of a sample is
# interpolated between the four nearest pixels of the ELEVATION_ZOOM tiles.

import bisect
import math
from dataclasses import dataclass

import numpy

from hike import geo
from hike.net import http_get
from hike.track import distance_metres

TERRARIUM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
# Name of the elevation dataset, and the data sources it asks to credit.
ATTRIBUTION = "Mapzen Terrain Tiles"
SOURCES = (
    "USGS (SRTM, 3DEP, GMTED2010), NOAA (ETOPO1), Copernicus (EU-DEM), "
    "Geoscience Australia, data.gv.at, Natural Resources Canada (CDEM), INEGI, "
    "LINZ, Kartverket, Environment Agency, ArcticDEM"
)
# Zoom level of the elevation tiles: about 19 m per pixel at the equator,
# 13 m in France. The data itself has a resolution of about 30 m.
ELEVATION_ZOOM = 13
# Distance between two samples of the profile, metres.
SAMPLE_STEP = 20.0
# Smallest elevation change counted in the climb and descent, metres.
CLIMB_THRESHOLD = 5.0


##
#  \brief Download one Terrarium elevation tile.
#
#       Blocking call, meant for a worker thread. It uses the thread session
#       with the application User-Agent; HTTP and network errors propagate.
#
# @param zoom           zoom level, [0, 15]
# @param x              tile column, [0, 2**zoom - 1]
# @param y              tile row, [0, 2**zoom - 1]
# @return               PNG data (bytes)
#
def fetch_terrarium_tile(zoom, x, y):
    return http_get(TERRARIUM_URL.format(z=zoom, x=x, y=y)).content


##
#  \brief Convert Terrarium pixel colours to elevations.
#
#       Applies R × 256 + G + B / 256 − 32768 to every pixel.
#
# @param rgb            array of shape (..., 3), red, green and blue values in
#                       [0, 255]
# @return               float array of elevations in metres, shape (...)
#
def decode_terrarium(rgb):
    rgb = numpy.asarray(rgb, dtype=numpy.float64)
    return rgb[..., 0] * 256.0 + rgb[..., 1] + rgb[..., 2] / 256.0 - 32768.0


##
#  \brief Return the four pixels around a position, with their weights.
#
#       Pixel centres sit at half-integer pixel coordinates. The four pixels
#       may belong to up to four tiles. Columns wrap around the antimeridian;
#       rows are clamped to the map.
#
# @param lat            latitude, degrees
# @param lon            longitude, degrees
# @param zoom           tile zoom level
# @return               list of ((zoom, x, y), row, column, weight); the
#                       weights add up to 1
#
def _pixels(lat, lon, zoom):
    size = geo.TILE_SIZE
    count = 2**zoom
    scale = geo.zoom_scale(zoom)
    wx, wy = geo.latlon_to_world(lat, lon)
    u = wx * scale - 0.5
    v = wy * scale - 0.5
    col0, row0 = math.floor(u), math.floor(v)
    fx, fy = u - col0, v - row0
    last_row = size * count - 1
    pixels = []
    for drow, wrow in ((0, 1.0 - fy), (1, fy)):
        row = min(last_row, max(0, row0 + drow))
        for dcol, wcol in ((0, 1.0 - fx), (1, fx)):
            col = (col0 + dcol) % (size * count)
            key = (zoom, col // size, row // size)
            pixels.append((key, row % size, col % size, wrow * wcol))
    return pixels


##
#  \brief Return the elevation tiles needed for a list of positions.
#
#       A position near a tile edge also needs the neighbour tile, for the
#       interpolation.
#
# @param points         iterable of (lat, lon), degrees
# @param zoom           tile zoom level
# @return               set of (zoom, x, y)
#
def tile_keys(points, zoom=ELEVATION_ZOOM):
    keys = set()
    for lat, lon in points:
        keys.update(key for key, _row, _col, _weight in _pixels(lat, lon, zoom))
    return keys


##
#  \brief Return the elevation at a position.
#
#       Bilinear interpolation between the four nearest pixels.
#
# @param lat            latitude, degrees
# @param lon            longitude, degrees
# @param grid           callable (zoom, x, y) → 2-D array of elevations
#                       indexed [row, column], or None when not available
# @param zoom           tile zoom level
# @return               elevation in metres, or None when a tile is missing
#
def elevation_at(lat, lon, grid, zoom=ELEVATION_ZOOM):
    total = 0.0
    for key, row, col, weight in _pixels(lat, lon, zoom):
        tile = grid(key)
        if tile is None:
            return None
        total += weight * float(tile[row, col])
    return total


##
#  \brief Return the elevations of several positions.
#
#       Stops at the first missing tile.
#
# @param points         iterable of (lat, lon), degrees
# @param grid           tile source, as for elevation_at()
# @param zoom           tile zoom level
# @return               list of elevations in metres, or None when a tile is
#                       missing
#
def elevations_at(points, grid, zoom=ELEVATION_ZOOM):
    elevations = []
    for lat, lon in points:
        elevation = elevation_at(lat, lon, grid, zoom)
        if elevation is None:
            return None
        elevations.append(elevation)
    return elevations


##
#  \brief Sample a line at a regular distance.
#
#       Samples are placed every step metres from the start, then on the last
#       point. Between two points of the line, positions are interpolated
#       linearly in latitude and longitude.
#
# @param points         line, list of (lat, lon), degrees
# @param step           distance between samples, metres (> 0)
# @return               list of (distance, lat, lon), distance in metres from
#                       the start; empty for an empty line
#
def sample(points, step=SAMPLE_STEP):
    if not points:
        return []
    samples = [(0.0, *points[0])]
    travelled = 0.0
    next_distance = step
    for a, b in zip(points, points[1:], strict=False):
        length = distance_metres(a, b)
        while length > 0.0 and next_distance <= travelled + length:
            t = (next_distance - travelled) / length
            samples.append(
                (next_distance, a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            )
            next_distance += step
        travelled += length
    if travelled > samples[-1][0]:
        samples.append((travelled, *points[-1]))
    return samples


##
#  \brief Sample the geometries of the track segments.
#
#       The segments are joined end to end, without repeating the junction
#       points, then sampled with sample().
#
# @param geometries     list of segment geometries, each a list of (lat, lon)
#                       from one waypoint to the next
# @param step           distance between samples, metres (> 0)
# @return               (samples, waypoint distances): samples as returned
#                       by sample(), and the distance of every waypoint from
#                       the start, in metres
#
def track_samples(geometries, step=SAMPLE_STEP):
    if not geometries:
        return [], []
    points = list(geometries[0])
    waypoints = [0.0]
    for geometry in geometries:
        length = sum(
            distance_metres(a, b) for a, b in zip(geometry, geometry[1:], strict=False)
        )
        waypoints.append(waypoints[-1] + length)
    for geometry in geometries[1:]:
        points.extend(geometry[1:])
    return sample(points, step), waypoints


##
#  \brief Return the total climb and descent of an elevation series.
#
#       A change counts once the gap with the last retained elevation reaches
#       the threshold; that elevation is then retained. Smaller ups and downs,
#       mostly noise of the data, are ignored. Each summit, valley and end of
#       the series may lose less than the threshold.
#
# @param elevations     sequence of elevations, metres
# @param threshold      smallest change counted, metres (>= 0)
# @return               (climb, descent), both in metres and >= 0
#
def climb(elevations, threshold=CLIMB_THRESHOLD):
    gain = loss = 0.0
    if not elevations:
        return gain, loss
    reference = elevations[0]
    for elevation in elevations[1:]:
        change = elevation - reference
        if change >= threshold:
            gain += change
            reference = elevation
        elif -change >= threshold:
            loss -= change
            reference = elevation
    return gain, loss


##
#  \brief Elevation profile of the track.
#
#       Immutable. The samples are ordered by distance from the start of the
#       track.
#
@dataclass(frozen=True)
class Profile:
    ## Distance of each sample from the start, metres.
    distances: tuple
    ## Elevation of each sample, metres.
    elevations: tuple
    ## Position of each sample, (lat, lon) in degrees.
    positions: tuple
    ## Distance of each waypoint from the start, metres.
    waypoints: tuple
    ## Total climb, metres.
    climb: float
    ## Total descent, metres.
    descent: float
    ## Lowest elevation, metres.
    minimum: float
    ## Highest elevation, metres.
    maximum: float

    ##
    #  \brief Return the length of the profile.
    #
    #       It is the distance of the last sample.
    #
    # @return               length in metres
    #
    @property
    def length(self):
        return self.distances[-1]

    ##
    #  \brief Return the position and elevation at a distance.
    #
    #       Interpolated linearly between the two samples around the
    #       distance. The distance is clamped to the profile.
    #
    # @param distance       distance from the start, metres
    # @return               (lat, lon, elevation)
    #
    def at(self, distance):
        distances = self.distances
        distance = min(self.length, max(0.0, distance))
        index = bisect.bisect_right(distances, distance)
        if index >= len(distances):
            lat, lon = self.positions[-1]
            return lat, lon, self.elevations[-1]
        start, end = distances[index - 1], distances[index]
        t = (distance - start) / (end - start) if end > start else 0.0
        (lat0, lon0), (lat1, lon1) = self.positions[index - 1], self.positions[index]
        e0, e1 = self.elevations[index - 1], self.elevations[index]
        return lat0 + t * (lat1 - lat0), lon0 + t * (lon1 - lon0), e0 + t * (e1 - e0)


##
#  \brief Build the profile of sampled positions.
#
#       The climb and descent use climb() with CLIMB_THRESHOLD.
#
# @param samples        list of (distance, lat, lon), as returned by
#                       track_samples(); at least one sample
# @param waypoints      distance of every waypoint from the start, metres
# @param grid           tile source, as for elevation_at()
# @param zoom           tile zoom level
# @return               Profile, or None when a tile is missing
#
def build_profile(samples, waypoints, grid, zoom=ELEVATION_ZOOM):
    positions = tuple((lat, lon) for _distance, lat, lon in samples)
    elevations = elevations_at(positions, grid, zoom)
    if elevations is None:
        return None
    gain, loss = climb(elevations)
    return Profile(
        distances=tuple(distance for distance, _lat, _lon in samples),
        elevations=tuple(elevations),
        positions=positions,
        waypoints=tuple(waypoints),
        climb=gain,
        descent=loss,
        minimum=min(elevations),
        maximum=max(elevations),
    )
