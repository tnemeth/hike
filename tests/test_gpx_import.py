# GPX import tests: reading, simplification and conversion (no Qt).

import math
from pathlib import Path

import pytest

from hike.gpx_export import track_points, track_to_gpx
from hike.gpx_import import (
    ROUTE,
    TRACK,
    Candidate,
    GpxFile,
    GpxImportError,
    Wpt,
    parse_gpx,
    read_gpx,
    simplify,
    to_track,
)
from hike.track import (
    IMPORTED,
    OTHER,
    ROUTED,
    STRAIGHT,
    Mark,
    Poi,
    Track,
    distance_metres,
)

DATA = Path(__file__).parent / "data" / "gpx"


##
#  \brief Return the distance from a point to a segment, in metres.
#
#       Uses a local flat projection, accurate enough over a few kilometres.
#
# @param p              point (lat, lon)
# @param a              segment start (lat, lon)
# @param b              segment end (lat, lon)
# @return               distance, metres
#
def distance_to_segment(p, a, b):
    scale = 6371008.8 * math.pi / 180.0
    cos = math.cos(math.radians(a[0]))

    def xy(q):
        return ((q[1] - a[1]) * scale * cos, (q[0] - a[0]) * scale)

    (px, py), (bx, by) = xy(p), xy(b)
    length2 = bx * bx + by * by
    t = 0.0 if length2 == 0 else min(1.0, max(0.0, (px * bx + py * by) / length2))
    return math.hypot(px - t * bx, py - t * by)


##
#  \brief Build a zigzag line: 300 points, 50 m teeth every 250 m.
#
# @return               tuple of (lat, lon)
#
def zigzag():
    points = []
    for index in range(300):
        north = index * 10.0
        east = 50.0 if (index // 25) % 2 else 0.0
        east += 0.5 * math.sin(index)
        metres_per_degree = 111195.0 * math.cos(math.radians(45.0))
        points.append((45.0 + north / 111195.0, 5.0 + east / metres_per_degree))
    return tuple(points)


##
#  \brief Tracks, empty tracks and routes are listed in file order.
#
def test_read_candidates():
    content = read_gpx(DATA / "several.gpx")
    assert content.creator == "Hand"
    assert [(c.name, c.kind) for c in content.candidates] == [
        ("Morning", TRACK),
        ("", TRACK),
        ("Planned", ROUTE),
    ]
    morning = content.candidates[0]
    assert len(morning.parts) == 2
    assert morning.parts[1] == ((45.01, 5.01), (45.011, 5.012))
    assert morning.size == 5
    assert content.waypoints == (Wpt("Parking", (45.0, 5.0)),)


##
#  \brief Unreadable, invalid and empty files raise GpxImportError.
#
# @param tmp_path       pytest temporary directory
#
def test_read_errors(tmp_path):
    with pytest.raises(GpxImportError, match="not a valid GPX file"):
        read_gpx(DATA / "broken.gpx")
    with pytest.raises(GpxImportError, match="no track or route"):
        read_gpx(DATA / "no_track.gpx")
    with pytest.raises(GpxImportError, match="cannot read") as info:
        read_gpx(tmp_path / "missing.gpx")
    assert info.value.template == "cannot read {0}: {1}"


##
#  \brief A straight line keeps its two ends; short lines are kept whole.
#
def test_simplify_straight_line():
    line = [(45.0 + index * 1e-4, 5.0) for index in range(50)]
    assert simplify(line) == [0, 49]
    assert simplify(line[:2]) == [0, 1]
    assert simplify(line[:1]) == [0]
    assert simplify([]) == []


##
#  \brief Every removed point stays within the tolerance of the simplified line.
#
def test_simplify_tolerance():
    points = zigzag()
    kept = simplify(points, 10.0)
    assert kept[0] == 0 and kept[-1] == len(points) - 1
    assert 4 < len(kept) < 60
    for first, last in zip(kept, kept[1:], strict=False):
        for index in range(first + 1, last):
            assert distance_to_segment(points[index], points[first], points[last]) <= 10.0


##
#  \brief Imported segments keep every original point between their waypoints.
#
def test_to_track_keeps_geometry():
    points = zigzag()
    waypoints, segments, marks, pois = to_track(Candidate("Zigzag", TRACK, (points,)))
    assert marks == [None] * len(waypoints) and pois == []
    assert waypoints[0] == points[0] and waypoints[-1] == points[-1]
    assert len(segments) == len(waypoints) - 1
    assert all(mode == IMPORTED for mode, _geometry in segments)
    joined = list(segments[0][1])
    for _mode, geometry in segments[1:]:
        joined.extend(geometry[1:])
    assert tuple(joined) == points
    track = Track()
    track.load(waypoints, segments)
    assert track_points(track) == list(points)


##
#  \brief Parts of a track are joined by straight segments.
#
def test_to_track_joins_parts():
    morning = read_gpx(DATA / "several.gpx").candidates[0]
    waypoints, segments, _marks, _pois = to_track(morning)
    assert [mode for mode, _geometry in segments] == [IMPORTED, IMPORTED, STRAIGHT, IMPORTED]
    assert segments[2][1] == ((45.002, 5.0), (45.01, 5.01))
    assert waypoints == [
        (45.0, 5.0),
        (45.001, 5.001),
        (45.002, 5.0),
        (45.01, 5.01),
        (45.011, 5.012),
    ]


##
#  \brief A file exported by Hike with its waypoints gets them back, unsimplified.
#
def test_hike_file_round_trip():
    track = Track()
    track.load(
        [(45.0, 5.0), (45.0001, 5.0001), (45.01, 5.0)],
        [
            (ROUTED, ((45.0, 5.0), (45.00005, 5.00002), (45.0001, 5.0001))),
            (STRAIGHT, ((45.0001, 5.0001), (45.01, 5.0))),
        ],
    )
    track.set_mark(1, Mark("Col du Coq", "pass"))
    track.add_poi((45.005, 5.01), Mark("Source", "water"))
    content = parse_gpx(track_to_gpx(track, "Loop", waypoints=True))
    waypoints, segments, marks, pois = to_track(content.candidates[0], content)
    assert waypoints == pytest.approx(track.points())
    assert [len(geometry) for _mode, geometry in segments] == [3, 2]
    assert all(mode == IMPORTED for mode, _geometry in segments)
    assert marks == [None, Mark("Col du Coq", "pass"), None]
    assert pois == [Poi((45.005, 5.01), Mark("Source", "water"))]


##
#  \brief Without its unmarked waypoints, a Hike file keeps its marked ones.
#
#       The file is simplified, but the marked waypoint lying on the track
#       is kept as a waypoint, with its mark.
#
def test_hike_file_with_marked_waypoints_only():
    points = zigzag()
    track = Track()
    track.load(
        [points[0], points[137], points[-1]],
        [(IMPORTED, points[:138]), (IMPORTED, points[137:])],
        [Mark("", "parking"), Mark("Pont", "bridge"), None],
        [Poi((45.0, 5.1), Mark("Gîte", "shelter"))],
    )
    content = parse_gpx(track_to_gpx(track, "Zigzag"))
    waypoints, _segments, marks, pois = to_track(content.candidates[0], content)
    assert len(waypoints) > 3
    assert marks[0] == Mark("", "parking")
    assert marks[waypoints.index(points[137])] == Mark("Pont", "bridge")
    assert pois == [Poi((45.0, 5.1), Mark("Gîte", "shelter"))]


##
#  \brief Without its numbered waypoints, a Hike file is simplified like any other.
#
def test_hike_file_without_matching_waypoints():
    points = zigzag()
    content = GpxFile("Hike 1.0", (Candidate("", TRACK, (points,)),), (Wpt("1", points[0]),))
    waypoints, _segments, marks, _pois = to_track(content.candidates[0], content)
    assert len(waypoints) == len(simplify(points))
    assert not any(marks)
    stranger = GpxFile("Other", content.candidates, (Wpt("1", points[0]), Wpt("2", points[-1])))
    waypoints, _segments, _marks, _pois = to_track(stranger.candidates[0], stranger)
    assert len(waypoints) == len(simplify(points))


##
#  \brief The wpt elements of another application become points of interest.
#
#       Their kind comes from the type, then from the symbol.
#
def test_foreign_wpts_become_pois():
    content = parse_gpx(
        """<?xml version="1.0"?>
<gpx version="1.1" creator="Other" xmlns="http://www.topografix.com/GPX/1/1">
  <wpt lat="45.2" lon="5.2"><name>Pic</name><sym>Summit</sym></wpt>
  <wpt lat="45.3" lon="5.3"><name>Eau</name><sym>Flag, Red</sym><type>water</type></wpt>
  <wpt lat="45.4" lon="5.4"></wpt>
  <wpt lat="45.0" lon="5.0"><name>Départ</name></wpt>
  <trk><trkseg>
    <trkpt lat="45.0" lon="5.0"></trkpt>
    <trkpt lat="45.001" lon="5.0"></trkpt>
  </trkseg></trk>
</gpx>"""
    )
    _waypoints, _segments, marks, pois = to_track(content.candidates[0], content)
    assert marks == [Mark("Départ", OTHER), None]
    assert pois == [
        Poi((45.2, 5.2), Mark("Pic", "summit")),
        Poi((45.3, 5.3), Mark("Eau", "water")),
        Poi((45.4, 5.4), Mark("", OTHER)),
    ]


##
#  \brief Forced points are kept by the simplification.
#
def test_simplify_forced():
    line = [(45.0 + index * 1e-4, 5.0) for index in range(50)]
    assert simplify(line, forced={20, 31}) == [0, 20, 31, 49]
    assert simplify(line, forced={0, 99}) == [0, 49]


##
#  \brief A route is imported like a track, with its corners as waypoints.
#
def test_route_import():
    route = read_gpx(DATA / "several.gpx").candidates[2]
    waypoints, segments, _marks, _pois = to_track(route)
    assert waypoints == [(44.0, 4.0), (44.01, 4.0), (44.01, 4.01)]
    total = sum(
        distance_metres(a, b)
        for _mode, geometry in segments
        for a, b in zip(geometry, geometry[1:], strict=False)
    )
    assert total == pytest.approx(
        distance_metres((44.0, 4.0), (44.01, 4.0)) + distance_metres((44.01, 4.0), (44.01, 4.01))
    )
