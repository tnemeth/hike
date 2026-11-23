# Routing tests on a frozen OSM sample: cells, way filtering, graph,
# snapping, shortest path, Overpass cache and download (no Qt, no network).
#
# Sample (tests/data/overpass_sample.json), north up:
#
#     4 ---path--- 5 ---path--- 6          7 --path-- 8   (island)
#     |            :            |
#   track     service,       footway
#     |       foot=no           |
#     1 ---primary--- 2 ---primary--- 3
#
# The primary road and the service road are not walkable, and the private
# road 6-7 neither: from 1 to 3, the route goes round by 4, 5 and 6.

import json
from pathlib import Path

import pytest
import requests

from hike import routing
from hike.routing import NoRoute, OverpassCache, OverpassError, fetch_cell
from hike.track import distance_metres

SAMPLE = Path(__file__).parent / "data" / "overpass_sample.json"
N1 = (45.0, 5.0)
N3 = (45.0, 5.004)
N4 = (45.002, 5.0)
N5 = (45.002, 5.002)
N6 = (45.002, 5.004)
N7 = (45.01, 5.01)


##
#  \brief Provide the decoded sample.
#
# @return               Overpass answer (dict)
#
@pytest.fixture
def sample():
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


##
#  \brief Provide the graph of the sample.
#
# @param sample         decoded sample
# @return               networkx.Graph
#
@pytest.fixture
def graph(sample):
    return routing.build_graph([sample])


##
#  \brief Cells are fixed squares of CELL_SIZE degrees.
#
def test_cells():
    assert routing.cell_of(45.01, 5.01) == (900, 100)
    assert routing.cell_of(-0.01, -0.01) == (-1, -1)
    assert routing.cell_bounds((900, 100)) == (45.0, 5.0, 45.05, 5.05)


##
#  \brief Close waypoints need few cells, with a margin; distant ones are
#         refused.
#
def test_cells_for():
    cells = routing.cells_for((45.02, 5.02), (45.03, 5.03))
    assert (900, 100) in cells
    assert len(cells) <= 4
    border = routing.cells_for((45.001, 5.025), (45.002, 5.026))
    assert (899, 100) in border
    with pytest.raises(NoRoute, match="too far"):
        routing.cells_for((45.0, 5.0), (46.0, 6.0))


##
#  \brief The query asks the walkable highways of the cell, with their
#         nodes.
#
def test_overpass_query():
    query = routing.overpass_query((45.0, 5.0, 45.05, 5.05))
    assert query.startswith("[out:json]")
    assert "(45.000000,5.000000,45.050000,5.050000)" in query
    assert '"highway"!~"^(motorway|trunk|primary)(_link)?$"' in query
    assert ">;" in query and query.endswith("out body qt;")


##
#  \brief Major roads, ways forbidden on foot and private ways are not
#         walkable.
#
def test_is_walkable():
    assert routing.is_walkable({"highway": "path"})
    assert routing.is_walkable({"highway": "secondary"})
    assert routing.is_walkable({"highway": "residential", "access": "private", "foot": "yes"})
    assert not routing.is_walkable({})
    assert not routing.is_walkable({"highway": "primary"})
    assert not routing.is_walkable({"highway": "trunk_link"})
    assert not routing.is_walkable({"highway": "motorway"})
    assert not routing.is_walkable({"highway": "construction"})
    assert not routing.is_walkable({"highway": "path", "foot": "no"})
    assert not routing.is_walkable({"highway": "track", "access": "no"})


##
#  \brief The graph keeps the walkable ways only, weighted by length.
#
# @param graph          graph of the sample
#
def test_build_graph(graph):
    assert set(graph.nodes) == {1, 3, 4, 5, 6, 7, 8}
    assert graph.number_of_edges() == 5
    assert graph.nodes[5]["pos"] == N5
    assert graph.edges[1, 4]["length"] == pytest.approx(222.4, abs=0.5)


##
#  \brief The route goes round the forbidden roads, and keeps the
#         waypoints at both ends (F20, F21).
#
# @param graph          graph of the sample
#
def test_route(graph):
    assert routing.route(graph, N1, N3) == (N1, N4, N5, N6, N3)
    start = (45.0001, 5.0)
    assert routing.route(graph, start, N3) == (start, N4, N5, N6, N3)
    assert routing.route(graph, N4, N4) == (N4, N4)
    # The temporary nodes are removed.
    assert set(graph.nodes) == {1, 3, 4, 5, 6, 7, 8}


##
#  \brief A waypoint between two nodes snaps onto the way itself, not onto
#         the nearest node (F21, D17).
#
# @param graph          graph of the sample
#
def test_route_snaps_onto_way(graph):
    near = (45.0021, 5.0009)
    geometry = routing.route(graph, near, N3)
    assert geometry[0] == near
    assert geometry[1] == pytest.approx((45.002, 5.0009))
    assert geometry[2:] == (N5, N6, N3)


##
#  \brief A waypoint inserted on a route splits it without going back and
#         forth: both halves put end to end give the whole route.
#
# @param graph          graph of the sample
#
def test_route_through_inserted_waypoint(graph):
    whole = routing.route(graph, N1, N3)
    inserted = (45.002, 5.003)
    first = routing.route(graph, N1, inserted)
    second = routing.route(graph, inserted, N3)
    assert first == (N1, N4, N5, inserted)
    assert second == (inserted, N6, N3)
    assert length(first) + length(second) == pytest.approx(length(whole))


##
#  \brief Return the length of a geometry.
#
# @param geometry       sequence of (lat, lon)
# @return               length, metres
#
def length(geometry):
    return sum(distance_metres(a, b) for a, b in zip(geometry, geometry[1:], strict=False))


##
#  \brief Second sample, north up, built in code:
#
#           23           25
#           |  path      |  path, ends 50 m from the road
#           22           24
#     20 ------- road ------- 21
#
#       Way B (22-23) ends 11 m from the road: it is bridged to it. Way C
#       (24-25) ends 50 m from it: it stays apart. The road nodes are
#       630 m apart.
#
# @return               decoded Overpass answer (dict)
#
def gap_sample():
    nodes = {
        20: (45.02, 5.0),
        21: (45.02, 5.008),
        22: (45.0201, 5.004),
        23: (45.022, 5.004),
        24: (45.02045, 5.006),
        25: (45.022, 5.006),
    }
    ways = {30: [20, 21], 31: [22, 23], 32: [24, 25]}
    elements = [
        {"type": "node", "id": node, "lat": lat, "lon": lon} for node, (lat, lon) in nodes.items()
    ]
    elements += [
        {"type": "way", "id": way, "nodes": ids, "tags": {"highway": "path"}}
        for way, ids in ways.items()
    ]
    return {"elements": elements}


##
#  \brief A path end close to another way is bridged to it, with a
#         penalty; a farther one is not (D17).
#
def test_bridge_gaps():
    graph = routing.build_graph([gap_sample()])
    gaps = [(u, v) for u, v, gap in graph.edges(data="gap") if gap]
    assert len(gaps) == 1
    u, v = gaps[0]
    assert 22 in (u, v)
    split = v if u == 22 else u
    assert split < 0
    assert graph.nodes[split]["pos"] == pytest.approx((45.02, 5.004))
    assert graph.edges[u, v]["length"] == pytest.approx(
        routing.GAP_PENALTY * distance_metres((45.0201, 5.004), (45.02, 5.004))
    )
    assert not graph.has_edge(20, 21)

    geometry = routing.route(graph, (45.022, 5.004), (45.02, 5.0))
    assert geometry == ((45.022, 5.004), (45.0201, 5.004), graph.nodes[split]["pos"], (45.02, 5.0))
    with pytest.raises(NoRoute, match="joins"):
        routing.route(graph, (45.022, 5.006), (45.02, 5.0))


##
#  \brief Waypoints near a way with distant nodes, both on the same edge,
#         follow the way without reaching its nodes.
#
def test_route_on_one_long_edge():
    graph = routing.build_graph([gap_sample()])
    a, b = (45.02001, 5.0005), (45.02001, 5.0015)
    geometry = routing.route(graph, a, b)
    assert geometry[0] == a and geometry[-1] == b
    assert len(geometry) == 4
    assert geometry[1] == pytest.approx((45.02, 5.0005))
    assert geometry[2] == pytest.approx((45.02, 5.0015))


##
#  \brief Waypoints far from the ways, or not connected, have no route.
#
# @param graph          graph of the sample
#
def test_no_route(graph):
    with pytest.raises(NoRoute, match="start"):
        routing.route(graph, (45.02, 5.02), N3)
    with pytest.raises(NoRoute, match="end"):
        routing.route(graph, N1, (45.02, 5.02))
    with pytest.raises(NoRoute, match="joins"):
        routing.route(graph, N1, N7)
    with pytest.raises(NoRoute):
        routing.route(routing.build_graph([]), N1, N3)


##
#  \brief compute_route() loads the cells around the waypoints.
#
# @param sample         decoded sample
#
def test_compute_route(sample):
    loaded = []

    def load_cell(cell):
        loaded.append(cell)
        return sample if cell == (900, 100) else {"elements": []}

    assert routing.compute_route(N1, N3, load_cell) == (N1, N4, N5, N6, N3)
    assert (900, 100) in loaded


##
#  \brief The disk cache stores the answers per cell and ignores broken
#         files.
#
# @param tmp_path       pytest temporary directory
#
def test_overpass_cache(tmp_path):
    cache = OverpassCache(tmp_path / "overpass")
    assert cache.get((900, 100)) is None
    cache.put((900, 100), SAMPLE.read_text(encoding="utf-8"))
    assert cache.path((900, 100)).name == "900_100.json"
    assert len(cache.get((900, 100))["elements"]) == 15
    cache.path((1, 2)).write_text("{broken", encoding="utf-8")
    assert cache.get((1, 2)) is None


##
#  \brief Fake HTTP session returning a fixed answer.
#
class FakeSession:
    ##
    #  \brief Create the session.
    #
    # @param status         HTTP status code returned
    # @param text           body returned
    #
    def __init__(self, status=200, text="{}"):
        self.status = status
        self.text = text
        self.calls = []

    ##
    #  \brief Answer a GET request.
    #
    # @param url            requested URL
    # @param params         query parameters
    # @param timeout        (connect, read) timeouts
    # @return               requests.Response
    #
    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        response = requests.Response()
        response.status_code = self.status
        response._content = self.text.encode("utf-8")
        response.url = url
        return response


##
#  \brief fetch_cell() sends the query of the cell and returns the JSON
#         text; busy servers and invalid answers raise OverpassError.
#
def test_fetch_cell():
    session = FakeSession(text=SAMPLE.read_text(encoding="utf-8"))
    text = fetch_cell((900, 100), session=session, min_interval=0)
    assert json.loads(text)["elements"]
    url, params, timeout = session.calls[0]
    assert url == routing.OVERPASS_URL
    assert "45.000000,5.000000,45.050000,5.050000" in params["data"]
    assert timeout[1] == routing.OVERPASS_TIMEOUT

    with pytest.raises(OverpassError, match="busy"):
        fetch_cell((900, 100), session=FakeSession(status=429), min_interval=0)
    with pytest.raises(requests.HTTPError):
        fetch_cell((900, 100), session=FakeSession(status=400), min_interval=0)
    with pytest.raises(OverpassError, match="invalid"):
        fetch_cell((900, 100), session=FakeSession(text="<html>"), min_interval=0)
