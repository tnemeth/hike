# Translation of the error messages raised by the Qt-free modules.
#
# The routing, calibration, project and GPX import modules do not use Qt: their
# errors carry English messages. The interface translates them here, with a
# table of the known messages in the "Messages" translation context.

from hike.qt import QtCore

# Prefix added by the router to unexpected routing errors.
ROUTING_FAILED = "routing failed: {0}"


##
#  \brief Return the table of the known messages and their translations.
#
#       The table is built at each call, so that it follows the translators
#       installed at that time. Each source text appears literally in a
#       translate() call, where pylupdate6 finds it.
#
# @return               dict: English message or template → translated text
#
def _table():
    translate = QtCore.QCoreApplication.translate
    return {
        # routing.py
        "waypoints too far apart: add intermediate waypoints": translate(
            "Messages", "waypoints too far apart: add intermediate waypoints"
        ),
        "Overpass is busy, retry later": translate("Messages", "Overpass is busy, retry later"),
        "invalid answer from Overpass": translate("Messages", "invalid answer from Overpass"),
        "no path near the start waypoint": translate("Messages", "no path near the start waypoint"),
        "no path near the end waypoint": translate("Messages", "no path near the end waypoint"),
        "no path joins the waypoints": translate("Messages", "no path joins the waypoints"),
        # router.py
        ROUTING_FAILED: translate("Messages", "routing failed: {0}"),
        # calibration.py
        "transform is not invertible": translate("Messages", "transform is not invertible"),
        "a similarity needs at least two point pairs": translate(
            "Messages", "a similarity needs at least two point pairs"
        ),
        "control points coincide": translate("Messages", "control points coincide"),
        "an affine transform needs at least three point pairs": translate(
            "Messages", "an affine transform needs at least three point pairs"
        ),
        "control points are aligned": translate("Messages", "control points are aligned"),
        # project.py
        "cannot read {0}: {1}": translate("Messages", "cannot read {0}: {1}"),
        "{0} is not valid JSON: {1}": translate("Messages", "{0} is not valid JSON: {1}"),
        "{0} is not a Hike project": translate("Messages", "{0} is not a Hike project"),
        "{0} has no valid format version": translate("Messages", "{0} has no valid format version"),
        "{0} uses format version {1}; this version of Hike reads up to version {2}": translate(
            "Messages", "{0} uses format version {1}; this version of Hike reads up to version {2}"
        ),
        "{0} is damaged: {1}": translate("Messages", "{0} is damaged: {1}"),
        # gpx_import.py
        "{0} is not a valid GPX file: {1}": translate(
            "Messages", "{0} is not a valid GPX file: {1}"
        ),
        "{0} has no track or route": translate("Messages", "{0} has no track or route"),
    }


##
#  \brief Return the set of the messages that can be translated.
#
#       Used by the tests, to check that every message raised by the Qt-free
#       modules is known here.
#
# @return               set of English messages and templates
#
def known_messages():
    return set(_table())


##
#  \brief Translate the message of an exception.
#
#       An exception with "template" and "values" attributes (ProjectError,
#       GpxImportError)
#       is translated through its template, then filled with its values.
#       Other exceptions are translated through their whole message. An
#       unknown message is returned in English.
#
# @param error          exception raised by a Qt-free module
# @return               translated message
#
def translated(error):
    template = getattr(error, "template", None)
    if template is None:
        return translated_text(str(error))
    text = _table().get(template, template)
    return text.format(*getattr(error, "values", ()))


##
#  \brief Translate a message received as text.
#
#       Used for the routing errors, which cross threads as text. A message
#       of the form "routing failed: <detail>" is translated as a template,
#       its detail translated too when it is known. An unknown message is
#       returned in English.
#
# @param text           English message
# @return               translated message
#
def translated_text(text):
    table = _table()
    if text in table:
        return table[text]
    prefix = ROUTING_FAILED.format("")
    if text.startswith(prefix):
        return table[ROUTING_FAILED].format(translated_text(text[len(prefix) :]))
    return text
