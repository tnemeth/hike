# Map tiles: disk cache and asynchronous download.
#
# Downloads run in a small thread pool, as many as a web browser opens on
# one server. Only the tiles of the current view are requested, as the OSM
# tile usage policy asks. Results come back to the GUI thread as signals.
# The loader keeps its own queue: the newest requests are downloaded first,
# in the order they were made.

import threading
from pathlib import Path

from hike.jobs import JobReporter
from hike.net import http_get
from hike.qt import QtCore, Signal

OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
MAX_CONNECTIONS = 6


##
#  \brief Download one tile from the OpenStreetMap tile server.
#
#       Blocking call, meant for a worker thread. It uses the thread session
#       with the application User-Agent; HTTP and network errors propagate.
#
# @param zoom           zoom level, [0, 19]
# @param x              tile column, [0, 2**zoom - 1]
# @param y              tile row, [0, 2**zoom - 1]
# @return               PNG data (bytes)
#
def fetch_osm_tile(zoom, x, y):
    return http_get(OSM_TILE_URL.format(z=zoom, x=x, y=y)).content


##
#  \brief Tile store on disk, organised as <directory>/<zoom>/<x>/<y>.png.
#
#       Tiles never expire: the cache lives as long as its directory.
#
class TileCache:
    ##
    #  \brief Create a cache rooted at a directory (created when needed).
    #
    #       Nothing is created here: put() makes the directories on first write.
    #
    # @param directory      cache root directory (str or Path)
    #
    def __init__(self, directory):
        self.directory = Path(directory)

    ##
    #  \brief Return the file path of a tile.
    #
    #       The layout <zoom>/<x>/<y>.png mirrors the tile server URLs.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @return               Path of the tile file (may not exist)
    #
    def path(self, zoom, x, y):
        return self.directory / str(zoom) / str(x) / f"{y}.png"

    ##
    #  \brief Read a tile from the cache.
    #
    #       Any OS error, not only a missing file, is reported as a cache miss.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @return               tile data (bytes), or None when not cached
    #
    def get(self, zoom, x, y):
        try:
            return self.path(zoom, x, y).read_bytes()
        except OSError:
            return None

    ##
    #  \brief Store a tile in the cache.
    #
    #       The file is written under a temporary name then renamed, so a
    #       concurrent reader never sees a partial tile.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @param data           tile data (bytes)
    #
    def put(self, zoom, x, y, data):
        path = self.path(zoom, x, y)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.part")
        tmp.write_bytes(data)
        tmp.replace(path)


##
#  \brief Background job downloading the best queued tile.
#
#       It runs in the TileLoader thread pool and reports back through the
#       loader's reporter, so the result is handled in the GUI thread. The
#       loader starts one job per queued tile; the tile is chosen only when
#       the job runs, so the newest requests go first.
#
class _TileJob(QtCore.QRunnable):
    ##
    #  \brief Prepare the job.
    #
    #       Only stores the loader and its reporter; the tile is taken from
    #       the loader queue in run().
    #
    # @param loader         TileLoader owning the job
    #
    def __init__(self, loader):
        super().__init__()
        self._loader = loader
        self._reporter = loader._reporter

    ##
    #  \brief Download and cache the next tile, then report to the loader.
    #
    #       Tiles that left the view while queued are skipped, which avoids
    #       useless downloads when the user pans or zooms quickly.
    #
    def run(self):
        loader = self._loader
        key, wanted = loader._take_next()
        if key is None:
            return
        if not wanted:
            self._reporter.done.emit(key, None, "")
            return
        cache = loader._current_cache()
        try:
            data = loader._fetch(*key)
            cache.put(*key, data)
        except Exception as error:  # noqa: BLE001 - reported to the GUI
            self._reporter.done.emit(key, None, str(error) or type(error).__name__)
            return
        self._reporter.done.emit(key, data, "")


##
#  \brief Asynchronous tile provider backed by a TileCache.
#
#       The map view reads cached tiles directly and requests missing ones;
#       each download is reported once through tile_ready or tile_failed.
#       A failed tile is not requested again during the session, to avoid
#       hammering the server.
#
#       Each set_wanted() call opens a new wave of requests. Queued tiles of
#       the newest wave are downloaded first, in request order.
#
class TileLoader(QtCore.QObject):
    ## Emitted with (zoom, x, y, data) when a tile has been downloaded.
    tile_ready = Signal(int, int, int, bytes)
    ## Emitted with (zoom, x, y, message) when a download failed.
    tile_failed = Signal(int, int, int, str)

    ##
    #  \brief Create a loader.
    #
    #       The worker count is clamped to [1, MAX_CONNECTIONS]. Idle workers
    #       never expire: each keeps its HTTP session, so its connection stays
    #       open between two views. A lock guards
    #       the queue and the wanted, pending and failed tile sets shared with
    #       the workers.
    #
    # @param cache          TileCache receiving downloaded tiles
    # @param fetch          callable (zoom, x, y) → bytes; None downloads
    #                       from the OSM tile server
    # @param max_workers    maximum simultaneous downloads, [1, MAX_CONNECTIONS]
    # @param parent         parent QObject
    #
    def __init__(self, cache, fetch=None, max_workers=MAX_CONNECTIONS, parent=None):
        super().__init__(parent)
        self.cache = cache
        self._fetch = fetch or fetch_osm_tile
        self._pool = QtCore.QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, min(MAX_CONNECTIONS, max_workers)))
        self._pool.setExpiryTimeout(-1)
        self._lock = threading.Lock()
        self._wanted = set()
        self._pending = set()
        self._failed = set()
        # Queued tiles, not yet taken by a job: key → (-wave, order).
        self._queue = {}
        self._wave = 0
        self._order = 0
        self._reporter = JobReporter()
        self._reporter.done.connect(self._on_job_done)

    ##
    #  \brief Return a tile from the cache without downloading it.
    #
    #       Reads the current cache synchronously, in the calling thread.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @return               tile data (bytes), or None when not cached
    #
    def cached(self, zoom, x, y):
        return self.cache.get(zoom, x, y)

    ##
    #  \brief Store the next downloads in another cache (project change).
    #
    #       Downloads already running finish in the previous cache. Failed
    #       tiles may be requested again.
    #
    # @param cache          new TileCache
    #
    def set_cache(self, cache):
        with self._lock:
            self.cache = cache
            self._failed.clear()

    ##
    #  \brief Declare the tiles currently needed by the view.
    #
    #       Queued downloads of tiles outside this set are skipped. The call
    #       also opens a new wave: the requests that follow go before the
    #       queued ones.
    #
    # @param keys           iterable of (zoom, x, y)
    #
    def set_wanted(self, keys):
        with self._lock:
            self._wanted = set(keys)
            self._wave += 1

    ##
    #  \brief Queue the download of a tile, unless already pending or failed.
    #
    #       The tile is also added to the wanted set, so the job is not skipped
    #       before the next set_wanted() call. A tile still queued moves to the
    #       current wave, after the tiles already requested in it.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @return               True when a download was queued
    #
    def request(self, zoom, x, y):
        key = (zoom, x, y)
        with self._lock:
            if key in self._failed:
                return False
            if key in self._queue:
                self._queue[key] = self._next_rank()
                self._wanted.add(key)
                return False
            if key in self._pending:
                return False
            self._pending.add(key)
            self._wanted.add(key)
            self._queue[key] = self._next_rank()
        self._pool.start(_TileJob(self))
        return True

    ##
    #  \brief Return the number of downloads queued or running.
    #
    #       A tile leaves the pending set when its job reports back, including
    #       skipped jobs.
    #
    # @return               count of pending tiles
    #
    def pending_count(self):
        with self._lock:
            return len(self._pending)

    ##
    #  \brief Cancel queued downloads and wait for running ones.
    #
    #       Clears the wanted set and the pool queue. Running downloads are not
    #       interrupted; the wait gives up after the timeout.
    #
    # @param timeout_ms     maximum wait for running downloads, milliseconds
    #
    def shutdown(self, timeout_ms=3000):
        self.set_wanted(())
        self._pool.clear()
        self._pool.waitForDone(timeout_ms)

    ##
    #  \brief Return the cache receiving downloads (worker thread).
    #
    #       Read under the lock, since set_cache() may change it from the GUI
    #       thread.
    #
    # @return               current TileCache
    #
    def _current_cache(self):
        with self._lock:
            return self.cache

    ##
    #  \brief Return the queue rank of a new request (lock held).
    #
    #       Ranks sort the newest wave first, then by request order.
    #
    # @return               (-wave, order)
    #
    def _next_rank(self):
        self._order += 1
        return (-self._wave, self._order)

    ##
    #  \brief Take the best queued tile (worker thread).
    #
    #       Removes it from the queue under the lock and tells whether it is
    #       still needed, against the latest set_wanted() call.
    #
    # @return               (key, wanted); (None, False) when the queue is
    #                       empty
    #
    def _take_next(self):
        with self._lock:
            if not self._queue:
                return None, False
            key = min(self._queue, key=self._queue.get)
            del self._queue[key]
            return key, key in self._wanted

    ##
    #  \brief Handle the end of a job in the GUI thread.
    #
    #       Removes the tile from the pending set and remembers failures. Emits
    #       tile_ready or tile_failed; a skipped job emits nothing.
    #
    # @param key            (zoom, x, y)
    # @param data           tile data, or None when skipped or failed
    # @param error          error message; empty when not failed
    #
    def _on_job_done(self, key, data, error):
        with self._lock:
            self._pending.discard(key)
            if error:
                self._failed.add(key)
        if data is not None:
            self.tile_ready.emit(*key, bytes(data))
        elif error:
            self.tile_failed.emit(*key, error)
