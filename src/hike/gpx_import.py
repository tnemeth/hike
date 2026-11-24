# GPX import: tracks and routes of a GPX file turned into waypoints and
# segments.
#
# A GPX track is a plain list of points, often thousands. The track is
# simplified (Douglas-Peucker): the points kept become the waypoints, and each
# segment between two waypoints keeps every original point, in the imported
# mode. A file exported by Hike with its waypoints gets them back as they were.
# Elevations of the file are ignored.
#
# This module does not use Qt, so it can be tested without a display.

import math
from dataclasses import dataclass, field

import gpxpy
import gpxpy.gpx

from hike.track import EARTH_RADIUS, IMPORTED, STRAIGHT

# Douglas-Peucker tolerance: largest distance between the original track and
# the line through the waypoints, metres.
SIMPLIFY_TOLERANCE = 10.0
# Largest gap between a waypoint of a Hike file and its track point, degrees.
MATCH_TOLERANCE = 1e-7
# Candidate kinds.
TRACK = "track"
ROUTE = "route"


##
#  \brief Error reading a GPX file.
#
#       Like hike.project.ProjectError, the English template and its values
#       are kept apart so that the interface can translate the message.
#
class GpxImportError(Exception):
    ##
    #  \brief Build the error from a message template and its values.
    #
    # @param template       English message with {0}, {1}… placeholders
    # @param values         values of the placeholders
    #
    def __init__(self, template, *values):
        super().__init__(template.format(*values))
        ## English message template.
        self.template = template
        ## Values of the placeholders, in order.
        self.values = values


##
#  \brief A track or a route of a GPX file, that can be imported.
#
@dataclass(frozen=True)
class Candidate:
    ## Name in the file, possibly empty.
    name: str
    ## TRACK or ROUTE.
    kind: str
    ## Parts (trkseg) of the track, each a tuple of (lat, lon); a route has
    #  one part.
    parts: tuple

    ##
    #  \brief Return the number of points of all parts.
    #
    # @return               point count
    #
    @property
    def size(self):
        return sum(len(part) for part in self.parts)


##
#  \brief Content of a GPX file useful for the import.
#
@dataclass(frozen=True)
class GpxFile:
    ## Creator attribute of the file.
    creator: str = ""
    ## Tracks and routes having at least one point, in file order.
    candidates: tuple = ()
    ## Waypoints (wpt), as (name, (lat, lon)).
    waypoints: tuple = field(default=())


##
#  \brief Read the tracks and routes of a GPX file.
#
# @param path           GPX file
# @return               GpxFile with at least one candidate
#
def read_gpx(path):
    try:
        with open(path, encoding="utf-8") as stream:
            text = stream.read()
    except (OSError, UnicodeDecodeError) as error:
        reason = getattr(error, "strerror", None) or error
        raise GpxImportError("cannot read {0}: {1}", path, reason) from error
    return parse_gpx(text, str(path))


##
#  \brief Read the tracks and routes of a GPX document.
#
# @param text           GPX document
# @param name           file name used in the error messages
# @return               GpxFile with at least one candidate
#
def parse_gpx(text, name="GPX"):
    try:
        gpx = gpxpy.parse(text)
    except (gpxpy.gpx.GPXException, ValueError) as error:
        raise GpxImportError("{0} is not a valid GPX file: {1}", name, error) from error
    candidates = []
    for track in gpx.tracks:
        parts = tuple(
            part
            for part in (
                _dedup((p.latitude, p.longitude) for p in segment.points)
                for segment in track.segments
            )
            if part
        )
        if parts:
            candidates.append(Candidate(track.name or "", TRACK, parts))
    for route in gpx.routes:
        part = _dedup((p.latitude, p.longitude) for p in route.points)
        if part:
            candidates.append(Candidate(route.name or "", ROUTE, (part,)))
    if not candidates:
        raise GpxImportError("{0} has no track or route", name)
    waypoints = tuple(
        (w.name or "", (float(w.latitude), float(w.longitude))) for w in gpx.waypoints
    )
    return GpxFile(gpx.creator or "", tuple(candidates), waypoints)


##
#  \brief Turn a candidate into waypoints and segments.
#
#       A file written by Hike with its numbered waypoints gets them back.
#       Otherwise each part is simplified: the points kept become the
#       waypoints, and each segment keeps the original points between them,
#       in the imported mode. Parts are joined by straight segments.
#
# @param candidate      Candidate to import
# @param gpx_file       GpxFile holding it, for its creator and waypoints
# @param tolerance      simplification tolerance, metres
# @return               (points, segments) for hike.track.Track.load()
#
def to_track(candidate, gpx_file=None, tolerance=SIMPLIFY_TOLERANCE):
    if gpx_file is not None:
        restored = _hike_waypoints(candidate, gpx_file)
        if restored is not None:
            return restored
    points, segments = [], []
    for part in candidate.parts:
        kept = simplify(part, tolerance)
        if points:
            segments.append((STRAIGHT, (points[-1], part[0])))
        points.extend(part[index] for index in kept)
        for start, end in zip(kept, kept[1:], strict=False):
            segments.append((IMPORTED, tuple(part[start : end + 1])))
    return points, segments


##
#  \brief Simplify a line with the Douglas-Peucker algorithm.
#
#       The distances are measured in metres, in a local equirectangular
#       projection centred on the first point. The ends are always kept.
#       The work uses a stack, so long tracks do not hit the recursion
#       limit.
#
# @param points         sequence of (lat, lon)
# @param tolerance      largest distance from a removed point to the
#                       simplified line, metres
# @return               sorted indices of the points kept
#
def simplify(points, tolerance=SIMPLIFY_TOLERANCE):
    count = len(points)
    if count <= 2:
        return list(range(count))
    lat0 = math.radians(points[0][0])
    scale = math.radians(1.0) * EARTH_RADIUS
    xy = [
        ((lon - points[0][1]) * scale * math.cos(lat0), (lat - points[0][0]) * scale)
        for lat, lon in points
    ]
    keep = {0, count - 1}
    stack = [(0, count - 1)]
    while stack:
        first, last = stack.pop()
        worst, worst_index = -1.0, None
        for index in range(first + 1, last):
            distance = _distance_to_line(xy[index], xy[first], xy[last])
            if distance > worst:
                worst, worst_index = distance, index
        if worst_index is not None and worst > tolerance:
            keep.add(worst_index)
            stack.append((first, worst_index))
            stack.append((worst_index, last))
    return sorted(keep)


##
#  \brief Return the distance from a point to a line segment, in a plane.
#
# @param p              point (x, y)
# @param a              segment start (x, y)
# @param b              segment end (x, y)
# @return               distance
#
def _distance_to_line(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0
    if length2 > 0.0:
        t = min(1.0, max(0.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


##
#  \brief Return the points of a sequence without consecutive repeats.
#
# @param points         iterable of (lat, lon)
# @return               tuple of (float, float)
#
def _dedup(points):
    result = []
    for lat, lon in points:
        point = (float(lat), float(lon))
        if not result or result[-1] != point:
            result.append(point)
    return tuple(result)


##
#  \brief Get back the waypoints of a file exported by Hike.
#
#       The file must come from Hike, hold a single-part candidate, and
#       have waypoints named 1 to n (n >= 2), each on a point of the track,
#       in order, the first and last on its ends.
#
# @param candidate      Candidate to import
# @param gpx_file       GpxFile holding it
# @return               (points, segments), or None when the file does not
#                       match
#
def _hike_waypoints(candidate, gpx_file):
    wpts = gpx_file.waypoints
    if not gpx_file.creator.startswith("Hike") or len(candidate.parts) != 1 or len(wpts) < 2:
        return None
    if [name for name, _point in wpts] != [str(n) for n in range(1, len(wpts) + 1)]:
        return None
    part = candidate.parts[0]
    indices = []
    start = 0
    for _name, point in wpts:
        index = next(
            (i for i in range(start, len(part)) if _same(part[i], point)),
            None,
        )
        if index is None:
            return None
        indices.append(index)
        start = index + 1
    if indices[0] != 0 or indices[-1] != len(part) - 1:
        return None
    points = [part[index] for index in indices]
    segments = [
        (IMPORTED, tuple(part[first : last + 1]))
        for first, last in zip(indices, indices[1:], strict=False)
    ]
    return points, segments


##
#  \brief Tell whether two positions are the same, within MATCH_TOLERANCE.
#
# @param a              (lat, lon)
# @param b              (lat, lon)
# @return               True when they match
#
def _same(a, b):
    return abs(a[0] - b[0]) <= MATCH_TOLERANCE and abs(a[1] - b[1]) <= MATCH_TOLERANCE
