# Underlay image: a picture calibrated onto the map by pairs of control
# points (requirements F7 to F13, decisions D2 and D16).
#
# While pairs are entered, the image is shown in its own view, beside the
# map (hike.image_view). From two pairs on, a transform from image pixels
# to world coordinates is fitted (see hike.calibration). The image can
# then be previewed on the map, or merged with it.

from pathlib import Path

import numpy as np

from hike import calibration, messages
from hike.qt import QtCore, QtGui, QtWidgets, Signal

Qt = QtCore.Qt

# Stacking order on the map: image below every tile layer, or above them
# but below the track (hike.track_layer), markers above everything.
Z_IMAGE_BELOW = -100.0
Z_IMAGE_ABOVE = 4.0
Z_MARKERS = 10.0
# Marker half size, screen pixels.
MARKER_SIZE = 7
IMAGE_MARKER_COLOR = "#d62728"
MAP_MARKER_COLOR = "#1f77b4"


##
#  \brief Create a numbered cross marker with a constant screen size.
#
#       The cross ignores the view transformations and uses a cosmetic pen,
#       so it keeps its size at any zoom. The label is a child item.
#
# @param color          marker colour (any QColor specification)
# @param label          text shown next to the cross
# @return               QGraphicsPathItem, not yet in a scene
#
def make_marker(color, label):
    path = QtGui.QPainterPath()
    path.moveTo(-MARKER_SIZE, 0)
    path.lineTo(MARKER_SIZE, 0)
    path.moveTo(0, -MARKER_SIZE)
    path.lineTo(0, MARKER_SIZE)
    item = QtWidgets.QGraphicsPathItem(path)
    pen = QtGui.QPen(QtGui.QColor(color))
    pen.setWidth(2)
    pen.setCosmetic(True)
    item.setPen(pen)
    item.setZValue(Z_MARKERS)
    item.setFlag(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
    text = QtWidgets.QGraphicsSimpleTextItem(label, item)
    text.setBrush(QtGui.QColor(color))
    text.setPos(MARKER_SIZE + 1, -MARKER_SIZE - 12)
    return item


##
#  \brief Return the corners of an image, in pixels.
#
#       The origin is the top-left corner and v grows downwards.
#
# @param width          image width, pixels
# @param height         image height, pixels
# @return               list of four (u, v) tuples: top-left, top-right,
#                       bottom-right, bottom-left
#
def _corner_pixels(width, height):
    return [(0.0, 0.0), (float(width), 0.0), (float(width), float(height)), (0.0, float(height))]


##
#  \brief Convert a 2×3 transform to a QTransform.
#
#       QTransform uses row vectors, so the linear part is transposed and
#       the last column becomes the translation.
#
# @param matrix         2×3 transform (image → world)
# @return               QTransform
#
def to_qtransform(matrix):
    return QtGui.QTransform(
        matrix[0, 0], matrix[1, 0], matrix[0, 1], matrix[1, 1], matrix[0, 2], matrix[1, 2]
    )


##
#  \brief Underlay image with its calibration.
#
#       Modes:
#       - edit (default): pairs are entered, a click on the image then a
#         click on the map; the image shows on the map only with preview;
#       - merged: the image shows on the map and the pairs are frozen.
#
#       A manual retouch (move, scale, rotation) is only allowed when
#       merged, in "advanced" mode.
#
class UnderlayImage(QtCore.QObject):
    ## Emitted after any change: image, transform, pairs or mode.
    changed = Signal()
    ## Emitted when an image is loaded or removed.
    image_changed = Signal()
    ## Emitted with a short message describing the next expected click.
    message = Signal(str)

    ##
    #  \brief Create an empty underlay for a scene.
    #
    #       No image is loaded. The image starts visible, above the tiles,
    #       in edit mode, with the "advanced" mode off.
    #
    # @param scene          QGraphicsScene of the map view
    # @param parent         parent QObject
    #
    def __init__(self, scene, parent=None):
        super().__init__(parent)
        self._scene = scene
        self._item = None
        self._path = None
        self._matrix = None
        self._manual = False
        self._pairs = []
        self._armed = False
        self._pending = None
        self._markers = []
        self._visible = True
        self._preview = False
        self._merged = False
        self._above = True
        self._advanced = False

    # ----------------------------------------------------------------- state

    ##
    #  \brief Tell whether an image is loaded.
    #
    #       An image is loaded when its pixmap item exists in the scene.
    #
    # @return               True when an image is loaded
    #
    def has_image(self):
        return self._item is not None

    ##
    #  \brief Return the path of the loaded image.
    #
    #       The path may change after loading, see set_path().
    #
    # @return               Path, or None without image
    #
    def path(self):
        return self._path

    ##
    #  \brief Return the loaded image.
    #
    #       The pixmap is the one drawn on the map, not a copy.
    #
    # @return               QPixmap, or None without image
    #
    def pixmap(self):
        return None if self._item is None else self._item.pixmap()

    ##
    #  \brief Return the image size.
    #
    #       The size is read from the pixmap of the loaded image.
    #
    # @return               (width, height) in pixels; (0, 0) without image
    #
    def image_size(self):
        if self._item is None:
            return 0, 0
        pixmap = self._item.pixmap()
        return pixmap.width(), pixmap.height()

    ##
    #  \brief Return the current transform (image → world).
    #
    #       A copy is returned, so the caller may change it freely.
    #
    # @return               copy of the 2×3 transform; None without image or
    #                       with fewer than two pairs
    #
    def transform(self):
        return None if self._matrix is None else self._matrix.copy()

    ##
    #  \brief Tell whether the transform was retouched by hand.
    #
    #       The flag is set by a manual retouch and cleared when the pairs
    #       change, since the transform is then fitted again.
    #
    # @return               True when a manual retouch changed the fit
    #
    def is_retouched(self):
        return self._manual

    ##
    #  \brief Tell whether the image may be shown on the map.
    #
    #       This is the user choice only; the image also needs the preview or
    #       the merged mode to be drawn.
    #
    # @return               True unless hidden by the user (View menu)
    #
    def is_visible(self):
        return self._visible

    ##
    #  \brief Tell whether the image is currently drawn on the map.
    #
    #       The answer is the visibility of the scene item, as set by the last
    #       update.
    #
    # @return               True when previewed or merged, visible and
    #                       calibrated
    #
    def is_on_map(self):
        return self._item is not None and self._item.isVisible()

    ##
    #  \brief Tell whether the preview is on.
    #
    #       The preview is turned off whenever the transform is removed.
    #
    # @return               True when the preview is on
    #
    def is_preview(self):
        return self._preview

    ##
    #  \brief Tell whether the image is merged with the map.
    #
    #       The merged mode is left whenever the transform is removed.
    #
    # @return               True when merged
    #
    def is_merged(self):
        return self._merged

    ##
    #  \brief Tell whether the image is drawn above the map tiles.
    #
    #       Above or below, the image always stays under the track.
    #
    # @return               True above the tiles, False below them
    #
    def is_above(self):
        return self._above

    ##
    #  \brief Tell whether the "advanced" mode is on.
    #
    #       The mode alone does not allow a retouch, see can_retouch().
    #
    # @return               True when manual retouches are wanted
    #
    def is_advanced(self):
        return self._advanced

    ##
    #  \brief Tell whether the pairs can be changed.
    #
    #       Merging freezes the pairs; going back to edit mode frees them.
    #
    # @return               True with an image, outside the merged mode
    #
    def can_edit_pairs(self):
        return self._item is not None and not self._merged

    ##
    #  \brief Tell whether the image can be previewed or merged.
    #
    #       The transform may also come from a saved project, as is.
    #
    # @return               True when a transform is fitted (two pairs or
    #                       more)
    #
    def is_calibrated(self):
        return self._matrix is not None

    ##
    #  \brief Tell whether a manual retouch is allowed.
    #
    #       The retouch methods check it and do nothing when it is False.
    #
    # @return               True when merged, calibrated and in "advanced"
    #                       mode
    #
    def can_retouch(self):
        return self._merged and self._advanced and self._matrix is not None

    ##
    #  \brief Return the control point pairs.
    #
    #       The list is a shallow copy, in entry order.
    #
    # @return               list of ((u, v), (x, y)) tuples: image pixel,
    #                       world point
    #
    def pairs(self):
        return list(self._pairs)

    ##
    #  \brief Return the image point waiting for its map point.
    #
    #       The point is set by the image click of a pair entry, and cleared
    #       by the map click or a cancel.
    #
    # @return               (u, v) image pixel, or None
    #
    def pending(self):
        return self._pending

    ##
    #  \brief Tell whether a pair entry is in progress.
    #
    #       Merging or dropping the image also ends the entry.
    #
    # @return               True from begin_pair() until the map click or
    #                       a cancel
    #
    def is_picking(self):
        return self._armed

    ##
    #  \brief Tell whether the pair entry waits for its map click.
    #
    #       This is the second step of a pair entry, after is_picking().
    #
    # @return               True once the image point is chosen
    #
    def waits_for_map(self):
        return self._pending is not None

    # ----------------------------------------------------------- image life

    ##
    #  \brief Load an image, in edit mode and without pairs.
    #
    #       Any previous image and its pairs are dropped. The new image is
    #       added to the scene hidden, until calibrated and previewed or merged.
    #       Emits message, image_changed and changed.
    #
    # @param path           image file (PNG, JPEG…)
    # @return               True on success, False when the file is unreadable
    #
    def load(self, path):
        pixmap = QtGui.QPixmap(str(path))
        if pixmap.isNull():
            return False
        self._discard()
        item = QtWidgets.QGraphicsPixmapItem(pixmap)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setVisible(False)
        self._scene.addItem(item)
        self._item = item
        self._path = Path(path)
        self._update_item()
        self.message.emit(self._next_click_hint())
        self.image_changed.emit()
        self.changed.emit()
        return True

    ##
    #  \brief Load an image with a saved calibration (project loading).
    #
    #       A saved transform is used as is, so a manual retouch is kept.
    #       Without one, the transform is fitted from the pairs.
    #
    # @param path           image file
    # @param pairs          list of ((u, v), (x, y)): image pixel, world point
    # @param matrix         2×3 transform (image → world), or None
    # @param retouched      True when the transform was retouched by hand
    # @param merged         True to merge the image with the map
    # @param preview        True to turn the preview on
    # @return               True on success, False when the file is unreadable
    #
    def restore(self, path, pairs, matrix=None, retouched=False, merged=False, preview=False):
        if not self.load(path):
            return False
        self._pairs = [
            ((float(u), float(v)), (float(x), float(y))) for (u, v), (x, y) in pairs
        ]
        if matrix is None:
            self._pairs_changed()
        else:
            self.set_transform(matrix)
            self._manual = bool(retouched)
        self.set_preview(preview)
        self.set_merged(merged)
        self._refresh_markers()
        self.message.emit(self._next_click_hint())
        self.changed.emit()
        return True

    ##
    #  \brief Change the path of the loaded image, after a copy of the file.
    #
    #       The image is not reloaded and no signal is emitted. Without image,
    #       nothing happens.
    #
    # @param path           new image file, same content
    #
    def set_path(self, path):
        if self._item is not None:
            self._path = Path(path)

    ##
    #  \brief Remove the image, its pairs and its markers.
    #
    #       The display choices are kept. Clears the hint message, then emits
    #       image_changed and changed.
    #
    def remove(self):
        self._discard()
        self.message.emit("")
        self.image_changed.emit()
        self.changed.emit()

    ##
    #  \brief Show or hide the image on the map.
    #
    #       The choice is kept across image loads. The scene item is updated
    #       and changed is emitted.
    #
    # @param visible        True to show the image when previewed or merged
    #
    def set_visible(self, visible):
        self._visible = bool(visible)
        self._update_item()
        self.changed.emit()

    # ----------------------------------------------------------------- modes

    ##
    #  \brief Turn the preview on or off.
    #
    #       The preview shows the calibrated image on the map while the
    #       pairs stay editable. It needs a transform, so a request without
    #       one turns the preview off. Emits changed only on a real change.
    #
    # @param enabled        True to preview
    #
    def set_preview(self, enabled):
        enabled = bool(enabled) and self.is_calibrated()
        if enabled == self._preview:
            return
        self._preview = enabled
        self._update_item()
        self._refresh_markers()
        self.changed.emit()

    ##
    #  \brief Merge the image with the map, or go back to edit mode.
    #
    #       Merging needs a transform, cancels a pair entry, freezes the
    #       pairs and hides the markers. Emits changed only on a real change.
    #
    # @param merged         True to merge
    #
    def set_merged(self, merged):
        merged = bool(merged) and self.is_calibrated()
        if merged == self._merged:
            return
        self._merged = merged
        self._armed = False
        self._pending = None
        self._update_item()
        self._refresh_markers()
        self.message.emit("" if merged else self._next_click_hint())
        self.changed.emit()

    ##
    #  \brief Draw the image above or below the map tiles.
    #
    #       Only the Z value of the image item changes; the track stays on
    #       top. Emits changed.
    #
    # @param above          True to draw it above the tiles
    #
    def set_above(self, above):
        self._above = bool(above)
        self._update_item()
        self.changed.emit()

    ##
    #  \brief Turn the "advanced" mode (manual retouches) on or off.
    #
    #       The transform is not changed. Emits changed.
    #
    # @param enabled        True to allow manual retouches when merged
    #
    def set_advanced(self, enabled):
        self._advanced = bool(enabled)
        self.changed.emit()

    ##
    #  \brief Set the opacity of the image on the map.
    #
    #       The value is clamped to [0, 1]. Nothing happens without image,
    #       and no signal is emitted.
    #
    # @param opacity        opacity, [0.0, 1.0]
    #
    def set_opacity(self, opacity):
        if self._item is not None:
            self._item.setOpacity(min(1.0, max(0.0, float(opacity))))

    ##
    #  \brief Return the opacity of the image on the map.
    #
    #       The value is read from the scene item.
    #
    # @return               opacity, [0.0, 1.0]; 1.0 without image
    #
    def opacity(self):
        return 1.0 if self._item is None else self._item.opacity()

    # ------------------------------------------------------------ transform

    ##
    #  \brief Replace the transform.
    #
    #       Ignored without image. Removing the transform also turns the
    #       preview and the merged mode off. The item and the markers are
    #       updated, then changed is emitted. The retouch flag is not touched.
    #
    # @param matrix         2×3 transform (image → world), invertible; None
    #                       removes it
    #
    def set_transform(self, matrix):
        if self._item is None:
            return
        self._matrix = None if matrix is None else np.array(matrix, dtype=float)
        if self._matrix is None:
            self._preview = False
            self._merged = False
        self._update_item()
        self._refresh_markers()
        self.changed.emit()

    ##
    #  \brief Convert an image point to world coordinates.
    #
    #       The current transform is applied; the image must be calibrated.
    #
    # @param u              image abscissa, pixels
    # @param v              image ordinate, pixels
    # @return               (x, y) world coordinates
    #
    def image_to_world(self, u, v):
        x, y = calibration.apply(self._matrix, [(u, v)])[0]
        return float(x), float(y)

    ##
    #  \brief Convert a world point to image coordinates.
    #
    #       The inverse of the current transform is applied; the image must be
    #       calibrated.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               (u, v) image pixel coordinates
    #
    def world_to_image(self, x, y):
        u, v = calibration.apply(calibration.invert(self._matrix), [(x, y)])[0]
        return float(u), float(v)

    ##
    #  \brief Return the world position of the image centre.
    #
    #       The centre pixel goes through the current transform; the image
    #       must be calibrated.
    #
    # @return               (x, y) world coordinates
    #
    def center_world(self):
        width, height = self.image_size()
        return self.image_to_world(width / 2.0, height / 2.0)

    ##
    #  \brief Return the world position of the image corners.
    #
    #       Each corner pixel goes through the current transform, so a rotated
    #       or sheared image gives a general quadrilateral.
    #
    # @return               list of four (x, y) tuples: top-left, top-right,
    #                       bottom-right, bottom-left (image orientation);
    #                       empty when not calibrated
    #
    def corners_world(self):
        if self._matrix is None:
            return []
        width, height = self.image_size()
        return [self.image_to_world(u, v) for u, v in _corner_pixels(width, height)]

    ##
    #  \brief Tell whether a world point lies on the calibrated image.
    #
    #       The point is mapped back to image pixels, then checked against the
    #       image bounds. Always False when not calibrated.
    #
    # @param x              world abscissa
    # @param y              world ordinate
    # @return               True when the point is inside the image
    #
    def contains_world(self, x, y):
        if self._matrix is None:
            return False
        return self.contains_image(*self.world_to_image(x, y))

    ##
    #  \brief Tell whether an image point lies on the image.
    #
    #       The bounds are inclusive. Always False without image.
    #
    # @param u              image abscissa, pixels
    # @param v              image ordinate, pixels
    # @return               True when the point is inside the image
    #
    def contains_image(self, u, v):
        width, height = self.image_size()
        return self._item is not None and 0 <= u <= width and 0 <= v <= height

    ##
    #  \brief Move the image (manual retouch).
    #
    #       The move is added to the translation of the transform. Ignored
    #       when a retouch is not allowed.
    #
    # @param dx             horizontal move, world units
    # @param dy             vertical move, world units
    #
    def translate(self, dx, dy):
        if not self.can_retouch():
            return
        matrix = self._matrix.copy()
        matrix[:, 2] += (dx, dy)
        self._retouch(matrix)

    ##
    #  \brief Scale and rotate the image around a world point.
    #
    #       This is a manual retouch: the similarity around the fixed point is
    #       composed with the current transform. Ignored when a retouch is not
    #       allowed, or with a factor not above 0.
    #
    # @param factor         scale factor (> 0)
    # @param angle          rotation in degrees, clockwise on screen
    # @param x              world abscissa of the fixed point
    # @param y              world ordinate of the fixed point
    #
    def scale_rotate_about(self, factor, angle, x, y):
        if not self.can_retouch() or factor <= 0:
            return
        linear = calibration.recompose(factor, angle, np.eye(2))
        pivot = np.array([x, y])
        around = calibration.make_transform(linear, pivot - linear @ pivot)
        self._retouch(calibration.compose(around, self._matrix))

    ##
    #  \brief Return the scale and rotation of the image.
    #
    #       The rotation comes from the decomposition of the transform. The
    #       ground size of a pixel is taken at the latitude of the image centre.
    #
    # @return               (metres per pixel at the image centre, rotation
    #                       in degrees); None when not calibrated
    #
    def scale_rotation(self):
        if self._matrix is None:
            return None
        _, angle, _ = calibration.decompose(self._matrix)
        _, center_y = self.center_world()
        return calibration.metres_per_pixel(self._matrix, center_y), angle

    ##
    #  \brief Set the scale and rotation, keeping the image centre in place.
    #
    #       This is a manual retouch. The shape (shear, aspect ratio) of an
    #       affine calibration is kept. Ignored when a retouch is not allowed,
    #       or with a pixel size not above 0.
    #
    # @param metres_per_pixel   ground size of a pixel at the centre (> 0)
    # @param angle              rotation in degrees, clockwise on screen
    #
    def set_scale_rotation(self, metres_per_pixel, angle):
        if not self.can_retouch() or metres_per_pixel <= 0:
            return
        current_mpp, _ = self.scale_rotation()
        scale, _, shape = calibration.decompose(self._matrix)
        center = np.array(self.center_world())
        new_scale = scale * metres_per_pixel / current_mpp
        linear = calibration.recompose(new_scale, angle, shape)
        width, height = self.image_size()
        image_center = np.array([width / 2.0, height / 2.0])
        self._retouch(calibration.make_transform(linear, center - linear @ image_center))

    # ---------------------------------------------------------------- pairs

    ##
    #  \brief Start the entry of a new pair: next click on the image.
    #
    #       Any pending image point is dropped. Emits a hint message and
    #       changed. Refused without image or when merged.
    #
    # @return               True when the entry started
    #
    def begin_pair(self):
        if not self.can_edit_pairs():
            return False
        self._armed = True
        self._pending = None
        self._refresh_markers()
        self.message.emit(self.tr("Click a point on the image (Esc: cancel)."))
        self.changed.emit()
        return True

    ##
    #  \brief Start a pair at an image point (Ctrl + click shortcut).
    #
    #       Same as begin_pair() followed by a click on the image. During
    #       an entry, it replaces the image point.
    #
    # @param u              image abscissa, pixels
    # @param v              image ordinate, pixels
    # @return               True when the point was taken
    #
    def start_pair_at(self, u, v):
        if not self._armed and not self.begin_pair():
            return False
        return self.handle_image_click(u, v)

    ##
    #  \brief Handle a click on the image view during a pair entry.
    #
    #       A new click before the map click replaces the image point. A click
    #       outside the image is refused with a message.
    #
    # @param u              image abscissa of the click, pixels
    # @param v              image ordinate of the click, pixels
    # @return               True when the click was used
    #
    def handle_image_click(self, u, v):
        if not self._armed:
            return False
        if not self.contains_image(u, v):
            self.message.emit(self.tr("Outside the image: click on the image."))
            return False
        self._pending = (float(u), float(v))
        self._refresh_markers()
        self.message.emit(self.tr("Click the same place on the map (Esc: cancel)."))
        self.changed.emit()
        return True

    ##
    #  \brief Handle a click on the map: end a pair entry in progress.
    #
    #       The pending image point and the click make a new pair, and the
    #       transform is fitted again. Without an image point yet, only a
    #       hint message is emitted.
    #
    # @param x              world abscissa of the click
    # @param y              world ordinate of the click
    # @return               True when the click was used (a map click before
    #                       the image click is used, and only reported)
    #
    def handle_click(self, x, y):
        if not self._armed:
            return False
        if self._pending is None:
            self.message.emit(self.tr("Click the point on the image first (Esc: cancel)."))
            return True
        self._pairs.append((self._pending, (x, y)))
        self._armed = False
        self._pending = None
        self.message.emit(self._next_click_hint())
        self._pairs_changed()
        return True

    ##
    #  \brief Cancel a pair entry in progress.
    #
    #       The pending image point is dropped and the hint is reset. Does
    #       nothing when no entry is in progress.
    #
    def cancel_pair(self):
        if not self._armed:
            return
        self._armed = False
        self._pending = None
        self._refresh_markers()
        self.message.emit(self._next_click_hint())
        self.changed.emit()

    ##
    #  \brief Remove one pair.
    #
    #       The transform is fitted again from the other pairs. Ignored when
    #       the pairs are frozen or the index is out of range.
    #
    # @param index          pair index, [0, len(pairs) - 1]
    #
    def remove_pair(self, index):
        if not self.can_edit_pairs() or not 0 <= index < len(self._pairs):
            return
        del self._pairs[index]
        self._pairs_changed()

    ##
    #  \brief Remove every pair.
    #
    #       This also removes the transform. Ignored when the pairs are frozen.
    #
    def clear_pairs(self):
        if not self.can_edit_pairs():
            return
        self._pairs.clear()
        self._pairs_changed()

    ##
    #  \brief Return the fit error of the pairs.
    #
    #       The RMS residual is computed in world units, then converted to
    #       metres at the latitude of the image centre.
    #
    # @return               RMS residual in metres; None when not calibrated
    #
    def residual_metres(self):
        if len(self._pairs) < 2 or self._matrix is None:
            return None
        image_points = [pair[0] for pair in self._pairs]
        world_points = [pair[1] for pair in self._pairs]
        residual = calibration.rms_residual(self._matrix, image_points, world_points)
        _, center_y = self.center_world()
        return residual * calibration.metres_per_world_unit(center_y)

    # -------------------------------------------------------------- helpers

    ##
    #  \brief Return the hint for the next click in edit mode.
    #
    #       The text is translated and explains how to start a new pair.
    #
    # @return               hint text; empty without image or when merged
    #
    def _next_click_hint(self):
        if not self.can_edit_pairs():
            return ""
        return self.tr(
            "Press “Add pair” and click a point on the image (or just Ctrl + click it), "
            "then click the same place on the map."
        )

    ##
    #  \brief Apply a manually retouched transform.
    #
    #       Marks the transform as retouched, then replaces it.
    #
    # @param matrix         new 2×3 transform
    #
    def _retouch(self, matrix):
        self._manual = True
        self.set_transform(matrix)

    ##
    #  \brief Fit the transform again after a change of the pairs.
    #
    #       Fewer than two pairs remove the transform. Degenerate pairs
    #       (coincident or aligned points) remove it too, and are reported.
    #
    def _pairs_changed(self):
        self._manual = False
        matrix = None
        if len(self._pairs) >= 2:
            image_points = [pair[0] for pair in self._pairs]
            world_points = [pair[1] for pair in self._pairs]
            try:
                matrix = calibration.fit_transform(image_points, world_points)
            except (ValueError, np.linalg.LinAlgError) as error:
                reason = messages.translated(error)
                self.message.emit(self.tr("Calibration impossible: {0}").format(reason))
        self.set_transform(matrix)

    ##
    #  \brief Place the image on the map, or hide it there.
    #
    #       The item gets the current transform and Z value. It is shown only
    #       when visible, calibrated, and previewed or merged.
    #
    def _update_item(self):
        if self._item is None:
            return
        shown = self._visible and (self._preview or self._merged) and self._matrix is not None
        if self._matrix is not None:
            self._item.setTransform(to_qtransform(self._matrix))
        self._item.setZValue(Z_IMAGE_ABOVE if self._above else Z_IMAGE_BELOW)
        self._item.setVisible(shown)

    ##
    #  \brief Recreate the markers shown on the map.
    #
    #       In edit mode, the map points of the pairs are shown; their image
    #       points too while the image is on the map. Nothing is shown when
    #       merged, to keep the map clear for the track.
    #
    def _refresh_markers(self):
        for marker in self._markers:
            self._scene.removeItem(marker)
        self._markers = []
        if self._item is None or self._merged:
            return
        on_map = self.is_on_map()
        for number, (image_point, world_point) in enumerate(self._pairs, start=1):
            if on_map:
                image_world = self.image_to_world(*image_point)
                self._add_marker(IMAGE_MARKER_COLOR, f"{number}'", image_world)
            self._add_marker(MAP_MARKER_COLOR, str(number), world_point)

    ##
    #  \brief Add one marker to the map scene.
    #
    #       The marker is remembered, so that the next refresh removes it.
    #
    # @param color          marker colour
    # @param label          marker text
    # @param world_point    (x, y) world position
    #
    def _add_marker(self, color, label, world_point):
        marker = make_marker(color, label)
        marker.setPos(*world_point)
        self._scene.addItem(marker)
        self._markers.append(marker)

    ##
    #  \brief Drop the image and everything attached to it.
    #
    #       The display choices (visibility, above, advanced) are kept.
    #
    def _discard(self):
        self._armed = False
        self._pending = None
        self._pairs = []
        self._matrix = None
        self._manual = False
        self._preview = False
        self._merged = False
        if self._item is not None:
            self._scene.removeItem(self._item)
        self._item = None
        self._path = None
        self._refresh_markers()
