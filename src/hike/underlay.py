# Underlay image: a picture shown below the map tiles and calibrated onto
# the map (requirements F7 to F13, decision D2).
#
# The image lives in the map scene, placed by a transform from image pixels
# to world coordinates (see hike.calibration). It therefore follows the map
# when it is panned or zoomed.

from pathlib import Path

import numpy as np

from hike import calibration
from hike.qt import QtCore, QtGui, QtWidgets, Signal

Qt = QtCore.Qt

# Stacking order: image below every tile layer, markers above them.
Z_IMAGE = -100.0
Z_MARKERS = 10.0
# Initial size of a loaded image, as a fraction of the visible area.
INITIAL_FILL = 0.8
# Marker half size, screen pixels.
MARKER_SIZE = 7
IMAGE_MARKER_COLOR = "#d62728"
MAP_MARKER_COLOR = "#1f77b4"

# Steps of the two-click pair entry.
PICK_NONE = 0
PICK_IMAGE = 1
PICK_MAP = 2


##
#  \brief Create a numbered cross marker with a constant screen size.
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
#  \brief Convert a 2×3 transform to a QTransform.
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
#       Pairs of control points are entered in two clicks: first on the
#       image, then on the map. From two pairs on, the transform is fitted
#       again after every change of the pairs.
#
class UnderlayImage(QtCore.QObject):
    ## Emitted after any change: image, transform, visibility, lock, pairs.
    changed = Signal()
    ## Emitted with a short message describing the next expected click.
    message = Signal(str)

    ##
    #  \brief Create an empty underlay for a scene.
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
        self._locked = False
        self._pairs = []
        self._pick_step = PICK_NONE
        self._pending = None
        self._markers = []

    # ----------------------------------------------------------------- state

    ##
    #  \brief Tell whether an image is loaded.
    #
    # @return               True when an image is loaded
    #
    def has_image(self):
        return self._item is not None

    ##
    #  \brief Return the path of the loaded image.
    #
    # @return               Path, or None without image
    #
    def path(self):
        return self._path

    ##
    #  \brief Return the image size.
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
    # @return               copy of the 2×3 transform, or None without image
    #
    def transform(self):
        return None if self._matrix is None else self._matrix.copy()

    ##
    #  \brief Tell whether the image is locked onto the map.
    #
    # @return               True when locked
    #
    def is_locked(self):
        return self._locked

    ##
    #  \brief Tell whether the image is shown.
    #
    # @return               True when an image is loaded and visible
    #
    def is_visible(self):
        return self._item is not None and self._item.isVisible()

    ##
    #  \brief Tell whether the image can be modified.
    #
    # @return               True when an image is loaded and not locked
    #
    def is_editable(self):
        return self._item is not None and not self._locked

    ##
    #  \brief Return the control point pairs.
    #
    # @return               list of ((u, v), (x, y)) tuples: image pixel,
    #                       world point
    #
    def pairs(self):
        return list(self._pairs)

    ##
    #  \brief Return the current step of the pair entry.
    #
    # @return               PICK_NONE, PICK_IMAGE or PICK_MAP
    #
    def pick_step(self):
        return self._pick_step

    # ----------------------------------------------------------- image life

    ##
    #  \brief Load an image and place it over the visible area.
    #
    #       Any previous image and its pairs are dropped. The image is
    #       centred on the visible area and fills INITIAL_FILL of it,
    #       without rotation.
    #
    # @param path           image file (PNG, JPEG…)
    # @param view_rect      visible world rectangle (left, top, right, bottom)
    # @return               True on success, False when the file is unreadable
    #
    def load(self, path, view_rect):
        pixmap = QtGui.QPixmap(str(path))
        if pixmap.isNull():
            return False
        self._discard()
        item = QtWidgets.QGraphicsPixmapItem(pixmap)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setZValue(Z_IMAGE)
        self._scene.addItem(item)
        self._item = item
        self._path = Path(path)
        self._locked = False

        left, top, right, bottom = view_rect
        width, height = pixmap.width(), pixmap.height()
        scale = INITIAL_FILL * min((right - left) / width, (bottom - top) / height)
        center_x, center_y = (left + right) / 2.0, (top + bottom) / 2.0
        translation = (center_x - scale * width / 2.0, center_y - scale * height / 2.0)
        self.set_transform(calibration.make_transform([[scale, 0], [0, scale]], translation))
        return True

    ##
    #  \brief Remove the image, its pairs and its markers.
    #
    def remove(self):
        self._discard()
        self.changed.emit()

    ##
    #  \brief Show or hide the image.
    #
    # @param visible        True to show the image
    #
    def set_visible(self, visible):
        if self._item is not None:
            self._item.setVisible(bool(visible))
            self.changed.emit()

    ##
    #  \brief Lock or unlock the image onto the map.
    #
    #       Locking cancels a pair entry in progress.
    #
    # @param locked         True to forbid any change of the calibration
    #
    def set_locked(self, locked):
        if self._item is None:
            return
        self._locked = bool(locked)
        if self._locked:
            self.cancel_pair()
        self.changed.emit()

    # ------------------------------------------------------------ transform

    ##
    #  \brief Replace the transform.
    #
    # @param matrix         2×3 transform (image → world), invertible
    #
    def set_transform(self, matrix):
        if self._item is None:
            return
        self._matrix = np.array(matrix, dtype=float)
        self._item.setTransform(to_qtransform(self._matrix))
        self._refresh_markers()
        self.changed.emit()

    ##
    #  \brief Convert an image point to world coordinates.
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
    # @return               (x, y) world coordinates
    #
    def center_world(self):
        width, height = self.image_size()
        return self.image_to_world(width / 2.0, height / 2.0)

    ##
    #  \brief Move the image.
    #
    # @param dx             horizontal move, world units
    # @param dy             vertical move, world units
    #
    def translate(self, dx, dy):
        if not self.is_editable():
            return
        matrix = self._matrix.copy()
        matrix[:, 2] += (dx, dy)
        self.set_transform(matrix)

    ##
    #  \brief Scale and rotate the image around a world point.
    #
    # @param factor         scale factor (> 0)
    # @param angle          rotation in degrees, clockwise on screen
    # @param x              world abscissa of the fixed point
    # @param y              world ordinate of the fixed point
    #
    def scale_rotate_about(self, factor, angle, x, y):
        if not self.is_editable() or factor <= 0:
            return
        linear = calibration.recompose(factor, angle, np.eye(2))
        pivot = np.array([x, y])
        around = calibration.make_transform(linear, pivot - linear @ pivot)
        self.set_transform(calibration.compose(around, self._matrix))

    ##
    #  \brief Return the scale and rotation of the image.
    #
    # @return               (metres per pixel at the image centre, rotation
    #                       in degrees); None without image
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
    #       The shape (shear, aspect ratio) of an affine calibration is kept.
    #
    # @param metres_per_pixel   ground size of a pixel at the centre (> 0)
    # @param angle              rotation in degrees, clockwise on screen
    #
    def set_scale_rotation(self, metres_per_pixel, angle):
        if not self.is_editable() or metres_per_pixel <= 0:
            return
        current_mpp, _ = self.scale_rotation()
        scale, _, shape = calibration.decompose(self._matrix)
        center = np.array(self.center_world())
        new_scale = scale * metres_per_pixel / current_mpp
        linear = calibration.recompose(new_scale, angle, shape)
        width, height = self.image_size()
        image_center = np.array([width / 2.0, height / 2.0])
        self.set_transform(calibration.make_transform(linear, center - linear @ image_center))

    # ---------------------------------------------------------------- pairs

    ##
    #  \brief Start the entry of a new pair: next click on the image.
    #
    # @return               True when the entry started
    #
    def begin_pair(self):
        if not self.is_editable():
            return False
        self._pending = None
        self._pick_step = PICK_IMAGE
        self._refresh_markers()
        self.message.emit(self.tr("Click the point on the image."))
        self.changed.emit()
        return True

    ##
    #  \brief Cancel a pair entry in progress.
    #
    def cancel_pair(self):
        if self._pick_step == PICK_NONE:
            return
        self._pick_step = PICK_NONE
        self._pending = None
        self._refresh_markers()
        self.message.emit("")
        self.changed.emit()

    ##
    #  \brief Handle a click on the map during a pair entry.
    #
    # @param x              world abscissa of the click
    # @param y              world ordinate of the click
    # @return               True when the click was used
    #
    def handle_click(self, x, y):
        if self._pick_step == PICK_IMAGE:
            u, v = self.world_to_image(x, y)
            width, height = self.image_size()
            if not (0 <= u <= width and 0 <= v <= height):
                self.message.emit(self.tr("Outside the image: click on the image."))
                return True
            self._pending = (u, v)
            self._pick_step = PICK_MAP
            self._refresh_markers()
            self.message.emit(self.tr("Click the same place on the map."))
            self.changed.emit()
            return True
        if self._pick_step == PICK_MAP:
            self._pairs.append((self._pending, (x, y)))
            self._pick_step = PICK_NONE
            self._pending = None
            self.message.emit("")
            self._pairs_changed()
            return True
        return False

    ##
    #  \brief Remove one pair.
    #
    # @param index          pair index, [0, len(pairs) - 1]
    #
    def remove_pair(self, index):
        if not self.is_editable() or not 0 <= index < len(self._pairs):
            return
        del self._pairs[index]
        self._pairs_changed()

    ##
    #  \brief Remove every pair.
    #
    def clear_pairs(self):
        if not self.is_editable():
            return
        self._pairs.clear()
        self._pairs_changed()

    ##
    #  \brief Return the fit error of the pairs.
    #
    # @return               RMS residual in metres; None with fewer than two
    #                       pairs
    #
    def residual_metres(self):
        if len(self._pairs) < 2:
            return None
        image_points = [pair[0] for pair in self._pairs]
        world_points = [pair[1] for pair in self._pairs]
        residual = calibration.rms_residual(self._matrix, image_points, world_points)
        _, center_y = self.center_world()
        return residual * calibration.metres_per_world_unit(center_y)

    # -------------------------------------------------------------- helpers

    ##
    #  \brief Fit the transform again after a change of the pairs.
    #
    #       Degenerate pairs (coincident or aligned points) leave the
    #       transform unchanged and are reported.
    #
    def _pairs_changed(self):
        if len(self._pairs) >= 2:
            image_points = [pair[0] for pair in self._pairs]
            world_points = [pair[1] for pair in self._pairs]
            try:
                self.set_transform(calibration.fit_transform(image_points, world_points))
                return
            except (ValueError, np.linalg.LinAlgError) as error:
                self.message.emit(self.tr("Calibration impossible: {0}").format(error))
        self._refresh_markers()
        self.changed.emit()

    ##
    #  \brief Recreate the markers of the pairs and of the pending point.
    #
    #       Image markers follow the image: their world position is computed
    #       from the current transform.
    #
    def _refresh_markers(self):
        for marker in self._markers:
            self._scene.removeItem(marker)
        self._markers = []
        if self._matrix is None:
            return
        for number, (image_point, world_point) in enumerate(self._pairs, start=1):
            self._add_marker(IMAGE_MARKER_COLOR, f"{number}'", self.image_to_world(*image_point))
            self._add_marker(MAP_MARKER_COLOR, str(number), world_point)
        if self._pending is not None:
            label = f"{len(self._pairs) + 1}'"
            self._add_marker(IMAGE_MARKER_COLOR, label, self.image_to_world(*self._pending))

    ##
    #  \brief Add one marker to the scene.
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
    def _discard(self):
        self._pick_step = PICK_NONE
        self._pending = None
        self._pairs = []
        self._matrix = None
        self._refresh_markers()
        if self._item is not None:
            self._scene.removeItem(self._item)
        self._item = None
        self._path = None
        self._locked = False
