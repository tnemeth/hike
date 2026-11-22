# Place search tests (no network).

import pytest

from hike import geocoder
from hike.geocoder import Place, parse_results, search_places

SAMPLE = [
    {
        "display_name": "Mont Aiguille, Isère, France",
        "lat": "44.8417",
        "lon": "5.5536",
        "boundingbox": ["44.83", "44.85", "5.54", "5.57"],
    },
    {"display_name": "No bounding box", "lat": "1.5", "lon": "2.5"},
    {"display_name": "Broken entry", "lat": "north"},
]


##
#  \brief Fake requests session returning a fixed JSON answer.
#
class FakeSession:
    ##
    #  \brief Create the session.
    #
    # @param payload        JSON value returned by the response
    #
    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    ##
    #  \brief Record a GET request and return a fake response.
    #
    # @param url            requested URL
    # @param params         query parameters
    # @param timeout        request timeout, ignored
    # @return               FakeResponse
    #
    def get(self, url, params=None, timeout=None):
        self.requests.append((url, params))
        return FakeResponse(self.payload)


##
#  \brief Fake requests response.
#
class FakeResponse:
    ##
    #  \brief Create the response.
    #
    # @param payload        JSON value returned by json()
    #
    def __init__(self, payload):
        self._payload = payload

    ##
    #  \brief Accept the response as successful.
    #
    def raise_for_status(self):
        pass

    ##
    #  \brief Return the decoded JSON payload.
    #
    # @return               JSON value
    #
    def json(self):
        return self._payload


##
#  \brief Valid entries are converted; broken ones are skipped.
#
def test_parse_results():
    places = parse_results(SAMPLE)
    assert places == [
        Place("Mont Aiguille, Isère, France", 44.8417, 5.5536, (44.83, 5.54, 44.85, 5.57)),
        Place("No bounding box", 1.5, 2.5, None),
    ]


##
#  \brief An empty or missing answer gives no place.
#
def test_parse_empty():
    assert parse_results([]) == []
    assert parse_results(None) == []


##
#  \brief search_places() queries Nominatim with JSON format and a limit.
#
def test_search_places_request():
    session = FakeSession(SAMPLE)
    places = search_places("Mont Aiguille", session=session, limit=5, min_interval=0)
    assert len(places) == 2
    url, params = session.requests[0]
    assert url == geocoder.NOMINATIM_URL
    assert params == {"q": "Mont Aiguille", "format": "json", "limit": 5}


##
#  \brief Two searches are spaced by the minimum interval.
#
# @param monkeypatch    pytest monkeypatch fixture
#
def test_rate_limit(monkeypatch):
    clock = [100.0]
    sleeps = []
    monkeypatch.setattr(geocoder.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(geocoder.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(geocoder, "_last_request", 0.0)
    session = FakeSession([])
    search_places("a", session=session)
    clock[0] += 0.25
    search_places("b", session=session)
    assert sleeps == [pytest.approx(0.75)]


##
#  \brief PlaceSearch runs the search in the background and reports it.
#
# @param qtbot          pytest-qt helper
#
def test_place_search_signal(qtbot):
    pytest.importorskip("pytestqt")
    search = geocoder.PlaceSearch(search=lambda query: parse_results(SAMPLE))
    with qtbot.waitSignal(search.finished, timeout=5000) as blocker:
        assert search.search("  Mont Aiguille ")
    assert blocker.args[0] == "Mont Aiguille"
    assert len(blocker.args[1]) == 2
    assert not search.search("   ")
    search.shutdown()


##
#  \brief A failing search is reported through the failed signal.
#
# @param qtbot          pytest-qt helper
#
def test_place_search_failure(qtbot):
    pytest.importorskip("pytestqt")

    ##
    #  \brief Search function that always fails.
    #
    # @param query          ignored
    #
    def broken(query):
        raise OSError("no network")

    search = geocoder.PlaceSearch(search=broken)
    with qtbot.waitSignal(search.failed, timeout=5000) as blocker:
        search.search("x")
    assert blocker.args == ["x", "no network"]
    search.shutdown()
