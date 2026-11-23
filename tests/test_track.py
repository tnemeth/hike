# Track model tests: operations, length and geometric search (no Qt).

import pytest

from hike import geo
from hike.track import STRAIGHT, Segment, Track, distance_metres, format_length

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
#  \brief The merged segment keeps the mode of the segment before.
#
def test_remove_keeps_mode():
    track = make_track(A, B, C)
    track._segments[0] = Segment((A, B), "routed")
    track.remove(1)
    assert track.segments()[0].mode == "routed"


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
#  \brief load() replaces the track, keeps matching segments and
#         rebuilds inconsistent ones as straight lines.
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
