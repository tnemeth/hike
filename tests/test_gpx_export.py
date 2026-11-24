# GPX export tests (no Qt).

import gpxpy
import pytest

from hike.gpx_export import DEFAULT_TRACK_NAME, track_points, track_to_gpx
from hike.track import Mark, Track


##
#  \brief Build a three-waypoint track whose first segment has a bend.
#
# @return               Track
#
def bent_track():
    track = Track()
    track.load(
        [(45.0, 5.0), (45.1, 5.1), (45.2, 5.0)],
        [
            ("straight", ((45.0, 5.0), (45.05, 5.08), (45.1, 5.1))),
            ("straight", ((45.1, 5.1), (45.2, 5.0))),
        ],
    )
    return track


##
#  \brief Junction points between segments are not repeated.
#
def test_track_points():
    assert track_points(bent_track()) == [
        (45.0, 5.0),
        (45.05, 5.08),
        (45.1, 5.1),
        (45.2, 5.0),
    ]


##
#  \brief The GPX document is valid 1.1, with one track and no wpt by default.
#
def test_gpx_track():
    text = track_to_gpx(bent_track(), "Mont Aiguille")
    assert 'version="1.1"' in text
    gpx = gpxpy.parse(text)
    assert len(gpx.tracks) == 1
    assert gpx.tracks[0].name == "Mont Aiguille"
    points = gpx.tracks[0].segments[0].points
    assert [(p.latitude, p.longitude) for p in points] == track_points(bent_track())
    assert gpx.waypoints == []


##
#  \brief With waypoints, each one becomes a numbered wpt element.
#
def test_gpx_waypoints():
    gpx = gpxpy.parse(track_to_gpx(bent_track(), waypoints=True))
    assert [(w.name, w.latitude, w.longitude) for w in gpx.waypoints] == [
        ("1", 45.0, 5.0),
        ("2", 45.1, 5.1),
        ("3", 45.2, 5.0),
    ]
    assert gpx.tracks[0].name == DEFAULT_TRACK_NAME


##
#  \brief An empty or single-point track still gives a valid document.
#
def test_short_tracks():
    gpx = gpxpy.parse(track_to_gpx(Track()))
    assert gpx.tracks[0].segments[0].points == []
    track = Track()
    track.append((45.0, 5.0))
    points = gpxpy.parse(track_to_gpx(track)).tracks[0].segments[0].points
    assert [(p.latitude, p.longitude) for p in points] == [pytest.approx((45.0, 5.0))]


##
#  \brief With elevations, every track point and waypoint gets an ele element.
#
def test_gpx_elevations():
    asked = []

    def elevations(points):
        asked.append(list(points))
        return [1000.0 + index + 0.04 for index in range(len(points))]

    gpx = gpxpy.parse(track_to_gpx(bent_track(), waypoints=True, elevations=elevations))
    assert len(asked) == 2
    points = gpx.tracks[0].segments[0].points
    assert [p.elevation for p in points] == [1000.0, 1001.0, 1002.0, 1003.0]
    assert [w.elevation for w in gpx.waypoints] == [1000.0, 1001.0, 1002.0]


##
#  \brief Marked waypoints and points of interest are always written.
#
#       They carry their name, a Garmin symbol and their kind. Unmarked
#       waypoints keep their number, only on request.
#
def test_gpx_marks_and_pois():
    track = bent_track()
    track.set_mark(1, Mark("Col du Coq", "pass"))
    track.add_poi((45.15, 5.2), Mark("", "water"))
    gpx = gpxpy.parse(track_to_gpx(track))
    assert [(w.name, w.symbol, w.type) for w in gpx.waypoints] == [
        ("Col du Coq", "Summit", "pass"),
        (None, "Drinking Water", "water"),
    ]
    gpx = gpxpy.parse(track_to_gpx(track, waypoints=True))
    assert [w.name for w in gpx.waypoints] == ["1", "Col du Coq", "3", None]
    assert gpx.waypoints[0].symbol is None


##
#  \brief A point of interest outside the elevation data has no ele element.
#
#       The track keeps its elevations.
#
def test_poi_without_elevation():
    track = bent_track()
    track.add_poi((46.0, 6.0), Mark("Loin", "other"))

    def elevations(points):
        if (46.0, 6.0) in points:
            return None
        return [1000.0] * len(points)

    gpx = gpxpy.parse(track_to_gpx(track, elevations=elevations))
    assert gpx.waypoints[0].elevation is None
    assert gpx.tracks[0].segments[0].points[0].elevation == 1000.0


##
#  \brief Without elevation data, no point gets an ele element.
#
def test_gpx_without_elevations():
    text = track_to_gpx(bent_track(), waypoints=True, elevations=lambda points: None)
    assert "<ele>" not in text
    assert "<ele>" not in track_to_gpx(bent_track())
