# Background routing tests: Router and RouteController with a fake
# Overpass download (no network).

import threading
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from hike.router import RouteController, Router  # noqa: E402
from hike.routing import OverpassCache  # noqa: E402
from hike.track import FAILED, OK, PENDING, ROUTED, Track  # noqa: E402

SAMPLE = Path(__file__).parent / "data" / "overpass_sample.json"
N1 = (45.0, 5.0)
N3 = (45.0, 5.004)
N4 = (45.002, 5.0)
N6 = (45.002, 5.004)
ROUTE_1_3 = (N1, N4, (45.002, 5.002), N6, N3)


##
#  \brief Fake Overpass download: the sample for its cell, nothing
#         elsewhere. Records the cells asked.
#
class FakeOverpass:
    ##
    #  \brief Create the fake service.
    #
    # @param fail           True makes every download raise an error
    #
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []
        self.gate = None

    ##
    #  \brief Download one cell (worker thread).
    #
    # @param cell           (row, column)
    # @return               JSON text
    #
    def __call__(self, cell):
        if self.gate is not None:
            self.gate.wait(5)
        self.calls.append(cell)
        if self.fail:
            raise OSError("offline")
        if cell == (900, 100):
            return SAMPLE.read_text(encoding="utf-8")
        return '{"elements": []}'


##
#  \brief Provide a router using the fake service and a temporary cache.
#
# @param qapp           QApplication fixture from pytest-qt
# @param tmp_path       pytest temporary directory
# @return               (Router, FakeOverpass)
#
@pytest.fixture
def router(qapp, tmp_path):
    service = FakeOverpass()
    instance = Router(OverpassCache(tmp_path / "overpass"), fetch=service)
    yield instance, service
    instance.shutdown()


##
#  \brief A route is computed in the background, cached in memory, and
#         its cells on disk.
#
# @param qtbot          pytest-qt helper
# @param router         router and fake service
# @param tmp_path       pytest temporary directory
#
def test_router_computes_route(qtbot, router, tmp_path):
    instance, service = router
    with qtbot.waitSignal(instance.finished, timeout=5000) as blocker:
        assert instance.request(N1, N3)
    key, geometry, error = blocker.args
    assert key == (N1, N3)
    assert geometry == ROUTE_1_3
    assert error == ""
    assert instance.cached_route(N1, N3) == ROUTE_1_3
    assert instance.pending_count() == 0
    assert (tmp_path / "overpass" / "900_100.json").is_file()

    asked = len(service.calls)
    with qtbot.waitSignal(instance.finished, timeout=5000):
        instance.request(N3, N1)
    assert len(service.calls) == asked


##
#  \brief No route and download failures are reported with a message.
#
# @param qtbot          pytest-qt helper
# @param router         router and fake service
#
def test_router_errors(qtbot, router):
    instance, service = router
    with qtbot.waitSignal(instance.finished, timeout=5000) as blocker:
        instance.request(N1, (45.01, 5.01))
    assert blocker.args[1] is None
    assert "no path" in blocker.args[2]

    service.fail = True
    with qtbot.waitSignal(instance.finished, timeout=5000) as blocker:
        instance.request((45.3, 5.3), (45.31, 5.31))
    assert blocker.args[1] is None
    assert "offline" in blocker.args[2]
    assert instance.cached_route((45.3, 5.3), (45.31, 5.31)) is None


##
#  \brief Queued requests no longer wanted are skipped.
#
# @param qtbot          pytest-qt helper
# @param router         router and fake service
#
def test_router_skips_unwanted(qtbot, router):
    instance, service = router
    service.gate = threading.Event()
    results = []
    instance.finished.connect(lambda key, geometry, error: results.append((key, error)))
    instance.request(N1, N3)
    instance.request(N3, N1)
    instance.set_wanted([(N1, N3)])
    service.gate.set()
    qtbot.waitUntil(lambda: len(results) == 2, timeout=5000)
    assert ((N3, N1), "") in results
    assert instance.cached_route(N3, N1) is None


##
#  \brief The controller routes the pending segments, reuses the cache at
#         once, and marks unroutable segments failed (F20, F22).
#
# @param qtbot          pytest-qt helper
# @param router         router and fake service
#
def test_controller(qtbot, router):
    instance, _ = router
    track = Track()
    controller = RouteController(track, instance)
    messages = []
    controller.message.connect(messages.append)
    track.default_mode = ROUTED
    track.append(N1)
    track.append(N3)
    assert track.segments()[0].status == PENDING
    qtbot.waitUntil(lambda: track.segments()[0].status == OK, timeout=5000)
    assert track.segments()[0].geometry == ROUTE_1_3

    track.move(1, (45.001, 5.004))
    assert track.segments()[0].status == PENDING
    track.move(1, N3)
    assert track.segments()[0].status == OK

    track.append((45.04, 5.04))
    qtbot.waitUntil(lambda: track.segments()[1].status == FAILED, timeout=5000)
    assert messages and "no path" in messages[-1]
    assert track.retry_failed() == 1
    qtbot.waitUntil(lambda: track.segments()[1].status == FAILED, timeout=5000)
