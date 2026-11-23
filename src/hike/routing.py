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
# Maximum distance between a waypoint and the way node it snaps to, metres.
SNAP_DISTANCE = 200.0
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
class NoRoute(Exception):
    pass


##
#  \brief The Overpass service refused or failed a request.
#
class OverpassError(Exception):
    pass


# -------------------------------------------------------------------- cells


##
#  \brief Return the cell holding a point.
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
    # @param directory      cache directory (str or Path)
    #
    def __init__(self, directory):
        self.directory = Path(directory)

    ##
    #  \brief Return the file of a cell.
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
#  \brief Wait so that two Overpass requests are at least min_interval
#         apart.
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
#  \brief Build the graph of the walkable ways.
#
#       Nodes are OSM node ids with a "pos" attribute (lat, lon). Edges
#       join consecutive nodes of a way, weighted by their distance.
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
    return graph


##
#  \brief Find the graph node closest to a point.
#
# @param graph          graph from build_graph()
# @param point          (lat, lon)
# @return               (node id, distance in metres), or (None, inf) for an
#                       empty graph
#
def nearest_node(graph, point):
    best, best_distance = None, math.inf
    for node, pos in graph.nodes(data="pos"):
        distance = distance_metres(point, pos)
        if distance < best_distance:
            best, best_distance = node, distance
    return best, best_distance


##
#  \brief Find the shortest route between two waypoints along the ways.
#
#       Each waypoint snaps to its nearest node (F21); the waypoints
#       themselves are kept at both ends of the route.
#
# @param graph          graph from build_graph()
# @param a              start waypoint (lat, lon)
# @param b              end waypoint (lat, lon)
# @param snap_distance  maximum snapping distance, metres
# @return               tuple of (lat, lon), from a to b
# @throws NoRoute       when a waypoint is far from any way, or no path
#                       joins them
#
def route(graph, a, b, snap_distance=SNAP_DISTANCE):
    a, b = tuple(a), tuple(b)
    start, start_distance = nearest_node(graph, a)
    if start is None or start_distance > snap_distance:
        raise NoRoute("no path near the start waypoint")
    end, end_distance = nearest_node(graph, b)
    if end_distance > snap_distance:
        raise NoRoute("no path near the end waypoint")
    try:
        nodes = nx.shortest_path(graph, start, end, weight="length")
    except nx.NetworkXNoPath as error:
        raise NoRoute("no path joins the waypoints") from error
    geometry = [a]
    for node in nodes:
        pos = graph.nodes[node]["pos"]
        if pos != geometry[-1]:
            geometry.append(pos)
    if b != geometry[-1]:
        geometry.append(b)
    if len(geometry) == 1:
        geometry.append(b)
    return tuple(geometry)


##
#  \brief Compute the route of a segment (blocking call).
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
