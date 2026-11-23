# Background routing of the track segments (requirements F20 to F22, N6).
#
# Router computes routes in a worker thread and caches them in memory.
# RouteController watches the track: it gives their route to the segments
# waiting for one, from the memory cache when possible, otherwise by asking
# the Router once the track stays still for a moment.

import json
import threading

from hike import routing
from hike.qt import QtCore, Signal

# Delay without track change before routes are requested, milliseconds.
DEBOUNCE_MS = 300


##
#  \brief Background job computing one route.
#
class _RouteJob(QtCore.QRunnable):
    ##
    #  \brief Prepare the job.
    #
    # @param router         Router owning the job
    # @param key            ((lat, lon), (lat, lon)) of the segment
    #
    def __init__(self, router, key):
        super().__init__()
        self._router = router
        self._key = key

    ##
    #  \brief Compute the route and report to the router.
    #
    #       Routes no longer wanted are skipped.
    #
    def run(self):
        router = self._router
        if not router._still_wanted(self._key):
            router._job_done.emit(self._key, None, "")
            return
        try:
            geometry = routing.compute_route(*self._key, router._load_cell)
            router._job_done.emit(self._key, geometry, "")
        except routing.NoRoute as error:
            router._job_done.emit(self._key, None, str(error))
        except Exception as error:  # noqa: BLE001 - reported to the GUI
            message = str(error) or type(error).__name__
            router._job_done.emit(self._key, None, f"routing failed: {message}")


##
#  \brief Asynchronous route computation with a memory cache.
#
class Router(QtCore.QObject):
    ## Emitted with (key, geometry, error) when a route request ends. key is
    #  ((lat, lon), (lat, lon)); geometry is a tuple of (lat, lon), or None
    #  with an error message. A skipped request has neither.
    finished = Signal(object, object, str)
    # Internal: worker thread → GUI thread, (key, geometry, error).
    _job_done = Signal(object, object, str)

    ##
    #  \brief Create a router.
    #
    # @param cache          routing.OverpassCache of the downloaded cells
    # @param fetch          callable (cell) → Overpass JSON text; None
    #                       downloads from Overpass
    # @param parent         parent QObject
    #
    def __init__(self, cache, fetch=None, parent=None):
        super().__init__(parent)
        self.cache = cache
        self._fetch = fetch or routing.fetch_cell
        self._pool = QtCore.QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._lock = threading.Lock()
        self._wanted = set()
        self._pending = set()
        self._routes = {}
        self._job_done.connect(self._on_job_done)

    ##
    #  \brief Store the next downloads in another cache (project change).
    #
    # @param cache          new routing.OverpassCache
    #
    def set_cache(self, cache):
        with self._lock:
            self.cache = cache

    ##
    #  \brief Return a route already computed.
    #
    # @param a              start waypoint (lat, lon)
    # @param b              end waypoint (lat, lon)
    # @return               tuple of (lat, lon), or None
    #
    def cached_route(self, a, b):
        return self._routes.get((tuple(a), tuple(b)))

    ##
    #  \brief Declare the routes currently needed; queued requests for other
    #         routes are skipped.
    #
    # @param keys           iterable of (a, b)
    #
    def set_wanted(self, keys):
        with self._lock:
            self._wanted = {(tuple(a), tuple(b)) for a, b in keys}

    ##
    #  \brief Queue a route computation, unless already queued.
    #
    # @param a              start waypoint (lat, lon)
    # @param b              end waypoint (lat, lon)
    # @return               True when a computation was queued
    #
    def request(self, a, b):
        key = (tuple(a), tuple(b))
        with self._lock:
            if key in self._pending:
                return False
            self._pending.add(key)
            self._wanted.add(key)
        self._pool.start(_RouteJob(self, key))
        return True

    ##
    #  \brief Return the number of computations queued or running.
    #
    # @return               count
    #
    def pending_count(self):
        with self._lock:
            return len(self._pending)

    ##
    #  \brief Cancel queued computations and wait for the running one.
    #
    # @param timeout_ms     maximum wait, milliseconds
    #
    def shutdown(self, timeout_ms=3000):
        self.set_wanted(())
        self._pool.clear()
        self._pool.waitForDone(timeout_ms)

    ##
    #  \brief Tell whether a queued route is still needed (worker thread).
    #
    # @param key            (a, b)
    # @return               True when wanted
    #
    def _still_wanted(self, key):
        with self._lock:
            return key in self._wanted

    ##
    #  \brief Return the ways of a cell, downloading them when not cached
    #         (worker thread).
    #
    # @param cell           (row, column)
    # @return               decoded Overpass answer
    #
    def _load_cell(self, cell):
        with self._lock:
            cache = self.cache
        answer = cache.get(cell)
        if answer is None:
            text = self._fetch(cell)
            answer = json.loads(text)
            cache.put(cell, text)
        return answer

    ##
    #  \brief Handle the end of a job in the GUI thread.
    #
    # @param key            (a, b)
    # @param geometry       route, or None
    # @param error          error message; empty when computed or skipped
    #
    def _on_job_done(self, key, geometry, error):
        with self._lock:
            self._pending.discard(key)
        if geometry is not None:
            self._routes[key] = geometry
        self.finished.emit(key, geometry, error)


##
#  \brief Keeps the routed segments of a track up to date.
#
class RouteController(QtCore.QObject):
    ## Emitted with the number of segments waiting for their route.
    pending_changed = Signal(int)
    ## Emitted with a message when a route cannot be found.
    message = Signal(str)

    ##
    #  \brief Watch a track.
    #
    # @param track          hike.track.Track
    # @param router         Router computing the routes
    # @param parent         parent QObject
    #
    def __init__(self, track, router, parent=None):
        super().__init__(parent)
        self._track = track
        self._router = router
        self._filling = False
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.request_pending)
        router.finished.connect(self._on_route)
        track.subscribe(self._on_track_changed)
        self._on_track_changed()

    ##
    #  \brief Ask the router for every route still missing.
    #
    def request_pending(self):
        keys = self._track.pending_routes()
        self._router.set_wanted(keys)
        for a, b in keys:
            self._router.request(a, b)

    ##
    #  \brief Put the failed segments back in the queue.
    #
    # @return               number of segments retried
    #
    def retry_failed(self):
        return self._track.retry_failed()

    ##
    #  \brief Fill the pending segments known to the cache, and schedule
    #         the requests of the others.
    #
    def _on_track_changed(self):
        if self._filling:
            return
        self._filling = True
        try:
            for a, b in self._track.pending_routes():
                geometry = self._router.cached_route(a, b)
                if geometry is not None:
                    self._track.apply_route(a, b, geometry)
        finally:
            self._filling = False
        count = len(self._track.pending_routes())
        if count:
            self._timer.start()
        self.pending_changed.emit(count)

    ##
    #  \brief Apply a computed route, or mark its segments failed.
    #
    # @param key            (a, b)
    # @param geometry       route, or None
    # @param error          error message; empty for a skipped request
    #
    def _on_route(self, key, geometry, error):
        if geometry is None and not error:
            return
        a, b = key
        if self._track.apply_route(a, b, geometry) and error:
            self.message.emit(error)
