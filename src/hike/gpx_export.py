# GPX 1.1 export of the track, with gpxpy.
#
# This module does not use Qt, so it can be tested without a display.

import gpxpy.gpx

from hike import __version__
from hike.track import KINDS

DEFAULT_TRACK_NAME = "Hike track"


##
#  \brief Return the points of a track, following its segments.
#
#       The end of a segment is the start of the next one: junction points
#       are not repeated.
#
# @param track          hike.track.Track
# @return               list of (lat, lon)
#
def track_points(track):
    segments = track.segments()
    if not segments:
        return track.points()
    points = list(segments[0].geometry)
    for segment in segments[1:]:
        points.extend(segment.geometry[1:])
    return points


##
#  \brief Return the wpt elements to write: (point, name, mark).
#
#       Marked waypoints come first, in track order, then the points of
#       interest. Unmarked waypoints are added, numbered from 1, only on
#       request.
#
# @param track          hike.track.Track
# @param waypoints      True to add the unmarked waypoints too
# @return               list of ((lat, lon), name, Mark or None)
#
def track_wpts(track, waypoints=False):
    wpts = []
    for number, (point, mark) in enumerate(zip(track.points(), track.marks(), strict=True), 1):
        if mark is not None:
            wpts.append((point, mark.name, mark))
        elif waypoints:
            wpts.append((point, str(number), None))
    wpts.extend((poi.point, poi.mark.name, poi.mark) for poi in track.pois())
    return wpts


##
#  \brief Build the GPX document of a track.
#
#       The whole track goes into a single trk with one trkseg, built from
#       track_points(). The creator attribute names Hike and its version.
#       Marked waypoints and points of interest become wpt elements with a
#       name, a Garmin symbol (sym) and their kind (type).
#
#       With elevations, every track point gets an ele element, rounded to
#       the decimetre; when they are not available, no point gets one. The
#       wpt elevations are asked apart: a point of interest outside the
#       known elevation tiles leaves the wpt elements without elevation.
#
# @param track          hike.track.Track
# @param name           track name; empty uses DEFAULT_TRACK_NAME
# @param waypoints      True to add the unmarked waypoints as numbered wpt
#                       elements too
# @param elevations     callable (list of (lat, lon)) → list of elevations
#                       in metres, or None when not available; None writes
#                       no elevation
# @return               GPX 1.1 document (str)
#
def track_to_gpx(track, name="", waypoints=False, elevations=None):
    gpx = gpxpy.gpx.GPX()
    gpx.creator = f"Hike {__version__}"
    name = name or DEFAULT_TRACK_NAME
    gpx.name = name
    points = track_points(track)
    wpts = track_wpts(track, waypoints)
    point_heights = _elevations(elevations, points)
    wpt_heights = _elevations(elevations, [point for point, _name, _mark in wpts])
    for ((lat, lon), wpt_name, mark), height in zip(wpts, wpt_heights, strict=True):
        wpt = gpxpy.gpx.GPXWaypoint(lat, lon, elevation=height, name=wpt_name or None)
        if mark is not None:
            wpt.symbol = KINDS[mark.kind]
            wpt.type = mark.kind
        gpx.waypoints.append(wpt)
    gpx_track = gpxpy.gpx.GPXTrack(name=name)
    segment = gpxpy.gpx.GPXTrackSegment()
    for (lat, lon), height in zip(points, point_heights, strict=True):
        segment.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon, elevation=height))
    gpx_track.segments.append(segment)
    gpx.tracks.append(gpx_track)
    return gpx.to_xml(version="1.1")


##
#  \brief Return the elevations to write, one per point.
#
# @param elevations     callable as in track_to_gpx(), or None
# @param points         list of (lat, lon)
# @return               list of elevations rounded to 0.1 m, or of None when
#                       not available
#
def _elevations(elevations, points):
    heights = elevations(points) if elevations is not None and points else None
    if heights is None:
        return [None] * len(points)
    return [round(float(height), 1) for height in heights]
