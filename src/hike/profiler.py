# Elevation profile of the track, kept up to date.
#
# ProfileController watches the track. Once the track stays still for a
# moment, it lists the elevation tiles the track needs, asks the tile loader
# for the missing ones, and builds the profile when all of them are there.
# Downloads run in the loader's worker threads; decoding the tiles and
# building the profile take a few milliseconds and run in the GUI thread.

import numpy

from hike import elevation
from hike.qt import QtCore, QtGui, Signal

# Delay without track change before the profile is computed, milliseconds.
DEBOUNCE_MS = 300

# Profile states.
## Fewer than two waypoints: no profile.
EMPTY = "empty"
## Waiting for elevation tiles.
LOADING = "loading"
## Profile available.
READY = "ready"
## An elevation tile could not be downloaded or read.
FAILED = "failed"


##
#  \brief Decode a Terrarium PNG tile into elevations.
#
#       The image is converted to 8-bit RGB, then each pixel to metres with
#       elevation.decode_terrarium().
#
# @param data           PNG data (bytes)
# @return               float32 array of shape (height, width), metres; None
#                       when the data is not an image
#
def decode_tile(data):
    image = QtGui.QImage.fromData(QtCore.QByteArray(bytes(data)))
    if image.isNull():
        return None
    image = image.convertToFormat(QtGui.QImage.Format.Format_RGB888)
    width, height, stride = image.width(), image.height(), image.bytesPerLine()
    pointer = image.constBits()
    pointer.setsize(stride * height)
    raw = numpy.frombuffer(pointer.asstring(stride * height), dtype=numpy.uint8)
    rgb = raw.reshape(height, stride)[:, : width * 3].reshape(height, width, 3)
    return elevation.decode_terrarium(rgb).astype(numpy.float32)


##
#  \brief Keeps the elevation profile of a track up to date.
#
#       Decoded tiles are kept in memory while the track needs them; the
#       tile files stay in the loader's disk cache. A tile that failed is
#       not asked again until the cache changes.
#
class ProfileController(QtCore.QObject):
    ## Emitted with the new elevation.Profile, or None.
    profile_changed = Signal(object)
    ## Emitted with the new state: EMPTY, LOADING, READY or FAILED.
    state_changed = Signal(str)
    ## Emitted with the error message when an elevation tile fails.
    message = Signal(str)

    ##
    #  \brief Watch a track.
    #
    #       Subscribes to the track and to the loader signals, then handles the
    #       current track at once.
    #
    # @param track          hike.track.Track
    # @param loader         hike.tiles.TileLoader of the elevation tiles
    # @param parent         parent QObject
    #
    def __init__(self, track, loader, parent=None):
        super().__init__(parent)
        self._track = track
        self.loader = loader
        ## Current elevation.Profile, or None.
        self.profile = None
        ## Current state: EMPTY, LOADING, READY or FAILED.
        self.state = EMPTY
        self._grids = {}
        self._needed = set()
        self._failed = set()
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.refresh)
        loader.tile_ready.connect(self._on_tile_ready)
        loader.tile_failed.connect(self._on_tile_failed)
        track.subscribe(self._on_track_changed)
        self._on_track_changed()

    ##
    #  \brief Store the next downloads in another cache (project change).
    #
    #       Failed tiles may be asked again, and the profile is computed again.
    #
    # @param cache          new hike.tiles.TileCache
    #
    def set_cache(self, cache):
        self.loader.set_cache(cache)
        self._failed.clear()
        if self.state != EMPTY:
            self.refresh()

    ##
    #  \brief Compute the profile now, or ask for the tiles it needs.
    #
    #       Called when the debounce timer expires, and when a needed tile
    #       arrives. Decoded tiles no longer needed are dropped from memory.
    #
    def refresh(self):
        self._timer.stop()
        segments = self._track.segments()
        if not segments:
            self._needed = set()
            self._set(None, EMPTY)
            return
        geometries = [segment.geometry for segment in segments]
        samples, waypoints = elevation.track_samples(geometries)
        points = [(lat, lon) for _distance, lat, lon in samples]
        for geometry in geometries:
            points.extend(geometry)
        self._needed = elevation.tile_keys(points)
        self._grids = {key: grid for key, grid in self._grids.items() if key in self._needed}
        missing = [key for key in sorted(self._needed) if self._grid(key) is None]
        if not missing:
            self._set(elevation.build_profile(samples, waypoints, self._grids.get), READY)
            return
        self.loader.set_wanted(self._needed)
        if any(key in self._failed for key in missing):
            self._set(None, FAILED)
            return
        for key in missing:
            self.loader.request(*key)
        self._set(None, LOADING)

    ##
    #  \brief Return the elevations of positions, for the GPX export.
    #
    #       Uses the tiles in memory or in the disk cache; nothing is
    #       downloaded.
    #
    # @param points         list of (lat, lon), degrees
    # @return               list of elevations in metres, or None when a tile
    #                       is not available
    #
    def elevations(self, points):
        for key in elevation.tile_keys(points):
            if self._grid(key) is None:
                return None
        return elevation.elevations_at(points, self._grids.get)

    ##
    #  \brief Return the decoded elevations of a tile.
    #
    #       Looks in memory, then in the loader's disk cache. A cached file
    #       that is not an image counts as a failed tile.
    #
    # @param key            (zoom, x, y)
    # @return               float32 array, or None when not available
    #
    def _grid(self, key):
        grid = self._grids.get(key)
        if grid is None:
            data = self.loader.cached(*key)
            if data is None:
                return None
            grid = decode_tile(data)
            if grid is None:
                self._failed.add(key)
                return None
            self._grids[key] = grid
        return grid

    ##
    #  \brief Set the profile and the state, and emit what changed.
    #
    # @param profile        elevation.Profile, or None
    # @param state          EMPTY, LOADING, READY or FAILED
    #
    def _set(self, profile, state):
        if profile is not self.profile:
            self.profile = profile
            self.profile_changed.emit(profile)
        if state != self.state:
            self.state = state
            self.state_changed.emit(state)

    ##
    #  \brief Schedule a new profile after a track change.
    #
    #       A track without segment empties the profile at once.
    #
    def _on_track_changed(self):
        if self._track.segments():
            self._timer.start()
        else:
            self.refresh()

    ##
    #  \brief Use a downloaded tile.
    #
    #       A tile the track needs is decoded, and the profile is computed once
    #       every needed tile is there.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @param data           PNG data
    #
    def _on_tile_ready(self, zoom, x, y, data):
        key = (zoom, x, y)
        if key not in self._needed:
            return
        grid = decode_tile(data)
        if grid is None:
            self._on_tile_failed(zoom, x, y, "not an elevation tile")
            return
        self._grids[key] = grid
        if not self._timer.isActive() and all(k in self._grids for k in self._needed):
            self.refresh()

    ##
    #  \brief Report a tile that could not be downloaded.
    #
    #       The profile becomes unavailable when the track needs the tile.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @param text           error message
    #
    def _on_tile_failed(self, zoom, x, y, text):
        key = (zoom, x, y)
        self._failed.add(key)
        if key in self._needed and not self._timer.isActive():
            self._set(None, FAILED)
            self.message.emit(text)
