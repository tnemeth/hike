# Track model: waypoints and the segments joining them.
#
# Waypoints are stored as (lat, lon) in degrees. Each segment holds its own
# geometry, a list of (lat, lon) points from one waypoint to the next.
#
# A straight segment is a line between its waypoints. A routed segment
# follows the map's paths; its route is computed in the background
# (hike.router): the segment waits as a straight line ("pending") until
# apply_route() gives its geometry, or marks it "failed". An imported
# segment keeps the geometry read from a GPX file; moving one of its
# waypoints turns it into a routed segment.
#
# A waypoint may carry a mark: a name and a kind (summit, bridge…). Points of
# interest (POI) are marked points off the track; they do not shape it but
# belong to it, so that undo, projects and GPX files keep them together.
#
# This module does not use Qt, so it can be tested without a display.

import math
from dataclasses import dataclass

from hike import geo

# Segment modes.
STRAIGHT = "straight"
ROUTED = "routed"
IMPORTED = "imported"
MODES = (STRAIGHT, ROUTED, IMPORTED)

# Segment statuses. A straight segment is always OK.
OK = "ok"
PENDING = "pending"
FAILED = "failed"

# Mean Earth radius, metres (IUGG).
EARTH_RADIUS = 6371008.8

# Kinds of marked points, in menu order, with their GPX symbol (Garmin
# names, read by most GPS units and applications).
KINDS = {
    "pass": "Summit",
    "summit": "Summit",
    "crossing": "Crossing",
    "bridge": "Bridge",
    "water": "Drinking Water",
    "shelter": "Lodge",
    "viewpoint": "Scenic Area",
    "parking": "Parking Area",
    "campsite": "Campground",
    "danger": "Danger Area",
    "other": "Flag, Blue",
}
OTHER = "other"


##
#  \brief Part of the track between two consecutive waypoints.
#
#       Immutable, so snapshots of a track can share segments.
#
@dataclass(frozen=True)
class Segment:
    ## Points from the start waypoint to the end waypoint, as (lat, lon).
    geometry: tuple
    ## Segment mode: STRAIGHT, ROUTED or IMPORTED.
    mode: str = STRAIGHT
    ## Route status: OK, PENDING (waiting for its route) or FAILED (no
    #  route found, shown as a straight line).
    status: str = OK


##
#  \brief Name and kind of a marked point.
#
#       The name may be empty: a bridge without name is still a bridge.
#
@dataclass(frozen=True)
class Mark:
    ## Name shown on the map, possibly empty.
    name: str = ""
    ## Kind, a key of KINDS.
    kind: str = OTHER


##
#  \brief Point of interest: a marked point off the track.
#
@dataclass(frozen=True)
class Poi:
    ## Position (lat, lon), degrees.
    point: tuple
    ## Mark of the point.
    mark: Mark


##
#  \brief Return a mark with a known kind.
#
#       An unknown kind becomes OTHER, and the name is stripped.
#
# @param mark           Mark, or None
# @return               Mark, or None
#
def as_mark(mark):
    if mark is None:
        return None
    kind = mark.kind if mark.kind in KINDS else OTHER
    return Mark(str(mark.name).strip(), kind)


##
#  \brief Return the great-circle distance between two points.
#
#       Assumes a spherical Earth of radius EARTH_RADIUS. The haversine term is
#       capped at 1 to avoid a domain error from rounding.
#
# @param a              first point (lat, lon), degrees
# @param b              second point (lat, lon), degrees
# @return               distance in metres (haversine formula)
#
def distance_metres(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2.0) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS * math.asin(min(1.0, math.sqrt(h)))


##
#  \brief Format a length for display.
#
#       Metres are rounded to the unit, kilometres to two decimals. The
#       number formatter lets the interface use the decimal separator of
#       the language; units are the same in every language.
#
# @param metres         length in metres (>= 0)
# @param number         callable (value, decimals) → text; by default a
#                       point separates the decimals
# @return               "850 m" below one kilometre, "12.34 km" above
#
def format_length(metres, number=None):
    if number is None:
        number = _format_number
    if metres < 1000.0:
        return f"{number(metres, 0)} m"
    return f"{number(metres / 1000.0, 2)} km"


##
#  \brief Format a number with a fixed count of decimals.
#
#       The default formatter of format_length(): a point separates the
#       decimals, without thousands separator.
#
# @param value          number
# @param decimals       count of decimals
# @return               text
#
def _format_number(value, decimals):
    return f"{value:.{decimals}f}"


##
#  \brief Project a point onto a line segment, in a plane.
#
#       The projection is clamped to the segment ends. A zero-length segment
#       projects every point onto its start.
#
# @param p              point (x, y)
# @param a              segment start (x, y)
# @param b              segment end (x, y)
# @return               (squared distance from p to the projection,
#                       projected point (x, y))
#
def _project(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0
    if length2 > 0.0:
        t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2
        t = min(1.0, max(0.0, t))
    q = (a[0] + t * dx, a[1] + t * dy)
    return (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2, q


##
#  \brief Cut a geometry at the point closest to a position.
#
#       The comparison is made in world coordinates. The cut point is added
#       to both halves, so each one still runs from waypoint to waypoint.
#
# @param geometry       sequence of (lat, lon), at least two points
# @param point          position (lat, lon)
# @return               (first half, cut point, second half); the halves
#                       are tuples of (lat, lon)
#
def _split(geometry, point):
    p = geo.latlon_to_world(*point)
    world = [geo.latlon_to_world(*q) for q in geometry]
    best, best_d2, best_q = 0, None, world[0]
    for index, (a, b) in enumerate(zip(world, world[1:], strict=False)):
        d2, q = _project(p, a, b)
        if best_d2 is None or d2 < best_d2:
            best, best_d2, best_q = index, d2, q
    cut = _as_point(geo.world_to_latlon(*best_q))
    first = tuple(geometry[: best + 1])
    second = tuple(geometry[best + 1 :])
    if first[-1] != cut:
        first += (cut,)
    if second[0] != cut:
        second = (cut,) + second
    if len(first) < 2:
        first = (cut, cut)
    if len(second) < 2:
        second = (cut, cut)
    return first, cut, second


##
#  \brief Ordered waypoints and their segments.
#
#       There is always one segment fewer than waypoints. Listeners
#       registered with subscribe() are called after every change.
#
class Track:
    ##
    #  \brief Create an empty track.
    #
    #       It has no listener, and new segments are straight until
    #       default_mode is changed.
    #
    def __init__(self):
        self._points = []
        self._segments = []
        self._marks = []
        self._pois = []
        self._listeners = []
        ## Mode of the segments built by append(), insert(), move() and
        #  remove(): STRAIGHT or ROUTED ("Follow paths" action).
        self.default_mode = STRAIGHT

    # ----------------------------------------------------------------- state

    ##
    #  \brief Register a function called after every change.
    #
    #       Listeners are called in registration order. There is no way to
    #       unsubscribe.
    #
    # @param callback       callable without argument
    #
    def subscribe(self, callback):
        self._listeners.append(callback)

    ##
    #  \brief Return the waypoints.
    #
    #       The list is a copy, so the caller may change it freely.
    #
    # @return               list of (lat, lon)
    #
    def points(self):
        return list(self._points)

    ##
    #  \brief Return the segments.
    #
    #       The list is a copy; the segments themselves are immutable.
    #
    # @return               list of Segment; segment i joins waypoints i and
    #                       i + 1
    #
    def segments(self):
        return list(self._segments)

    ##
    #  \brief Return the marks of the waypoints.
    #
    # @return               list of Mark or None, one per waypoint
    #
    def marks(self):
        return list(self._marks)

    ##
    #  \brief Return the points of interest.
    #
    # @return               list of Poi
    #
    def pois(self):
        return list(self._pois)

    ##
    #  \brief Return the number of waypoints.
    #
    #       An empty track is therefore false in a boolean test.
    #
    # @return               waypoint count
    #
    def __len__(self):
        return len(self._points)

    ##
    #  \brief Return the total length of the track.
    #
    #       Sums the great-circle distances between consecutive geometry points,
    #       so routed segments count along their path. A pending one counts straight.
    #
    # @return               length in metres, following the segment
    #                       geometries
    #
    def length_metres(self):
        total = 0.0
        for segment in self._segments:
            geometry = segment.geometry
            for a, b in zip(geometry, geometry[1:], strict=False):
                total += distance_metres(a, b)
        return total

    ##
    #  \brief Return an immutable copy of the track, for undo.
    #
    #       Holds the waypoints, segments, marks and points of interest as
    #       tuples. The default mode and the listeners are not part of it.
    #
    # @return               opaque snapshot accepted by restore()
    #
    def snapshot(self):
        return tuple(self._points), tuple(self._segments), tuple(self._marks), tuple(self._pois)

    ##
    #  \brief Go back to a snapshot.
    #
    #       Replaces the waypoints, segments, marks and points of interest as
    #       they were, then notifies the listeners.
    #
    # @param snapshot       value returned by snapshot()
    #
    def restore(self, snapshot):
        points, segments, marks, pois = snapshot
        self._points = list(points)
        self._segments = list(segments)
        self._marks = list(marks)
        self._pois = list(pois)
        self._notify()

    ##
    #  \brief Replace the whole track (project loading).
    #
    #       Segments that do not match the waypoints are rebuilt as straight
    #       lines. A segment of unknown mode becomes a straight line. Marks
    #       that do not match the waypoints are dropped.
    #
    # @param points         waypoints, list of (lat, lon)
    # @param segments       list of (mode, geometry) or (mode, geometry,
    #                       status); geometry is a sequence of (lat, lon)
    #                       from one waypoint to the next
    # @param marks          Mark or None for each waypoint; None for none
    # @param pois           points of interest, sequence of Poi
    #
    def load(self, points, segments, marks=None, pois=()):
        points = [_as_point(point) for point in points]
        built = []
        for mode, geometry, *status in segments:
            geometry = tuple(_as_point(point) for point in geometry)
            if mode not in MODES and geometry:
                mode, geometry, status = STRAIGHT, (geometry[0], geometry[-1]), [OK]
            built.append(Segment(geometry, mode, status[0] if status else OK))
        expected = max(0, len(points) - 1)
        if len(built) != expected or any(
            len(segment.geometry) < 2
            or segment.geometry[0] != points[index]
            or segment.geometry[-1] != points[index + 1]
            for index, segment in enumerate(built)
        ):
            built = [
                self._make_segment(a, b, STRAIGHT)
                for a, b in zip(points, points[1:], strict=False)
            ]
        self._points = points
        self._segments = built
        self._marks = _aligned_marks(marks, len(points))
        self._pois = [_as_poi(poi) for poi in pois]
        self._notify()

    # ------------------------------------------------------------ operations

    ##
    #  \brief Add a waypoint at the end of the track.
    #
    #       From the second waypoint on, a segment with the default mode joins
    #       it to the previous one. Listeners are notified.
    #
    # @param point          (lat, lon), degrees
    #
    def append(self, point):
        point = _as_point(point)
        if self._points:
            self._segments.append(self._make_segment(self._points[-1], point, self.default_mode))
        self._points.append(point)
        self._marks.append(None)
        self._notify()

    ##
    #  \brief Insert a waypoint, splitting a segment.
    #
    #       Both new segments take the current default mode, so a waypoint
    #       inserted with "Follow paths" off forces the track through it.
    #       An imported segment is cut instead: the waypoint goes to the
    #       closest point of its geometry, and both halves stay imported.
    #
    # @param index          index of the new waypoint, [1, len(track) - 1]
    # @param point          (lat, lon), degrees
    #
    def insert(self, index, point):
        if not 1 <= index < len(self._points):
            raise IndexError(f"cannot insert a waypoint at index {index}")
        point = _as_point(point)
        segment = self._segments[index - 1]
        if segment.mode == IMPORTED:
            first, point, second = _split(segment.geometry, point)
            before = Segment(first, IMPORTED, OK)
            after = Segment(second, IMPORTED, OK)
        else:
            before = self._make_segment(self._points[index - 1], point, self.default_mode)
            after = self._make_segment(point, self._points[index], self.default_mode)
        self._segments[index - 1 : index] = [before, after]
        self._points.insert(index, point)
        self._marks.insert(index, None)
        self._notify()

    ##
    #  \brief Move a waypoint; its segments are recomputed.
    #
    #       The segments before and after the waypoint are rebuilt with the
    #       current default mode; imported ones become routed. A bad index
    #       raises IndexError.
    #
    # @param index          waypoint index, [0, len(track) - 1]
    # @param point          new position (lat, lon), degrees
    #
    def move(self, index, point):
        self._check_index(index)
        self._points[index] = _as_point(point)
        if index > 0:
            self._rebuild(index - 1)
        if index < len(self._segments):
            self._rebuild(index)
        self._notify()

    ##
    #  \brief Delete a waypoint; its two segments are merged.
    #
    #       The merged segment takes the current default mode; two imported
    #       segments are joined end to end and stay imported. At either end of
    #       the track, the single adjacent segment is simply dropped. The mark
    #       of the waypoint goes with it.
    #
    # @param index          waypoint index, [0, len(track) - 1]
    #
    def remove(self, index):
        self._check_index(index)
        del self._points[index]
        del self._marks[index]
        if index == 0:
            del self._segments[:1]
        elif index > len(self._segments) - 1:
            del self._segments[-1]
        else:
            first, second = self._segments[index - 1 : index + 1]
            if first.mode == IMPORTED and second.mode == IMPORTED:
                merged = Segment(first.geometry + second.geometry[1:], IMPORTED, OK)
            else:
                merged = self._make_segment(
                    self._points[index - 1], self._points[index], self.default_mode
                )
            self._segments[index - 1 : index + 1] = [merged]
        self._notify()

    ##
    #  \brief Remove every waypoint and point of interest.
    #
    #       The segments and marks go too. Listeners are notified, even if
    #       the track was already empty.
    #
    def clear(self):
        self._points = []
        self._segments = []
        self._marks = []
        self._pois = []
        self._notify()

    ##
    #  \brief Add a whole track at the end (GPX import).
    #
    #       The added segments and marks are checked as in load(). The last
    #       waypoint and the first added one are joined by a segment of the
    #       given mode. The points of interest are added to the current ones.
    #       Listeners are notified once.
    #
    # @param points         waypoints to add, list of (lat, lon)
    # @param segments       their segments, as for load()
    # @param join_mode      mode of the joining segment: STRAIGHT or ROUTED
    # @param marks          their marks, as for load()
    # @param pois           points of interest to add, sequence of Poi
    #
    def extend(self, points, segments, join_mode, marks=None, pois=()):
        added = Track()
        added.load(points, segments, marks, pois)
        if not added._points and not added._pois:
            return
        if not self._points:
            self._points = added._points
            self._segments = added._segments
            self._marks = added._marks
        elif added._points:
            join = self._make_segment(self._points[-1], added._points[0], join_mode)
            self._points.extend(added._points)
            self._segments.append(join)
            self._segments.extend(added._segments)
            self._marks.extend(added._marks)
        self._pois.extend(added._pois)
        self._notify()

    # ----------------------------------------------------------------- marks

    ##
    #  \brief Give a mark to a waypoint, or take it away.
    #
    # @param index          waypoint index, [0, len(track) - 1]
    # @param mark           Mark, or None to remove the mark
    # @return               True when the mark changed
    #
    def set_mark(self, index, mark):
        self._check_index(index)
        mark = as_mark(mark)
        if self._marks[index] == mark:
            return False
        self._marks[index] = mark
        self._notify()
        return True

    ##
    #  \brief Add a point of interest.
    #
    # @param point          (lat, lon), degrees
    # @param mark           Mark of the point
    # @return               index of the new point of interest
    #
    def add_poi(self, point, mark):
        self._pois.append(_as_poi(Poi(point, mark)))
        self._notify()
        return len(self._pois) - 1

    ##
    #  \brief Change the mark of a point of interest.
    #
    # @param index          index of the point of interest
    # @param mark           new Mark
    # @return               True when the mark changed
    #
    def set_poi_mark(self, index, mark):
        self._check_poi(index)
        poi = _as_poi(Poi(self._pois[index].point, mark))
        if poi == self._pois[index]:
            return False
        self._pois[index] = poi
        self._notify()
        return True

    ##
    #  \brief Move a point of interest.
    #
    # @param index          index of the point of interest
    # @param point          new position (lat, lon), degrees
    #
    def move_poi(self, index, point):
        self._check_poi(index)
        self._pois[index] = Poi(_as_point(point), self._pois[index].mark)
        self._notify()

    ##
    #  \brief Delete a point of interest.
    #
    # @param index          index of the point of interest
    #
    def remove_poi(self, index):
        self._check_poi(index)
        del self._pois[index]
        self._notify()

    # --------------------------------------------------------------- routing

    ##
    #  \brief Change the mode of a segment.
    #
    #       A segment switched to ROUTED waits for its route.
    #
    # @param index          segment index, [0, len(segments) - 1]
    # @param mode           STRAIGHT or ROUTED
    # @return               True when the mode changed
    #
    def set_mode(self, index, mode):
        if not 0 <= index < len(self._segments):
            raise IndexError(f"no segment at index {index}")
        if self._segments[index].mode == mode:
            return False
        self._segments[index] = self._make_segment(
            self._points[index], self._points[index + 1], mode
        )
        self._notify()
        return True

    ##
    #  \brief Return the waypoint pairs of the segments waiting for a route.
    #
    #       Segments with the same ends share one entry, so the router computes
    #       their route only once.
    #
    # @return               list of ((lat, lon), (lat, lon)), without
    #                       duplicates, in track order
    #
    def pending_routes(self):
        keys = []
        for index, segment in enumerate(self._segments):
            key = (self._points[index], self._points[index + 1])
            if segment.status == PENDING and key not in keys:
                keys.append(key)
        return keys

    ##
    #  \brief Give its route to every pending segment joining two waypoints.
    #
    #       Not an undoable operation: it completes the change that made the
    #       segment pending.
    #
    # @param a              start waypoint (lat, lon)
    # @param b              end waypoint (lat, lon)
    # @param geometry       route from a to b, as (lat, lon); None marks the
    #                       segments FAILED (straight line)
    # @return               number of segments updated
    #
    def apply_route(self, a, b, geometry):
        a, b = _as_point(a), _as_point(b)
        if geometry is not None:
            geometry = tuple(_as_point(point) for point in geometry)
            segment = Segment(geometry, ROUTED, OK)
        else:
            segment = Segment((a, b), ROUTED, FAILED)
        count = 0
        for index, current in enumerate(self._segments):
            if (
                current.status == PENDING
                and self._points[index] == a
                and self._points[index + 1] == b
            ):
                self._segments[index] = segment
                count += 1
        if count:
            self._notify()
        return count

    ##
    #  \brief Put the failed segments back in the queue.
    #
    #       Failed segments become PENDING again and keep their geometry.
    #       Listeners are notified only when at least one segment changed.
    #
    # @return               number of segments retried
    #
    def retry_failed(self):
        count = 0
        for index, segment in enumerate(self._segments):
            if segment.status == FAILED:
                self._segments[index] = Segment(segment.geometry, segment.mode, PENDING)
                count += 1
        if count:
            self._notify()
        return count

    # ------------------------------------------------------------- searching

    ##
    #  \brief Find the waypoint closest to a world point.
    #
    #       Waypoints are projected to world coordinates for the comparison. On a
    #       tie, the later waypoint wins, as it is drawn on top.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @param tolerance      maximum distance, world units
    # @return               waypoint index, or None when none is close enough
    #
    def nearest_point(self, x, y, tolerance):
        best, best_d2 = None, tolerance * tolerance
        for index, point in enumerate(self._points):
            px, py = geo.latlon_to_world(*point)
            d2 = (px - x) ** 2 + (py - y) ** 2
            if d2 <= best_d2:
                best, best_d2 = index, d2
        return best

    ##
    #  \brief Find the point of interest closest to a world point.
    #
    #       Works as nearest_point(); on a tie, the later point wins.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @param tolerance      maximum distance, world units
    # @return               index of the point of interest, or None
    #
    def nearest_poi(self, x, y, tolerance):
        best, best_d2 = None, tolerance * tolerance
        for index, poi in enumerate(self._pois):
            px, py = geo.latlon_to_world(*poi.point)
            d2 = (px - x) ** 2 + (py - y) ** 2
            if d2 <= best_d2:
                best, best_d2 = index, d2
        return best

    ##
    #  \brief Find the segment passing closest to a world point.
    #
    #       Each piece of each segment geometry is tested in world coordinates.
    #       The closest point is converted back to (lat, lon).
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @param tolerance      maximum distance, world units
    # @return               (segment index, closest point on it as (lat, lon)),
    #                       or None when no segment is close enough
    #
    def nearest_segment(self, x, y, tolerance):
        best, best_d2 = None, tolerance * tolerance
        for index, segment in enumerate(self._segments):
            world = [geo.latlon_to_world(*point) for point in segment.geometry]
            for a, b in zip(world, world[1:], strict=False):
                d2, q = _project((x, y), a, b)
                if d2 <= best_d2:
                    best, best_d2 = (index, q), d2
        if best is None:
            return None
        index, (qx, qy) = best
        return index, geo.world_to_latlon(qx, qy)

    # -------------------------------------------------------------- helpers

    ##
    #  \brief Build the segment joining two waypoints.
    #
    #       A routed segment starts as a straight line waiting for its
    #       route.
    #
    # @param a              start waypoint (lat, lon)
    # @param b              end waypoint (lat, lon)
    # @param mode           segment mode
    # @return               Segment
    #
    def _make_segment(self, a, b, mode):
        return Segment((a, b), mode, PENDING if mode == ROUTED else OK)

    ##
    #  \brief Recompute one segment from its waypoints.
    #
    #       The segment takes the current default mode, so a routed one becomes
    #       pending again. An imported segment becomes routed: its geometry
    #       no longer reaches the waypoint. Listeners are not notified here.
    #
    # @param index          segment index, [0, len(segments) - 1]
    #
    def _rebuild(self, index):
        mode = ROUTED if self._segments[index].mode == IMPORTED else self.default_mode
        self._segments[index] = self._make_segment(
            self._points[index], self._points[index + 1], mode
        )

    ##
    #  \brief Check a waypoint index.
    #
    #       Raises IndexError when the index is outside the waypoint list.
    #       Negative indices are refused too.
    #
    # @param index          waypoint index
    #
    def _check_index(self, index):
        if not 0 <= index < len(self._points):
            raise IndexError(f"no waypoint at index {index}")

    ##
    #  \brief Check a point of interest index.
    #
    #       Raises IndexError when the index is outside the list.
    #
    # @param index          index of a point of interest
    #
    def _check_poi(self, index):
        if not 0 <= index < len(self._pois):
            raise IndexError(f"no point of interest at index {index}")

    ##
    #  \brief Call the listeners.
    #
    #       Called after each change; an exception in a listener stops the loop
    #       and propagates to the caller.
    #
    def _notify(self):
        for callback in self._listeners:
            callback()


##
#  \brief Normalise a point to a tuple of floats.
#
#       This makes points from lists, numpy values or JSON compare equal to
#       the stored waypoints.
#
# @param point          (lat, lon)
# @return               (float, float)
#
def _as_point(point):
    lat, lon = point
    return float(lat), float(lon)


##
#  \brief Return a point of interest with a normalised point and mark.
#
# @param poi            Poi
# @return               Poi
#
def _as_poi(poi):
    return Poi(_as_point(poi.point), as_mark(poi.mark) or Mark())


##
#  \brief Return one mark per waypoint.
#
#       A list of another length is dropped: the waypoints get no mark.
#
# @param marks          sequence of Mark or None, or None
# @param count          waypoint count
# @return               list of Mark or None, of length count
#
def _aligned_marks(marks, count):
    if marks is None or len(marks) != count:
        return [None] * count
    return [as_mark(mark) for mark in marks]
