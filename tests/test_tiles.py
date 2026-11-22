# Tile cache and asynchronous loader tests (no network).

import pytest

from hike.tiles import TileCache, TileLoader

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
#  \brief A queued tile that left the view is not downloaded.
#
# @param tile_server    fake server recording calls
# @param tmp_path       pytest temporary directory
# @param qtbot          pytest-qt helper
#
def test_unwanted_tile_is_skipped(tile_server, tmp_path, qtbot):
    loader = TileLoader(TileCache(tmp_path), fetch=tile_server, max_workers=1)
    loader.set_wanted(())
    # Bypass request() so the tile is queued without being marked wanted.
    loader._pending.add((4, 0, 0))
    from hike.tiles import _TileJob

    loader._pool.start(_TileJob(loader, (4, 0, 0)))
    qtbot.waitUntil(lambda: loader.pending_count() == 0, timeout=5000)
    assert tile_server.calls == []
    loader.shutdown()
