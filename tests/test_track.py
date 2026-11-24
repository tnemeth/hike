# Track model tests: operations, length and geometric search (no Qt).

import pytest

from hike import geo
from hike.track import (
    FAILED,
    IMPORTED,
    OK,
    OTHER,
    PENDING,
    ROUTED,
    STRAIGHT,
    Mark,
    Poi,
    Segment,
    Track,
    as_mark,
    distance_metres,
    format_length,
)

A = (45.0, 5.0)
B = (45.0, 5.1)
C = (45.1, 5.1)
D = (45.1, 5.0)


##
#  \brief Build a track from points.
#
# @param points         waypoints (lat, lon)
# @return               Track
#
def make_track(*points):
    track = Track()
    for point in points:
        track.append(point)
    return track


##
#  \brief Return the end points of every segment.
#
# @param track          Track
# @return               list of (start, end)
#
def ends(track):
    return [(segment.geometry[0], segment.geometry[-1]) for segment in track.segments()]


##
#  \brief Appending builds one straight segment per pair of waypoints.
#
def test_append():
    track = make_track(A, B, C)
    assert track.points() == [A, B, C]
    assert ends(track) == [(A, B), (B, C)]
    assert all(segment.mode == STRAIGHT for segment in track.segments())


##
#  \brief A single waypoint has no segment and no length.
#
def test_single_point():
    track = make_track(A)
    assert len(track) == 1
    assert track.segments() == []
    assert track.length_metres() == 0.0


##
#  \brief Inserting splits a segment in two.
#
def test_insert():
    track = make_track(A, C)
    track.insert(1, B)
    assert track.points() == [A, B, C]
    assert ends(track) == [(A, B), (B, C)]


##
#  \brief Insertion outside the track is refused.
#
def test_insert_out_of_range():
    track = make_track(A, B)
    with pytest.raises(IndexError):
        track.insert(0, C)
    with pytest.raises(IndexError):
        track.insert(2, C)


##
#  \brief Moving a waypoint rebuilds the segments touching it.
#
def test_move():
    track = make_track(A, B, C)
    track.move(1, D)
    assert ends(track) == [(A, D), (D, C)]
    track.move(0, B)
    assert ends(track) == [(B, D), (D, C)]
    track.move(2, A)
    assert ends(track) == [(B, D), (D, A)]


##
#  \brief Removing a middle waypoint merges its segments; ends just drop.
#
def test_remove():
    track = make_track(A, B, C, D)
    track.remove(1)
    assert track.points() == [A, C, D]
    assert ends(track) == [(A, C), (C, D)]
    track.remove(0)
    assert ends(track) == [(C, D)]
    track.remove(1)
    assert track.points() == [C]
    assert track.segments() == []
    track.remove(0)
    assert len(track) == 0
    with pytest.raises(IndexError):
        track.remove(0)


##
#  \brief Segments rebuilt by an edit take the current default mode.
#
#       So with "Follow paths" off, the edited waypoints are joined by
#       straight lines.
#
def test_edits_use_default_mode():
    track = make_track(A, B, C)
    track._segments[0] = Segment((A, B), ROUTED)
    track.remove(1)
    assert track.segments()[0].mode == STRAIGHT

    track.default_mode = ROUTED
    track.insert(1, B)
    assert [segment.mode for segment in track.segments()] == [ROUTED, ROUTED]

    track.default_mode = STRAIGHT
    track.move(1, D)
    assert [segment.mode for segment in track.segments()] == [STRAIGHT, STRAIGHT]
    track.insert(1, B)
    assert [segment.mode for segment in track.segments()] == [STRAIGHT] * 3


##
#  \brief A snapshot restores an earlier state.
#
def test_snapshot_restore():
    track = make_track(A, B)
    saved = track.snapshot()
    track.append(C)
    track.move(0, D)
    track.restore(saved)
    assert track.points() == [A, B]
    assert ends(track) == [(A, B)]


##
#  \brief Listeners are called after every change.
#
def test_listeners():
    track = Track()
    calls = []
    track.subscribe(lambda: calls.append(len(track)))
    track.append(A)
    track.append(B)
    track.move(0, C)
    track.remove(0)
    track.clear()
    assert calls == [1, 2, 2, 1, 0]


##
#  \brief One degree of latitude is about 111.2 km.
#
def test_distance():
    assert distance_metres((45.0, 5.0), (46.0, 5.0)) == pytest.approx(111195, rel=1e-4)
    assert distance_metres(A, A) == 0.0


##
#  \brief The length is the sum of the segment lengths.
#
def test_length():
    track = make_track(A, B, C)
    expected = distance_metres(A, B) + distance_metres(B, C)
    assert track.length_metres() == pytest.approx(expected)


##
#  \brief Lengths are shown in metres below one kilometre.
#
def test_format_length():
    assert format_length(0.0) == "0 m"
    assert format_length(850.4) == "850 m"
    assert format_length(12345.0) == "12.35 km"
    comma = lambda value, decimals: f"{value:.{decimals}f}".replace(".", ",")  # noqa: E731
    assert format_length(12345.0, comma) == "12,35 km"


##
#  \brief The nearest waypoint is found within the tolerance only.
#
def test_nearest_point():
    track = make_track(A, B, C)
    bx, by = geo.latlon_to_world(*B)
    assert track.nearest_point(bx + 1e-5, by, 1e-4) == 1
    assert track.nearest_point(bx + 1e-3, by, 1e-4) is None


##
#  \brief The nearest segment and the projected point are returned.
#
def test_nearest_segment():
    track = make_track(A, B, C)
    ax, ay = geo.latlon_to_world(*A)
    bx, by = geo.latlon_to_world(*B)
    mid_x = (ax + bx) / 2.0
    hit = track.nearest_segment(mid_x, ay + 1e-5, 1e-4)
    assert hit is not None
    index, (lat, lon) = hit
    assert index == 0
    px, py = geo.latlon_to_world(lat, lon)
    assert px == pytest.approx(mid_x)
    assert py == pytest.approx(ay)
    assert track.nearest_segment(mid_x, ay + 1e-3, 1e-4) is None


##
#  \brief load() replaces the track and rebuilds inconsistent segments as straight lines.
#
#       Matching segments are kept.
#
def test_load():
    track = Track()
    calls = []
    track.subscribe(lambda: calls.append(1))
    bent = (A, (45.01, 5.05), B)
    track.load([A, B, C], [("routed", bent), (STRAIGHT, (B, C))])
    assert track.points() == [A, B, C]
    assert track.segments() == [Segment(bent, "routed"), Segment((B, C))]
    assert calls == [1]

    track.load([A, B, C], [(STRAIGHT, (A, C))])
    assert track.segments() == [Segment((A, B)), Segment((B, C))]

    track.load([], [])
    assert len(track) == 0 and track.segments() == []

    track.load([A, B], [(ROUTED, (A, B), PENDING)])
    assert track.segments() == [Segment((A, B), ROUTED, PENDING)]


##
#  \brief Routed segments wait for their route; straight ones never wait.
#
#       Changes put routed segments back in the queue.
#
def test_routed_segments_wait():
    track = make_track(A, B)
    assert track.segments()[0].status == OK
    track.default_mode = ROUTED
    track.append(C)
    assert track.segments()[1] == Segment((B, C), ROUTED, PENDING)
    assert track.pending_routes() == [(B, C)]
    route = (B, (45.05, 5.12), C)
    assert track.apply_route(B, C, route) == 1
    assert track.segments()[1] == Segment(route, ROUTED, OK)
    assert track.pending_routes() == []
    assert track.length_metres() > distance_metres(A, B) + distance_metres(B, C)

    track.insert(2, (45.05, 5.1))
    assert [segment.status for segment in track.segments()] == [OK, PENDING, PENDING]
    assert track.apply_route(A, C, route) == 0


##
#  \brief A missing route leaves a failed straight line, which retry_failed() queues again.
#
def test_failed_route_and_retry():
    track = Track()
    track.default_mode = ROUTED
    track.append(A)
    track.append(B)
    calls = []
    track.subscribe(lambda: calls.append(1))
    track.apply_route(A, B, None)
    assert track.segments() == [Segment((A, B), ROUTED, FAILED)]
    assert calls == [1]
    assert track.retry_failed() == 1
    assert track.segments()[0].status == PENDING
    assert track.retry_failed() == 0


##
#  \brief set_mode() switches one segment.
#
def test_set_mode():
    track = make_track(A, B, C)
    assert track.set_mode(1, ROUTED)
    assert track.segments()[1] == Segment((B, C), ROUTED, PENDING)
    assert not track.set_mode(1, ROUTED)
    assert track.set_mode(1, STRAIGHT)
    assert track.segments()[1] == Segment((B, C))
    with pytest.raises(IndexError):
        track.set_mode(2, ROUTED)


##
#  \brief Build a track of two imported segments, A → B → C, with bends.
#
# @return               Track
#
def imported_track():
    track = Track()
    track.load(
        [A, B, C],
        [
            (IMPORTED, (A, (45.0, 5.05), B)),
            (IMPORTED, (B, (45.05, 5.1), C)),
        ],
    )
    return track


##
#  \brief Imported segments never wait for a route.
#
def test_imported_segments_are_not_routed():
    track = imported_track()
    assert [segment.status for segment in track.segments()] == [OK, OK]
    assert track.pending_routes() == []


##
#  \brief Moving a waypoint turns its imported segments into routed ones.
#
#       The other segments keep their geometry.
#
def test_move_routes_imported_neighbours():
    track = imported_track()
    track.append(D)
    track.move(2, (45.1, 5.11))
    first, second, third = track.segments()
    assert first.mode == IMPORTED and len(first.geometry) == 3
    assert second == Segment((B, (45.1, 5.11)), ROUTED, PENDING)
    assert third.mode == STRAIGHT


##
#  \brief Inserting into an imported segment cuts its geometry, both halves imported.
#
def test_insert_cuts_imported_segment():
    track = imported_track()
    track.insert(1, (45.0001, 5.03))
    first, second, _third = track.segments()
    cut = track.points()[1]
    assert cut == pytest.approx((45.0, 5.03), abs=1e-6)
    assert first.mode == IMPORTED and second.mode == IMPORTED
    assert first.geometry == (A, cut)
    assert second.geometry == (cut, (45.0, 5.05), B)


##
#  \brief Removing a waypoint between two imported segments joins their geometries.
#
def test_remove_joins_imported_segments():
    track = imported_track()
    track.remove(1)
    assert track.segments() == [
        Segment((A, (45.0, 5.05), B, (45.05, 5.1), C), IMPORTED, OK)
    ]
    mixed = imported_track()
    mixed.set_mode(1, STRAIGHT)
    mixed.remove(1)
    assert mixed.segments() == [Segment((A, C))]


##
#  \brief extend() adds a track after the last waypoint, with a joining segment.
#
def test_extend():
    track = make_track(A, B)
    track.extend([C, D], [(IMPORTED, (C, (45.1, 5.05), D))], ROUTED)
    assert track.points() == [A, B, C, D]
    assert [segment.mode for segment in track.segments()] == [STRAIGHT, ROUTED, IMPORTED]
    assert track.segments()[1].status == PENDING
    empty = Track()
    empty.extend([C, D], [(IMPORTED, (C, D))], ROUTED)
    assert empty.points() == [C, D]


##
#  \brief A segment of unknown mode is loaded as a straight line.
#
def test_unknown_mode_loads_straight():
    track = Track()
    track.load([A, B], [("teleport", (A, C, B))])
    assert track.segments() == [Segment((A, B))]


PASS = Mark("Col de la Croix", "pass")
SPRING = Mark("Source", "water")


##
#  \brief as_mark() strips the name and turns an unknown kind into OTHER.
#
def test_as_mark():
    assert as_mark(None) is None
    assert as_mark(Mark("  Pont  ", "bridge")) == Mark("Pont", "bridge")
    assert as_mark(Mark("X", "volcano")) == Mark("X", OTHER)


##
#  \brief Marks follow their waypoints through the track operations.
#
def test_marks_follow_waypoints():
    track = make_track(A, B, C)
    assert track.marks() == [None, None, None]
    assert track.set_mark(1, PASS)
    assert not track.set_mark(1, PASS)
    track.insert(1, (45.0, 5.05))
    assert track.marks() == [None, None, PASS, None]
    track.move(2, (45.01, 5.1))
    assert track.marks()[2] == PASS
    track.append(D)
    assert track.marks() == [None, None, PASS, None, None]
    track.remove(1)
    assert track.marks() == [None, PASS, None, None]
    assert track.set_mark(1, None)
    assert track.marks() == [None, None, None, None]
    with pytest.raises(IndexError):
        track.set_mark(4, PASS)


##
#  \brief load() keeps marks matching the waypoints and drops the others.
#
def test_load_marks():
    track = Track()
    track.load([A, B], [(STRAIGHT, (A, B))], [PASS, None], [Poi(C, SPRING)])
    assert track.marks() == [PASS, None]
    assert track.pois() == [Poi(C, SPRING)]
    track.load([A, B], [(STRAIGHT, (A, B))], [PASS])
    assert track.marks() == [None, None]
    assert track.pois() == []


##
#  \brief Points of interest can be added, changed, moved and deleted.
#
def test_pois():
    track = make_track(A, B)
    calls = []
    track.subscribe(lambda: calls.append(1))
    assert track.add_poi([45.05, 5.05], SPRING) == 0
    assert track.pois() == [Poi((45.05, 5.05), SPRING)]
    assert track.set_poi_mark(0, PASS)
    assert not track.set_poi_mark(0, PASS)
    track.move_poi(0, C)
    assert track.pois() == [Poi(C, PASS)]
    track.remove_poi(0)
    assert track.pois() == []
    assert len(calls) == 4
    with pytest.raises(IndexError):
        track.remove_poi(0)


##
#  \brief nearest_poi() finds a point of interest within the tolerance.
#
def test_nearest_poi():
    track = Track()
    track.add_poi(A, SPRING)
    track.add_poi(C, PASS)
    x, y = geo.latlon_to_world(*C)
    assert track.nearest_poi(x + 1e-6, y, 1e-5) == 1
    assert track.nearest_poi(x + 1.0, y, 1e-5) is None


##
#  \brief Snapshots hold the marks and points of interest; clear() empties both.
#
def test_snapshot_marks_and_clear():
    track = make_track(A, B)
    track.set_mark(0, PASS)
    track.add_poi(C, SPRING)
    snapshot = track.snapshot()
    track.clear()
    assert track.marks() == [] and track.pois() == []
    track.restore(snapshot)
    assert track.marks() == [PASS, None]
    assert track.pois() == [Poi(C, SPRING)]


##
#  \brief extend() adds the marks and points of interest after the current ones.
#
def test_extend_marks_and_pois():
    track = make_track(A, B)
    track.add_poi(D, SPRING)
    track.extend([C, D], [(STRAIGHT, (C, D))], STRAIGHT, [PASS, None], [Poi(A, PASS)])
    assert track.marks() == [None, None, PASS, None]
    assert track.pois() == [Poi(D, SPRING), Poi(A, PASS)]
    empty = Track()
    empty.add_poi(D, SPRING)
    empty.extend([C, D], [(STRAIGHT, (C, D))], STRAIGHT, [None, PASS])
    assert empty.marks() == [None, PASS]
    assert empty.pois() == [Poi(D, SPRING)]
