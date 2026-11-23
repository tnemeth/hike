# Manual retouch of the merged image with the mouse (requirement F9,
# decisions D2 and D16).
#
# In "advanced" mode, once the image is merged with the map, dragging
# inside the image moves it; dragging elsewhere still pans the map.

from hike.qt import QtCore

Qt = QtCore.Qt


##
#  \brief Drag moving the image.
#
#       Each cursor move translates the image by the offset since the last
#       position, in world coordinates.
#
class _MoveGesture:
    ## Cursor shown while dragging (see MapView.press_handler).
    cursor = Qt.CursorShape.ClosedHandCursor

    ##
    #  \brief Start the drag.
    #
    #       Remembers the press point as the reference for the first move.
    #
    # @param underlay       UnderlayImage moved
    # @param x              world abscissa of the press
    # @param y              world ordinate of the press
    #
    def __init__(self, underlay, x, y):
        self._underlay = underlay
        self._last = (x, y)

    ##
    #  \brief Move the image along with the cursor.
    #
    #       Translates the underlay by the offset since the last point, which
    #       marks its transform as manually retouched. The point becomes the
    #       new reference.
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    #
    def move(self, x, y):
        self._underlay.translate(x - self._last[0], y - self._last[1])
        self._last = (x, y)

    ##
    #  \brief End the drag.
    #
    #       Does nothing: every move is already applied to the image.
    #
    def release(self):
        pass


##
#  \brief Mouse gestures retouching the merged image.
#
#       The map view calls press() and hover() with world coordinates. A press
#       on a retouchable image returns a move gesture; elsewhere the map pans.
#
class ImageEditor:
    ##
    #  \brief Create the editor.
    #
    #       Only keeps the underlay; the editor holds no gesture state itself.
    #
    # @param underlay       UnderlayImage to retouch
    #
    def __init__(self, underlay):
        self._underlay = underlay

    ##
    #  \brief Tell whether a world point would start a retouch.
    #
    #       The image must be merged in advanced mode with a transform, shown
    #       on the map, and contain the point.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               True when a retouch is allowed and the point is
    #                       on the image
    #
    def _grabs(self, x, y):
        underlay = self._underlay
        return underlay.can_retouch() and underlay.is_on_map() and underlay.contains_world(x, y)

    ##
    #  \brief Take a left-button press on the image.
    #
    #       A press outside a retouchable image is declined, so the map view
    #       pans as usual.
    #
    # @param x              world abscissa of the press
    # @param y              world ordinate of the press
    # @return               gesture moving the image, or None to let the
    #                       map pan
    #
    def press(self, x, y):
        if not self._grabs(x, y):
            return None
        return _MoveGesture(self._underlay, x, y)

    ##
    #  \brief Return the cursor to show over a world point.
    #
    #       Uses the same test as a press, so the open hand announces a drag.
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               open hand over a movable image, else None
    #
    def hover(self, x, y):
        return Qt.CursorShape.OpenHandCursor if self._grabs(x, y) else None
