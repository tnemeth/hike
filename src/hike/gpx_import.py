# GPX import: tracks and routes of a GPX file turned into waypoints and
# segments.
#
# A GPX track is a plain list of points, often thousands. The track is
# simplified (Douglas-Peucker): the points kept become the waypoints, and each
# segment between two waypoints keeps every original point, in the imported
# mode. A file exported by Hike with its waypoints gets them back as they were.
# Elevations of the file are ignored.
#
# The wpt elements carry the marked points. One lying on a point of the
# track marks the waypoint kept there; the others become points of interest.
#
# This module does not use Qt, so it can be tested without a display.

import math
from dataclasses import dataclass, field

import gpxpy
import gpxpy.gpx

from hike.track import EARTH_RADIUS, IMPORTED, KINDS, OTHER, STRAIGHT, Mark, Poi

# Douglas-Peucker tolerance: largest distance between the original track and
# the line through the waypoints, metres.
SIMPLIFY_TOLERANCE = 10.0
# Largest gap between a waypoint of a Hike file and its track point, degrees.
MATCH_TOLERANCE = 1e-7
# Candidate kinds.
TRACK = "track"
ROUTE = "route"
# Kind of a mark from its GPX symbol, lower case. "Summit" gives a summit
# rather than a pass, as later kinds overwrite earlier ones.
SYMBOL_KINDS = {symbol.lower(): kind for kind, symbol in KINDS.items()}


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
#  \brief A wpt element of a GPX file.
#
@dataclass(frozen=True)
class Wpt:
    ## Name, possibly empty.
    name: str
    ## Position (lat, lon), degrees.
    point: tuple
    ## Symbol (sym), possibly empty.
    symbol: str = ""
    ## Type, possibly empty.
    kind: str = ""

    ##
    #  \brief Return the mark this point carries, if any.
    #
    #       A point with a type, a symbol or a name that is not a mere
    #       number is marked. The kind comes from the type when it is known,
    #       then from the symbol, else it is OTHER. A numbered point without
    #       symbol is an unmarked waypoint of a Hike file.
    #
    # @return               hike.track.Mark, or None
    #
    def mark(self):
        name = self.name.strip()
        if not self.kind and not self.symbol and (not name or name.isdigit()):
            return None
        kind = self.kind if self.kind in KINDS else SYMBOL_KINDS.get(self.symbol.lower(), OTHER)
        return Mark(name, kind)


##
#  \brief Content of a GPX file useful for the import.
#
@dataclass(frozen=True)
class GpxFile:
    ## Creator attribute of the file.
    creator: str = ""
    ## Tracks and routes having at least one point, in file order.
    candidates: tuple = ()
    ## Waypoints (wpt), as Wpt.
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
        Wpt(
            w.name or "",
            (float(w.latitude), float(w.longitude)),
            (w.symbol or "").strip(),
            (w.type or "").strip(),
        )
        for w in gpx.waypoints
    )
    return GpxFile(gpx.creator or "", tuple(candidates), waypoints)


##
#  \brief Turn a candidate into waypoints, segments, marks and points of
#         interest.
#
#       A file written by Hike with its waypoints gets them back. Otherwise
#       each part is simplified: the points kept become the waypoints, and
#       each segment keeps the original points between them, in the imported
#       mode. Parts are joined by straight segments. A wpt lying on a point
#       of the track keeps that point as a waypoint, with its mark. The
#       other wpt elements become points of interest.
#
# @param candidate      Candidate to import
# @param gpx_file       GpxFile holding it, for its creator and waypoints
# @param tolerance      simplification tolerance, metres
# @return               (points, segments, marks, pois) for
#                       hike.track.Track.load()
#
def to_track(candidate, gpx_file=None, tolerance=SIMPLIFY_TOLERANCE):
    wpts = gpx_file.waypoints if gpx_file is not None else ()
    if gpx_file is not None:
        restored = _hike_waypoints(candidate, gpx_file)
        if restored is not None:
            return restored
    points, segments, marks = [], [], []
    used = set()
    for part in candidate.parts:
        forced = {}
        for number, wpt in enumerate(wpts):
            index = None if number in used else _find(part, wpt.point)
            if index is not None and index not in forced:
                forced[index] = wpt.mark()
                used.add(number)
        kept = simplify(part, tolerance, forced)
        if points:
            segments.append((STRAIGHT, (points[-1], part[0])))
        points.extend(part[index] for index in kept)
        marks.extend(forced.get(index) for index in kept)
        for start, end in zip(kept, kept[1:], strict=False):
            segments.append((IMPORTED, tuple(part[start : end + 1])))
    pois = _pois(wpt for number, wpt in enumerate(wpts) if number not in used)
    return points, segments, marks, pois


##
#  \brief Simplify a line with the Douglas-Peucker algorithm.
#
#       The distances are measured in metres, in a local equirectangular
#       projection centred on the first point. The ends and the forced
#       points are always kept; the line is simplified between them. The
#       work uses a stack, so long tracks do not hit the recursion limit.
#
# @param points         sequence of (lat, lon)
# @param tolerance      largest distance from a removed point to the
#                       simplified line, metres
# @param forced         indices of points to keep
# @return               sorted indices of the points kept
#
def simplify(points, tolerance=SIMPLIFY_TOLERANCE, forced=()):
    count = len(points)
    if count <= 2:
        return list(range(count))
    lat0 = math.radians(points[0][0])
    scale = math.radians(1.0) * EARTH_RADIUS
    xy = [
        ((lon - points[0][1]) * scale * math.cos(lat0), (lat - points[0][0]) * scale)
        for lat, lon in points
    ]
    keep = {0, count - 1} | {index for index in forced if 0 <= index < count}
    ordered = sorted(keep)
    stack = list(zip(ordered, ordered[1:], strict=False))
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
#       The file must come from Hike and hold a single-part candidate. Its
#       first wpt elements must lie on points of the track, in order, at
#       least two of them, the first and last on its ends: they are the
#       waypoints, with their marks. The wpt elements after them are the
#       points of interest.
#
# @param candidate      Candidate to import
# @param gpx_file       GpxFile holding it
# @return               (points, segments, marks, pois), or None when the
#                       file does not match
#
def _hike_waypoints(candidate, gpx_file):
    wpts = gpx_file.waypoints
    if not gpx_file.creator.startswith("Hike") or len(candidate.parts) != 1 or len(wpts) < 2:
        return None
    part = candidate.parts[0]
    indices = []
    for wpt in wpts:
        start = indices[-1] + 1 if indices else 0
        index = _find(part, wpt.point, start)
        if index is None:
            break
        indices.append(index)
    if len(indices) < 2 or indices[0] != 0 or indices[-1] != len(part) - 1:
        return None
    points = [part[index] for index in indices]
    segments = [
        (IMPORTED, tuple(part[first : last + 1]))
        for first, last in zip(indices, indices[1:], strict=False)
    ]
    marks = [wpt.mark() for wpt in wpts[: len(indices)]]
    return points, segments, marks, _pois(wpts[len(indices) :])


##
#  \brief Find a position among the points of a track part.
#
# @param part           tuple of (lat, lon)
# @param point          position (lat, lon)
# @param start          first index looked at
# @return               index of the first matching point, or None
#
def _find(part, point, start=0):
    return next((i for i in range(start, len(part)) if _same(part[i], point)), None)


##
#  \brief Turn wpt elements into points of interest.
#
#       A point without mark gets an empty one of kind OTHER.
#
# @param wpts           iterable of Wpt
# @return               list of hike.track.Poi
#
def _pois(wpts):
    return [Poi(wpt.point, wpt.mark() or Mark(wpt.name.strip(), OTHER)) for wpt in wpts]


##
#  \brief Tell whether two positions are the same, within MATCH_TOLERANCE.
#
# @param a              (lat, lon)
# @param b              (lat, lon)
# @return               True when they match
#
def _same(a, b):
    return abs(a[0] - b[0]) <= MATCH_TOLERANCE and abs(a[1] - b[1]) <= MATCH_TOLERANCE
