# Routing along OSM ways (requirements F20 to F24, decisions D1 and D8).
#
# The map is cut into fixed cells of CELL_SIZE degrees. The ways of a cell
# are downloaded once from the Overpass API and cached on disk. A route
# between two waypoints loads the cells around them, builds a local graph
# of the walkable ways and searches the shortest path (networkx).
#
# This module does not use Qt, so it can be tested without a display (N7).

import json
import math
import re
import threading
import time
from collections import defaultdict, namedtuple
from pathlib import Path

import networkx as nx
import requests

from hike.net import http_get
from hike.track import distance_metres

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Cell size, degrees: about 5.5 km × 4 km at mid latitudes.
CELL_SIZE = 0.05
# Maximum number of cells loaded for one segment.
MAX_CELLS = 16
# Margin around the two waypoints: at least MIN_MARGIN metres, or
# MARGIN_RATIO of their distance.
MIN_MARGIN = 1000.0
MARGIN_RATIO = 0.3
# Maximum distance between a waypoint and the way it snaps to, metres.
SNAP_DISTANCE = 200.0
# A path end closer than GAP_DISTANCE metres to another way is joined to it
# by a straight bridge, GAP_PENALTY times longer for the shortest path (D17).
GAP_DISTANCE = 30.0
GAP_PENALTY = 3.0
# Side of the squares of the edge index, degrees (about 200 m × 150 m).
INDEX_STEP = 0.002
# Points closer than this are merged in a route, metres.
SAME_POINT = 0.01
# Temporary nodes of route(), at the snapped points; OSM ids are numbers.
_START = "start"
_END = "end"
# Overpass usage: one request at a time, at least MIN_INTERVAL seconds apart.
MIN_INTERVAL = 1.0
OVERPASS_TIMEOUT = 60
METRES_PER_DEGREE = 111320.0

# Ways never used: major roads (D1, choice of 23/11/2026) and ways that do
# not exist on the ground.
EXCLUDED_HIGHWAY = re.compile(r"^(motorway|trunk|primary)(_link)?$")
NOT_WAYS = {"construction", "proposed", "abandoned", "razed", "raceway", "bus_guideway"}
FOOT_ALLOWED = {"yes", "designated", "permissive"}
NO_ACCESS = {"no", "private"}

_rate_lock = threading.Lock()
_last_request = 0.0


##
#  \brief No route between two waypoints; the message gives the reason.
#
#       Raised for expected failures (waypoints too far apart, no way nearby,
#       no connected path). The message is meant to be shown to the user.
#
class NoRoute(Exception):
    pass


##
#  \brief The Overpass service refused or failed a request.
#
#       Raised by fetch_cell() when the service is busy (HTTP 429, 503, 504)
#       or answers with invalid JSON. Other HTTP errors are not wrapped.
#
class OverpassError(Exception):
    pass


# -------------------------------------------------------------------- cells


##
#  \brief Return the cell holding a point.
#
#       Cells are CELL_SIZE degrees wide; floor division keeps negative
#       coordinates in the right cell.
#
# @param lat            latitude, degrees
# @param lon            longitude, degrees
# @return               (row, column) of the cell
#
def cell_of(lat, lon):
    return math.floor(lat / CELL_SIZE), math.floor(lon / CELL_SIZE)


##
#  \brief Return the bounds of a cell.
#
#       Values are rounded to 6 decimals, so the Overpass query of a cell is
#       stable despite floating-point errors.
#
# @param cell           (row, column)
# @return               (south, west, north, east), degrees
#
def cell_bounds(cell):
    row, column = cell
    return (
        round(row * CELL_SIZE, 6),
        round(column * CELL_SIZE, 6),
        round((row + 1) * CELL_SIZE, 6),
        round((column + 1) * CELL_SIZE, 6),
    )


##
#  \brief Return the cells needed to route between two waypoints.
#
#       The box around the waypoints gets a margin, so that a route may
#       leave the straight line between them.
#
# @param a              start waypoint (lat, lon)
# @param b              end waypoint (lat, lon)
# @return               list of (row, column)
# @throws NoRoute       when more than MAX_CELLS cells would be needed
#
def cells_for(a, b):
    margin = max(MIN_MARGIN, MARGIN_RATIO * distance_metres(a, b))
    mid_lat = math.radians((a[0] + b[0]) / 2.0)
    dlat = margin / METRES_PER_DEGREE
    dlon = margin / (METRES_PER_DEGREE * max(0.01, math.cos(mid_lat)))
    south, north = min(a[0], b[0]) - dlat, max(a[0], b[0]) + dlat
    west, east = min(a[1], b[1]) - dlon, max(a[1], b[1]) + dlon
    row0, col0 = cell_of(south, west)
    row1, col1 = cell_of(north, east)
    count = (row1 - row0 + 1) * (col1 - col0 + 1)
    if count > MAX_CELLS:
        raise NoRoute("waypoints too far apart: add intermediate waypoints")
    return [(row, col) for row in range(row0, row1 + 1) for col in range(col0, col1 + 1)]


##
#  \brief Build the Overpass query of a cell.
#
#       The ways are filtered by the server too, to keep the answer small;
#       is_walkable() applies the complete rules.
#
# @param bounds         (south, west, north, east), degrees
# @return               Overpass QL query
#
def overpass_query(bounds):
    box = ",".join(f"{value:.6f}" for value in bounds)
    return (
        f"[out:json][timeout:{OVERPASS_TIMEOUT - 5}];"
        f'(way["highway"]["highway"!~"^(motorway|trunk|primary)(_link)?$"]({box});>;);'
        "out body qt;"
    )


# -------------------------------------------------------------------- cache


##
#  \brief Overpass answers on disk, one JSON file per cell.
#
#       Files never expire: the cache lives as long as its directory (D8).
#
class OverpassCache:
    ##
    #  \brief Create a cache rooted at a directory (created when needed).
    #
    #       Nothing is touched on disk here; put() creates the directory.
    #
    # @param directory      cache directory (str or Path)
    #
    def __init__(self, directory):
        self.directory = Path(directory)

    ##
    #  \brief Return the file of a cell.
    #
    #       The file is named "<row>_<column>.json" in the cache directory.
    #
    # @param cell           (row, column)
    # @return               Path (may not exist)
    #
    def path(self, cell):
        row, column = cell
        return self.directory / f"{row}_{column}.json"

    ##
    #  \brief Read a cell.
    #
    #       Read and JSON errors are swallowed and treated as a cache miss, so a
    #       damaged file is downloaded again.
    #
    # @param cell           (row, column)
    # @return               decoded Overpass answer (dict), or None when not
    #                       cached or unreadable
    #
    def get(self, cell):
        try:
            return json.loads(self.path(cell).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    ##
    #  \brief Store a cell, atomically.
    #
    #       Creates the directory, writes a ".part" file named after the thread,
    #       then renames it over the cell file. Write errors propagate.
    #
    # @param cell           (row, column)
    # @param text           Overpass answer (JSON text)
    #
    def put(self, cell, text):
        path = self.path(cell)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.part")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)


# ---------------------------------------------------------------- download


##
#  \brief Wait so that two Overpass requests are at least min_interval apart.
#
#       Shared by all threads: the module lock is held while sleeping, so
#       requests are serialised. Records the time of the request about to start.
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
#  \brief Download the ways of a cell from Overpass (blocking call).
#
#       Respects the rate limit first. The answer is checked to be valid JSON
#       but returned as text, ready for the cache. HTTP errors other than
#       429, 503 and 504, and network errors, propagate from requests.
#
# @param cell           (row, column)
# @param session        requests-like session; None uses the thread session
# @param min_interval   minimum delay since the previous request, seconds
# @return               Overpass answer (JSON text)
# @throws OverpassError when the service is busy or the answer is invalid
#
def fetch_cell(cell, session=None, min_interval=MIN_INTERVAL):
    _respect_rate_limit(min_interval)
    query = overpass_query(cell_bounds(cell))
    try:
        response = http_get(
            OVERPASS_URL, params={"data": query}, session=session, read_timeout=OVERPASS_TIMEOUT
        )
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else None
        if status in (429, 503, 504):
            raise OverpassError("Overpass is busy, retry later") from error
        raise
    text = response.text
    try:
        json.loads(text)
    except ValueError as error:
        raise OverpassError("invalid answer from Overpass") from error
    return text


# ------------------------------------------------------------------- graph


##
#  \brief Tell whether a way can be walked on.
#
#       Rejects non-highways, major roads and ways not built, ways with
#       foot=no, and private or no access unless foot is explicitly allowed.
#
# @param tags           OSM tags of the way (dict)
# @return               True for a walkable highway
#
def is_walkable(tags):
    highway = tags.get("highway")
    if not highway or highway in NOT_WAYS or EXCLUDED_HIGHWAY.match(highway):
        return False
    foot = tags.get("foot")
    if foot == "no":
        return False
    return not (tags.get("access") in NO_ACCESS and foot not in FOOT_ALLOWED)


##
#  \brief Projection of a point on a graph edge.
#
#       \c edge is the pair of nodes (u, v), \c t the position along it
#       (0 at u, 1 at v), \c pos the projected point (lat, lon) and
#       \c distance its distance to the point, metres.
#
Snap = namedtuple("Snap", "edge t pos distance")


##
#  \brief Project a point on a straight line between two points.
#
#       Local equirectangular approximation, accurate enough over a few
#       hundred metres.
#
# @param p              point (lat, lon)
# @param a              line start (lat, lon)
# @param b              line end (lat, lon)
# @return               (t in [0, 1], projected point (lat, lon), distance
#                       in metres)
#
def _project(p, a, b):
    scale = math.cos(math.radians(p[0]))
    ax, ay = (a[1] - p[1]) * scale, a[0] - p[0]
    bx, by = (b[1] - p[1]) * scale, b[0] - p[0]
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0
    if length2 > 0.0:
        t = min(1.0, max(0.0, -(ax * dx + ay * dy) / length2))
    if t == 0.0:
        pos = a
    elif t == 1.0:
        pos = b
    else:
        pos = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    distance = math.hypot(ax + t * dx, ay + t * dy) * METRES_PER_DEGREE
    return t, pos, distance


##
#  \brief Grid of the graph edges, to find the edge closest to a point.
#
#       Each edge is listed in every INDEX_STEP square its bounding box
#       touches. The index is not updated when the graph changes.
#
class EdgeIndex:
    ##
    #  \brief Index the edges of a graph.
    #
    #       Edges marked "gap" (bridges between paths) are left out.
    #
    # @param graph          graph from build_graph()
    #
    def __init__(self, graph):
        self._graph = graph
        self._squares = defaultdict(list)
        for u, v, gap in graph.edges(data="gap"):
            if gap:
                continue
            a, b = graph.nodes[u]["pos"], graph.nodes[v]["pos"]
            rows = range(_square(min(a[0], b[0])), _square(max(a[0], b[0])) + 1)
            columns = range(_square(min(a[1], b[1])), _square(max(a[1], b[1])) + 1)
            for row in rows:
                for column in columns:
                    self._squares[row, column].append((u, v))

    ##
    #  \brief Find the edge passing closest to a point.
    #
    #       Only the squares within radius of the point are searched. Each
    #       candidate is projected on its straight segment to measure distance.
    #
    # @param point          (lat, lon)
    # @param radius         maximum distance, metres
    # @param exclude        nodes whose edges are ignored
    # @return               Snap, or None when no edge is close enough
    #
    def nearest(self, point, radius, exclude=()):
        dlat = radius / METRES_PER_DEGREE
        dlon = dlat / max(math.cos(math.radians(point[0])), 0.01)
        rows = range(_square(point[0] - dlat), _square(point[0] + dlat) + 1)
        columns = range(_square(point[1] - dlon), _square(point[1] + dlon) + 1)
        best = None
        seen = set()
        for row in rows:
            for column in columns:
                for edge in self._squares.get((row, column), ()):
                    if edge in seen or edge[0] in exclude or edge[1] in exclude:
                        continue
                    seen.add(edge)
                    a = self._graph.nodes[edge[0]]["pos"]
                    b = self._graph.nodes[edge[1]]["pos"]
                    t, pos, distance = _project(point, a, b)
                    if distance <= radius and (best is None or distance < best.distance):
                        best = Snap(edge, t, pos, distance)
        return best


##
#  \brief Return the edge-index square holding a coordinate.
#
#       Squares are INDEX_STEP degrees wide, on latitude and longitude alike.
#
# @param degrees        latitude or longitude
# @return               square index
#
def _square(degrees):
    return math.floor(degrees / INDEX_STEP)


##
#  \brief Return the edge index of a graph, built at the first call.
#
#       The index is cached in the graph attributes ("edge_index") and reused
#       by later calls on the same graph.
#
# @param graph          graph from build_graph()
# @return               EdgeIndex
#
def edge_index(graph):
    index = graph.graph.get("edge_index")
    if index is None:
        index = graph.graph["edge_index"] = EdgeIndex(graph)
    return index


##
#  \brief Build the graph of the walkable ways.
#
#       Nodes are OSM node ids with a "pos" attribute (lat, lon). Edges
#       join consecutive nodes of a way, weighted by their distance.
#       Path ends close to another way are bridged to it (D17).
#
# @param answers        iterable of decoded Overpass answers (dict)
# @return               networkx.Graph
#
def build_graph(answers):
    positions = {}
    ways = {}
    for answer in answers:
        for element in answer.get("elements", []):
            kind = element.get("type")
            if kind == "node":
                positions[element["id"]] = (float(element["lat"]), float(element["lon"]))
            elif kind == "way":
                ways[element["id"]] = element
    graph = nx.Graph()
    for way in ways.values():
        if not is_walkable(way.get("tags", {})):
            continue
        nodes = [node for node in way.get("nodes", []) if node in positions]
        for first, second in zip(nodes, nodes[1:], strict=False):
            if first == second:
                continue
            graph.add_node(first, pos=positions[first])
            graph.add_node(second, pos=positions[second])
            graph.add_edge(
                first, second, length=distance_metres(positions[first], positions[second])
            )
    _bridge_gaps(graph)
    return graph


##
#  \brief Join the path ends close to another way (D17).
#
#       In OSM, a path often stops a few metres from another one without
#       sharing a node. Each path end (node of degree 1) is joined to the
#       closest point of another way, at most GAP_DISTANCE metres away, by
#       an edge marked "gap" and weighted GAP_PENALTY times its length. The
#       way is split at that point by a new node with a negative id.
#
# @param graph          graph being built, changed in place
#
def _bridge_gaps(graph):
    index = EdgeIndex(graph)
    bridges = []
    for node in [node for node, degree in graph.degree() if degree == 1]:
        neighbour = next(iter(graph[node]))
        snap = index.nearest(graph.nodes[node]["pos"], GAP_DISTANCE, (node, neighbour))
        if snap is not None:
            bridges.append((node, snap))
    splits = defaultdict(list)
    for _node, snap in bridges:
        splits[snap.edge].append(snap)
    targets = {}
    next_id = -1
    for (u, v), snaps in splits.items():
        chain = [u]
        for snap in sorted(snaps, key=lambda snap: snap.t):
            if snap.t == 0.0:
                targets[snap] = u
            elif snap.t == 1.0:
                targets[snap] = v
            else:
                graph.add_node(next_id, pos=snap.pos)
                targets[snap] = next_id
                chain.append(next_id)
                next_id -= 1
        chain.append(v)
        if len(chain) > 2:
            graph.remove_edge(u, v)
            for first, second in zip(chain, chain[1:], strict=False):
                _add_edge(graph, first, second)
    for node, snap in bridges:
        target = targets[snap]
        if target != node and not graph.has_edge(node, target):
            _add_edge(graph, node, target, penalty=GAP_PENALTY, gap=True)


##
#  \brief Add an edge weighted by the distance between its nodes.
#
#       The "length" attribute is the distance in metres times the penalty,
#       so the shortest path avoids penalised edges.
#
# @param graph          graph, changed in place
# @param u              first node, with a "pos" attribute
# @param v              second node, with a "pos" attribute
# @param penalty        factor applied to the length
# @param attributes     other edge attributes
#
def _add_edge(graph, u, v, penalty=1.0, **attributes):
    length = distance_metres(graph.nodes[u]["pos"], graph.nodes[v]["pos"])
    graph.add_edge(u, v, length=length * penalty, **attributes)


##
#  \brief Find the shortest route between two waypoints along the ways.
#
#       Each waypoint snaps to the closest point of a way (F21, D17), even
#       between two OSM nodes; the waypoints themselves are kept at both
#       ends of the route.
#
# @param graph          graph from build_graph(); temporary nodes are added
#                       and removed
# @param a              start waypoint (lat, lon)
# @param b              end waypoint (lat, lon)
# @param snap_distance  maximum snapping distance, metres
# @return               tuple of (lat, lon), from a to b
# @throws NoRoute       when a waypoint is far from any way, or no path
#                       joins them
#
def route(graph, a, b, snap_distance=SNAP_DISTANCE):
    a, b = tuple(a), tuple(b)
    index = edge_index(graph)
    start = index.nearest(a, snap_distance)
    if start is None:
        raise NoRoute("no path near the start waypoint")
    end = index.nearest(b, snap_distance)
    if end is None:
        raise NoRoute("no path near the end waypoint")
    try:
        _attach(graph, _START, start)
        _attach(graph, _END, end)
        if set(start.edge) == set(end.edge):
            _add_edge(graph, _START, _END)
        nodes = nx.shortest_path(graph, _START, _END, weight="length")
        positions = [graph.nodes[node]["pos"] for node in nodes]
    except nx.NetworkXNoPath as error:
        raise NoRoute("no path joins the waypoints") from error
    finally:
        graph.remove_nodes_from([_START, _END])
    geometry = [a]
    for pos in positions:
        if distance_metres(pos, geometry[-1]) >= SAME_POINT:
            geometry.append(pos)
    if len(geometry) > 1 and distance_metres(geometry[-1], b) < SAME_POINT:
        geometry[-1] = b
    else:
        geometry.append(b)
    return tuple(geometry)


##
#  \brief Add a temporary node at a snapped point, joined to both ends of its edge.
#
#       The original edge is kept; route() removes the temporary node after the
#       search.
#
# @param graph          graph, changed in place
# @param name           node name
# @param snap           Snap
#
def _attach(graph, name, snap):
    graph.add_node(name, pos=snap.pos)
    for node in snap.edge:
        _add_edge(graph, name, node)


##
#  \brief Compute the route of a segment (blocking call).
#
#       Loads the cells around the waypoints, builds a fresh graph from them
#       and searches it. Errors from load_cell propagate unchanged.
#
# @param a              start waypoint (lat, lon)
# @param b              end waypoint (lat, lon)
# @param load_cell      callable (cell) → decoded Overpass answer
# @return               tuple of (lat, lon), from a to b
# @throws NoRoute       when there is no route
#
def compute_route(a, b, load_cell):
    answers = [load_cell(cell) for cell in cells_for(a, b)]
    return route(build_graph(answers), a, b)
