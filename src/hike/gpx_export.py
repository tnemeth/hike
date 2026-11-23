# GPX 1.1 export of the track, with gpxpy.
#
# This module does not use Qt, so it can be tested without a display.

import gpxpy.gpx

from hike import __version__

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
#  \brief Build the GPX document of a track.
#
#       The whole track goes into a single trk with one trkseg, built from
#       track_points(). The creator attribute names Hike and its version.
#       With elevations, every point gets an ele element, rounded to the
#       decimetre; when they are not available, no point gets one.
#
# @param track          hike.track.Track
# @param name           track name; empty uses DEFAULT_TRACK_NAME
# @param waypoints      True to add the waypoints as numbered wpt elements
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
    wpts = track.points() if waypoints else []
    heights = _elevations(elevations, points + wpts)
    point_heights, wpt_heights = heights[: len(points)], heights[len(points) :]
    for number, ((lat, lon), height) in enumerate(zip(wpts, wpt_heights, strict=True), start=1):
        gpx.waypoints.append(gpxpy.gpx.GPXWaypoint(lat, lon, elevation=height, name=str(number)))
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
