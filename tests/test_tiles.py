# Tile cache and asynchronous loader tests (no network).

import threading

import pytest

from hike.tiles import MAX_CONNECTIONS, TileCache, TileLoader

pytest.importorskip("pytestqt")


##
#  \brief A stored tile is read back; a missing one returns None.
#
# @param tmp_path       pytest temporary directory
#
def test_cache_round_trip(tmp_path):
    cache = TileCache(tmp_path)
    assert cache.get(3, 1, 2) is None
    cache.put(3, 1, 2, b"data")
    assert cache.get(3, 1, 2) == b"data"
    assert cache.path(3, 1, 2) == tmp_path / "3" / "1" / "2.png"


##
#  \brief No temporary file is left after a write.
#
# @param tmp_path       pytest temporary directory
#
def test_cache_leaves_no_partial_file(tmp_path):
    TileCache(tmp_path).put(1, 0, 0, b"data")
    assert [p.name for p in (tmp_path / "1" / "0").iterdir()] == ["0.png"]


##
#  \brief A requested tile is downloaded, cached and announced.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake server
# @param png_tile       data served by the fake server
#
def test_download_is_cached_and_announced(qtbot, tile_loader, png_tile):
    with qtbot.waitSignal(tile_loader.tile_ready, timeout=5000) as blocker:
        assert tile_loader.request(5, 10, 11)
    assert blocker.args == [5, 10, 11, png_tile]
    assert tile_loader.cached(5, 10, 11) == png_tile
    assert tile_loader.pending_count() == 0


##
#  \brief A tile already pending is not requested twice.
#
# @param qtbot          pytest-qt helper
# @param tile_loader    loader using the fake server
# @param tile_server    fake server recording calls
#
def test_duplicate_request_is_ignored(qtbot, tile_loader, tile_server):
    with qtbot.waitSignal(tile_loader.tile_ready, timeout=5000):
        assert tile_loader.request(1, 0, 0)
        assert not tile_loader.request(1, 0, 0)
    assert tile_server.calls == [(1, 0, 0)]


##
#  \brief The pool runs up to MAX_CONNECTIONS workers, kept alive when idle.
#
# @param tile_loader    loader using the fake server
# @param tile_server    fake tile server
# @param tmp_path       pytest temporary directory
#
def test_pool_size_and_idle_workers(tile_loader, tile_server, tmp_path):
    assert MAX_CONNECTIONS == 6
    assert tile_loader._pool.maxThreadCount() == MAX_CONNECTIONS
    assert tile_loader._pool.expiryTimeout() < 0
    small = TileLoader(TileCache(tmp_path), fetch=tile_server, max_workers=0)
    big = TileLoader(TileCache(tmp_path), fetch=tile_server, max_workers=50)
    assert small._pool.maxThreadCount() == 1
    assert big._pool.maxThreadCount() == MAX_CONNECTIONS
    small.shutdown()
    big.shutdown()


##
#  \brief A failed tile is reported once and not requested again.
#
# @param qtbot          pytest-qt helper
# @param tile_server    fake server, switched to failure mode
# @param tmp_path       pytest temporary directory
#
def test_failure_is_reported_once(qtbot, tile_server, tmp_path):
    tile_server.fail = True
    loader = TileLoader(TileCache(tmp_path), fetch=tile_server)
    with qtbot.waitSignal(loader.tile_failed, timeout=5000) as blocker:
        loader.request(2, 1, 1)
    assert blocker.args[:3] == [2, 1, 1]
    assert "offline" in blocker.args[3]
    assert not loader.request(2, 1, 1)
    loader.shutdown()


##
#  \brief Fake server holding its first download until released.
#
#       With a single worker, the first tile blocks the loader while the
#       test fills the queue; the calls then show the download order.
#
class BlockingServer:
    ##
    #  \brief Create the server.
    #
    # @param data           PNG data returned for every tile
    #
    def __init__(self, data):
        self.data = data
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()

    ##
    #  \brief Serve one tile (worker thread); the first one waits.
    #
    # @param zoom           zoom level
    # @param x              tile column
    # @param y              tile row
    # @return               PNG data
    #
    def __call__(self, zoom, x, y):
        self.calls.append((zoom, x, y))
        if len(self.calls) == 1:
            self.started.set()
            self.release.wait(5)
        return self.data


##
#  \brief Provide a one-worker loader whose first download blocks.
#
#       The first tile (1, 0, 0) is requested and running when the test
#       starts.
#
# @param png_tile       PNG data
# @param tmp_path       pytest temporary directory
# @return               (TileLoader, BlockingServer), shut down after the test
#
@pytest.fixture
def blocked_loader(png_tile, tmp_path):
    server = BlockingServer(png_tile)
    loader = TileLoader(TileCache(tmp_path), fetch=server, max_workers=1)
    loader.set_wanted([(1, 0, 0)])
    loader.request(1, 0, 0)
    assert server.started.wait(5)
    yield loader, server
    server.release.set()
    loader.shutdown()


##
#  \brief Release the blocked download and wait for the queue to empty.
#
# @param qtbot          pytest-qt helper
# @param loader         TileLoader
# @param server         BlockingServer
#
def release_and_wait(qtbot, loader, server):
    server.release.set()
    qtbot.waitUntil(lambda: loader.pending_count() == 0, timeout=5000)


##
#  \brief The newest wave goes first; a wave keeps its request order.
#
# @param qtbot          pytest-qt helper
# @param blocked_loader loader blocked on its first tile, and its server
#
def test_newest_requests_go_first(qtbot, blocked_loader):
    loader, server = blocked_loader
    old = [(2, 0, 0), (2, 0, 1)]
    new = [(2, 1, 1), (2, 1, 0)]
    loader.set_wanted(old)
    for key in old:
        assert loader.request(*key)
    loader.set_wanted(old + new)
    for key in new:
        assert loader.request(*key)
    release_and_wait(qtbot, loader, server)
    assert server.calls == [(1, 0, 0)] + new + old


##
#  \brief A queued tile requested again moves to the newest wave.
#
# @param qtbot          pytest-qt helper
# @param blocked_loader loader blocked on its first tile, and its server
#
def test_request_again_moves_to_newest_wave(qtbot, blocked_loader):
    loader, server = blocked_loader
    loader.set_wanted([(2, 0, 0), (2, 0, 1)])
    assert loader.request(2, 0, 0)
    assert loader.request(2, 0, 1)
    loader.set_wanted([(2, 0, 0), (2, 0, 1), (2, 1, 1)])
    assert loader.request(2, 1, 1)
    assert not loader.request(2, 0, 0)
    release_and_wait(qtbot, loader, server)
    assert server.calls == [(1, 0, 0), (2, 1, 1), (2, 0, 0), (2, 0, 1)]


##
#  \brief A queued tile that left the view is not downloaded.
#
# @param qtbot          pytest-qt helper
# @param blocked_loader loader blocked on its first tile, and its server
#
def test_unwanted_tile_is_skipped(qtbot, blocked_loader):
    loader, server = blocked_loader
    assert loader.request(4, 0, 0)
    loader.set_wanted(())
    release_and_wait(qtbot, loader, server)
    assert server.calls == [(1, 0, 0)]
    assert loader.cached(4, 0, 0) is None
