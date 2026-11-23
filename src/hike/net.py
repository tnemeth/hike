# Shared HTTP settings for the OpenStreetMap services.
#
# The OSM tile, Nominatim and Overpass usage policies require an explicit
# User-Agent identifying the application.

import threading

import requests

from hike import __version__

USER_AGENT = f"Hike/{__version__} (desktop hiking track editor)"
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 15

_local = threading.local()


##
#  \brief Return the HTTP session of the calling thread.
#
#       requests sessions are not guaranteed thread-safe, so each worker
#       thread keeps its own one, created on first use.
#
# @return               requests.Session with the application User-Agent
#
def thread_session():
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        session.headers["User-Agent"] = USER_AGENT
        _local.session = session
    return session


##
#  \brief Perform a GET request and return the checked response.
#
#       The connection timeout is CONNECT_TIMEOUT. An HTTP error status raises
#       requests.HTTPError, and network failures raise the matching requests
#       exception; nothing is caught here.
#
# @param url            absolute URL
# @param params         optional query parameters (dict)
# @param session        session to use; None selects the thread session
# @param read_timeout   maximum wait for the response, seconds
# @return               requests.Response, already checked for HTTP errors
#
def http_get(url, params=None, session=None, read_timeout=READ_TIMEOUT):
    session = session or thread_session()
    response = session.get(url, params=params, timeout=(CONNECT_TIMEOUT, read_timeout))
    response.raise_for_status()
    return response
