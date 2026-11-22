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
class _MoveGesture:
    ## Cursor shown while dragging (see MapView.press_handler).
    cursor = Qt.CursorShape.ClosedHandCursor

    ##
    #  \brief Start the drag.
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
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    #
    def move(self, x, y):
        self._underlay.translate(x - self._last[0], y - self._last[1])
        self._last = (x, y)

    ##
    #  \brief End the drag.
    #
    def release(self):
        pass


##
#  \brief Mouse gestures retouching the merged image.
#
class ImageEditor:
    ##
    #  \brief Create the editor.
    #
    # @param underlay       UnderlayImage to retouch
    #
    def __init__(self, underlay):
        self._underlay = underlay

    ##
    #  \brief Tell whether a world point would start a retouch.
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
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               open hand over a movable image, else None
    #
    def hover(self, x, y):
        return Qt.CursorShape.OpenHandCursor if self._grabs(x, y) else None
