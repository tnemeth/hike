# Elevation profile controller tests: ProfileController with a fake
# elevation tile server (no network).

import pytest

pytest.importorskip("pytestqt")

from conftest import FakeTileServer, terrarium_elevation  # noqa: E402
from hike import profiler  # noqa: E402
from hike.profiler import EMPTY, FAILED, LOADING, READY, ProfileController  # noqa: E402
from hike.tiles import TileCache, TileLoader  # noqa: E402
from hike.track import Track  # noqa: E402

START = (45.0, 5.0)
END = (45.01, 5.01)
FURTHER = (45.02, 5.02)
FAR_AWAY = (-30.0, 140.0)


##
#  \brief Build a track from waypoints.
#
# @param points         waypoints, (lat, lon)
# @return               hike.track.Track
#
def make_track(*points):
    track = Track()
    for point in points:
        track.append(point)
    return track


##
#  \brief Wait until the controller reaches a state.
#
# @param qtbot          pytest-qt fixture
# @param controller     ProfileController
# @param state          expected state
#
def wait_state(qtbot, controller, state):
    qtbot.waitUntil(lambda: controller.state == state, timeout=5000)


##
#  \brief A Terrarium PNG decodes to one elevation per pixel.
#
# @param terrarium_tile Terrarium PNG test tile
#
def test_decode_tile_reads_terrarium_pixels(terrarium_tile):
    grid = profiler.decode_tile(terrarium_tile)
    assert grid.shape == (256, 256)
    assert grid[0, 10] == pytest.approx(terrarium_elevation(10))
    assert grid[200, 255] == pytest.approx(terrarium_elevation(255))


##
#  \brief Data that is not an image decodes to None.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_decode_tile_rejects_other_data(qapp):
    assert profiler.decode_tile(b"not an image") is None


##
#  \brief An empty track has no profile and downloads nothing.
#
# @param qapp           QApplication fixture from pytest-qt
# @param elevation_loader loader of the fake elevation tiles
# @param elevation_server fake elevation tile server
#
def test_empty_track_has_no_profile(qapp, elevation_loader, elevation_server):
    controller = ProfileController(Track(), elevation_loader)
    assert controller.state == EMPTY
    assert controller.profile is None
    assert elevation_server.calls == []


##
#  \brief A single waypoint has no profile and downloads nothing.
#
# @param qapp           QApplication fixture from pytest-qt
# @param elevation_loader loader of the fake elevation tiles
# @param elevation_server fake elevation tile server
#
def test_single_waypoint_has_no_profile(qapp, elevation_loader, elevation_server):
    controller = ProfileController(make_track(START), elevation_loader)
    assert controller.state == EMPTY
    assert controller.profile is None
    assert elevation_server.calls == []


##
#  \brief The profile is built once the tiles are downloaded into the cache.
#
# @param qtbot          pytest-qt helper
# @param elevation_loader loader of the fake elevation tiles
# @param elevation_server fake elevation tile server
# @param tmp_path       pytest temporary directory
#
def test_profile_ready_after_download(qtbot, elevation_loader, elevation_server, tmp_path):
    controller = ProfileController(make_track(START, END), elevation_loader)
    with qtbot.waitSignal(controller.profile_changed, timeout=5000) as blocker:
        pass
    profile = blocker.args[0]
    assert controller.state == READY
    assert controller.profile is profile
    assert profile.length > 1000
    assert terrarium_elevation(0) <= profile.minimum <= profile.maximum
    assert profile.maximum <= terrarium_elevation(255)
    assert elevation_server.calls
    assert list((tmp_path / "elevation").rglob("*.png"))


##
#  \brief The state goes through LOADING before READY.
#
# @param qtbot          pytest-qt helper
# @param elevation_loader loader of the fake elevation tiles
#
def test_loading_state_while_downloading(qtbot, elevation_loader):
    controller = ProfileController(make_track(START, END), elevation_loader)
    states = []
    controller.state_changed.connect(states.append)
    wait_state(qtbot, controller, READY)
    assert states == [LOADING, READY]


##
#  \brief Offline, the profile is unavailable and the error is reported.
#
# @param qtbot          pytest-qt helper
# @param terrarium_tile Terrarium PNG test tile
# @param tmp_path       pytest temporary directory
#
def test_offline_profile_fails_with_message(qtbot, terrarium_tile, tmp_path):
    server = FakeTileServer(terrarium_tile, fail=True)
    loader = TileLoader(TileCache(tmp_path / "elevation"), fetch=server)
    try:
        controller = ProfileController(make_track(START, END), loader)
        with qtbot.waitSignal(controller.message, timeout=5000) as blocker:
            pass
        assert "offline" in blocker.args[0]
        assert controller.state == FAILED
        assert controller.profile is None
    finally:
        loader.shutdown()


##
#  \brief A track change gives a new profile.
#
# @param qtbot          pytest-qt helper
# @param elevation_loader loader of the fake elevation tiles
#
def test_profile_follows_track_changes(qtbot, elevation_loader):
    track = make_track(START, END)
    controller = ProfileController(track, elevation_loader)
    wait_state(qtbot, controller, READY)
    before = controller.profile
    track.append(FURTHER)
    qtbot.waitUntil(
        lambda: controller.profile is not before and controller.state == READY, timeout=5000
    )
    assert controller.profile.length > before.length
    assert len(controller.profile.waypoints) == 3


##
#  \brief Clearing the track drops the profile without delay.
#
# @param qtbot          pytest-qt helper
# @param elevation_loader loader of the fake elevation tiles
#
def test_cleared_track_empties_profile_at_once(qtbot, elevation_loader):
    track = make_track(START, END)
    controller = ProfileController(track, elevation_loader)
    wait_state(qtbot, controller, READY)
    track.clear()
    assert controller.state == EMPTY
    assert controller.profile is None


##
#  \brief Tiles already in the disk cache are not downloaded again.
#
# @param qtbot          pytest-qt helper
# @param elevation_loader loader of the fake elevation tiles
# @param terrarium_tile Terrarium PNG test tile
# @param tmp_path       pytest temporary directory
#
def test_cached_tiles_are_not_downloaded_again(qtbot, elevation_loader, terrarium_tile, tmp_path):
    first = ProfileController(make_track(START, END), elevation_loader)
    wait_state(qtbot, first, READY)
    server = FakeTileServer(terrarium_tile)
    loader = TileLoader(TileCache(tmp_path / "elevation"), fetch=server)
    try:
        second = ProfileController(make_track(START, END), loader)
        wait_state(qtbot, second, READY)
        assert server.calls == []
        assert second.profile.climb == pytest.approx(first.profile.climb)
    finally:
        loader.shutdown()


##
#  \brief Export elevations come from known tiles only, without download.
#
# @param qtbot          pytest-qt helper
# @param elevation_loader loader of the fake elevation tiles
# @param elevation_server fake elevation tile server
#
def test_elevations_use_known_tiles_only(qtbot, elevation_loader, elevation_server):
    controller = ProfileController(make_track(START, END), elevation_loader)
    wait_state(qtbot, controller, READY)
    calls = len(elevation_server.calls)
    values = controller.elevations([START, END])
    assert len(values) == 2
    assert all(terrarium_elevation(0) <= value <= terrarium_elevation(255) for value in values)
    assert controller.elevations([FAR_AWAY]) is None
    assert len(elevation_server.calls) == calls


##
#  \brief A new cache lets failed tiles be downloaded again.
#
# @param qtbot          pytest-qt helper
# @param terrarium_tile Terrarium PNG test tile
# @param tmp_path       pytest temporary directory
#
def test_set_cache_retries_failed_tiles(qtbot, terrarium_tile, tmp_path):
    server = FakeTileServer(terrarium_tile, fail=True)
    loader = TileLoader(TileCache(tmp_path / "first"), fetch=server)
    try:
        controller = ProfileController(make_track(START, END), loader)
        wait_state(qtbot, controller, FAILED)
        # The profile fails with the first failed tile; let the others fail too.
        qtbot.waitUntil(lambda: loader.pending_count() == 0, timeout=5000)
        server.fail = False
        controller.set_cache(TileCache(tmp_path / "second"))
        wait_state(qtbot, controller, READY)
        assert list((tmp_path / "second").rglob("*.png"))
    finally:
        loader.shutdown()
