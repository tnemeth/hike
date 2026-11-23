# GPX 1.1 export of the track (requirement F25), with gpxpy (D6).
#
# This module does not use Qt, so it can be tested without a display (N7).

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
#
# @param track          hike.track.Track
# @param name           track name; empty uses DEFAULT_TRACK_NAME
# @param waypoints      True to add the waypoints as numbered wpt elements
# @return               GPX 1.1 document (str)
#
def track_to_gpx(track, name="", waypoints=False):
    gpx = gpxpy.gpx.GPX()
    gpx.creator = f"Hike {__version__}"
    name = name or DEFAULT_TRACK_NAME
    gpx.name = name
    if waypoints:
        for number, (lat, lon) in enumerate(track.points(), start=1):
            gpx.waypoints.append(gpxpy.gpx.GPXWaypoint(lat, lon, name=str(number)))
    gpx_track = gpxpy.gpx.GPXTrack(name=name)
    segment = gpxpy.gpx.GPXTrackSegment()
    for lat, lon in track_points(track):
        segment.points.append(gpxpy.gpx.GPXTrackPoint(lat, lon))
    gpx_track.segments.append(segment)
    gpx.tracks.append(gpx_track)
    return gpx.to_xml(version="1.1")
