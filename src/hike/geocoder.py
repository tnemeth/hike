# Place search through the Nominatim geocoding service.
#
# Nominatim usage policy: explicit User-Agent, at most one request per
# second, no search-as-you-type. Searches run only on explicit request.

import threading
import time
from dataclasses import dataclass

from hike.jobs import JobReporter
from hike.net import http_get
from hike.qt import QtCore, Signal

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
MIN_INTERVAL = 1.0
DEFAULT_LIMIT = 10

_rate_lock = threading.Lock()
_last_request = 0.0


##
#  \brief Place found by a search.
#
#       bounds is (south, west, north, east) in degrees, or None.
#
@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float
    bounds: tuple = None


##
#  \brief Convert a Nominatim JSON answer into places.
#
#       Malformed entries are skipped.
#
# @param results        decoded JSON list returned by /search?format=json
# @return               list of Place, in the service order
#
def parse_results(results):
    places = []
    for entry in results or []:
        try:
            bounds = None
            box = entry.get("boundingbox")
            if box and len(box) == 4:
                south, north, west, east = (float(value) for value in box)
                bounds = (south, west, north, east)
            places.append(
                Place(
                    name=str(entry.get("display_name", "")),
                    lat=float(entry["lat"]),
                    lon=float(entry["lon"]),
                    bounds=bounds,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return places


##
#  \brief Wait so that two requests are at least MIN_INTERVAL apart.
#
#       A module-wide lock serialises callers, so the limit holds across
#       threads. The time of this request is recorded after the wait.
#
# @param min_interval   minimum delay between requests, seconds (>= 0)
#
def _respect_rate_limit(min_interval):
    global _last_request
    with _rate_lock:
        wait = _last_request + min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()


##
#  \brief Search places by name (blocking call).
#
#       Waits for the rate limit, then queries Nominatim. The limit is clamped
#       to [1, 40]. Network and HTTP errors propagate as requests exceptions.
#
# @param query          free-form text, e.g. "Mont Aiguille"
# @param session        requests-like session; None uses the thread session
# @param limit          maximum number of results, [1, 40]
# @param min_interval   minimum delay since the previous request, seconds
# @return               list of Place, possibly empty
#
def search_places(query, session=None, limit=DEFAULT_LIMIT, min_interval=MIN_INTERVAL):
    _respect_rate_limit(min_interval)
    params = {"q": query, "format": "json", "limit": max(1, min(40, limit))}
    response = http_get(NOMINATIM_URL, params=params, session=session)
    return parse_results(response.json())


##
#  \brief Background job running one search.
#
#       It runs in the PlaceSearch thread pool and reports back through the
#       owner's JobReporter, never by touching the GUI directly.
#
class _SearchJob(QtCore.QRunnable):
    ##
    #  \brief Prepare the job.
    #
    #       Only stores the owner and the query; the search starts in run().
    #
    # @param owner          PlaceSearch receiving the result
    # @param query          text searched
    #
    def __init__(self, owner, query):
        super().__init__()
        self._owner = owner
        self._reporter = owner._reporter
        self._query = query

    ##
    #  \brief Run the search and report the result to the GUI thread.
    #
    #       Runs in a worker thread. Any exception is caught and sent as an
    #       error message, or as the exception type name when the message is empty.
    #
    def run(self):
        done = self._reporter.done
        try:
            places = self._owner._search(self._query)
        except Exception as error:  # noqa: BLE001 - reported to the GUI
            done.emit(self._query, [], str(error) or type(error).__name__)
            return
        done.emit(self._query, places, "")


##
#  \brief Asynchronous place search for the GUI.
#
#       Searches run one at a time in a private thread pool. Results come back
#       in the GUI thread through the finished and failed signals.
#
class PlaceSearch(QtCore.QObject):
    ## Emitted with (query, list of Place) when a search succeeds.
    finished = Signal(str, object)
    ## Emitted with (query, message) when a search fails.
    failed = Signal(str, str)

    ##
    #  \brief Create the search service.
    #
    #       The thread pool is limited to one thread, so queued searches run in
    #       order. Tests can pass a fake search callable.
    #
    # @param search         callable (query) → list of Place; None queries
    #                       Nominatim
    # @param parent         parent QObject
    #
    def __init__(self, search=None, parent=None):
        super().__init__(parent)
        self._search = search or search_places
        self._pool = QtCore.QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._reporter = JobReporter()
        self._reporter.done.connect(self._on_job_done)

    ##
    #  \brief Start a search in the background.
    #
    #       The query is stripped first. The result arrives later through the
    #       finished or failed signal.
    #
    # @param query          text searched; blank text is ignored
    # @return               True when a search was started
    #
    def search(self, query):
        query = query.strip()
        if not query:
            return False
        self._pool.start(_SearchJob(self, query))
        return True

    ##
    #  \brief Wait for a running search to end.
    #
    #       Queued searches that have not started are dropped. A running one is
    #       not interrupted; the wait gives up after the timeout.
    #
    # @param timeout_ms     maximum wait, milliseconds
    #
    def shutdown(self, timeout_ms=3000):
        self._pool.clear()
        self._pool.waitForDone(timeout_ms)

    ##
    #  \brief Dispatch a search result in the GUI thread.
    #
    #       Emits failed when an error message is present, finished otherwise.
    #
    # @param query          text searched
    # @param places         list of Place
    # @param error          error message; empty on success
    #
    def _on_job_done(self, query, places, error):
        if error:
            self.failed.emit(query, error)
        else:
            self.finished.emit(query, places)
