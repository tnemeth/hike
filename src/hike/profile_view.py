# Elevation profile panel.
#
# ProfileView draws an elevation.Profile: elevation against distance, with
# round axis ticks and a numbered line at each waypoint; a marked waypoint
# gets a solid line and its name. Hovering the curve
# shows the distance and elevation under the mouse and reports the position,
# so that the map can mark it.

import math

from hike.elevation import ATTRIBUTION
from hike.map_view import _event_pos
from hike.profiler import EMPTY, FAILED, LOADING, READY
from hike.qt import QtCore, QtGui, QtWidgets, Signal
from hike.track_layer import LINE_COLOR

Qt = QtCore.Qt

# Space around the plot, pixels: the left margin also fits the labels.
MARGIN_TOP = 18
MARGIN_RIGHT = 12
MARGIN_BOTTOM = 22
MARGIN_LEFT = 8
# Wished tick counts on each axis.
ELEVATION_TICKS = 4
DISTANCE_TICKS = 10
# Smallest elevation range shown, metres: a flat track is not magnified.
MIN_ELEVATION_SPAN = 20.0
FILL_ALPHA = 70
GRID_ALPHA = 60
WAYPOINT_COLOR = "#7f7f7f"
# Line of a marked waypoint, and widest label beside it, pixels.
MARK_COLOR = "#333333"
MARK_LABEL_WIDTH = 160


##
#  \brief Return a round step close to span / count.
#
#       The step is 1, 2 or 5 times a power of ten.
#
# @param span           range to divide, > 0
# @param count          wished number of steps, >= 1
# @return               step
#
def nice_step(span, count):
    raw = span / count
    power = 10.0 ** math.floor(math.log10(raw))
    for factor in (1.0, 2.0, 5.0):
        if raw <= factor * power:
            return factor * power
    return 10.0 * power


##
#  \brief Return the round ticks covering a range.
#
#       The range is widened to the enclosing multiples of the step.
#
# @param low            lowest value
# @param high           highest value, >= low
# @param count          wished number of steps
# @param min_span       smallest span of the result, > 0
# @return               (start, end, step), start and end multiples of step
#
def axis_range(low, high, count, min_span):
    if high - low < min_span:
        middle = (low + high) / 2.0
        low, high = middle - min_span / 2.0, middle + min_span / 2.0
    step = nice_step(high - low, count)
    return math.floor(low / step) * step, math.ceil(high / step) * step, step


##
#  \brief Return the multiples of a step between two values.
#
# @param start          first value, a multiple of step
# @param end            last value
# @param step           step, > 0
# @return               list of values
#
def ticks(start, end, step):
    count = int(round((end - start) / step))
    return [start + index * step for index in range(count + 1) if start + index * step <= end]


##
#  \brief Shows the elevation profile of the track.
#
#       Without profile, a text tells why: too few waypoints, data loading or
#       unavailable.
#
class ProfileView(QtWidgets.QWidget):
    ## Emitted with (lat, lon) while the mouse hovers the profile.
    hovered = Signal(float, float)
    ## Emitted when the mouse leaves the profile.
    left = Signal()

    ##
    #  \brief Create an empty panel.
    #
    # @param parent         parent widget
    #
    def __init__(self, parent=None):
        super().__init__(parent)
        ## Profile shown (elevation.Profile), or None.
        self.profile = None
        ## State of the profile: profiler EMPTY, LOADING, READY or FAILED.
        self.state = EMPTY
        ## Label of each waypoint, or None for an unmarked one.
        self.marks = []
        self._hover = None
        self.setMouseTracking(True)
        self.setMinimumHeight(100)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding
        )

    ##
    #  \brief Return the preferred size: wide and low.
    #
    # @return               QSize
    #
    def sizeHint(self):
        return QtCore.QSize(600, 160)

    ##
    #  \brief Show another profile.
    #
    #       The hover is dropped, since the old distances mean nothing now.
    #
    # @param profile        elevation.Profile, or None
    #
    def set_profile(self, profile):
        self.profile = profile
        self._clear_hover()
        self.update()

    ##
    #  \brief Change the labels of the marked waypoints.
    #
    # @param marks          label of each waypoint, or None for an unmarked
    #                       one, in track order
    #
    def set_marks(self, marks):
        marks = list(marks)
        if marks != self.marks:
            self.marks = marks
            self.update()

    ##
    #  \brief Return the text shown beside a waypoint line.
    #
    #       A marked waypoint shows "number · label"; an unmarked one its
    #       number only.
    #
    # @param number         waypoint number, from 1
    # @return               (text, True when the waypoint is marked)
    #
    def waypoint_text(self, number):
        label = self.marks[number - 1] if number <= len(self.marks) else None
        if label is None:
            return str(number), False
        return f"{number} · {label}", True

    ##
    #  \brief Change the state, which chooses the text shown without profile.
    #
    # @param state          EMPTY, LOADING, READY or FAILED
    #
    def set_state(self, state):
        self.state = state
        self.update()

    ##
    #  \brief Return the text shown instead of the profile.
    #
    # @return               text, or "" when a profile is shown
    #
    def message(self):
        if self.profile is not None:
            return ""
        if self.state == LOADING:
            return self.tr("Loading elevation data…")
        if self.state == FAILED:
            return self.tr("Elevation data unavailable.")
        if self.state == READY:
            return ""
        return self.tr("Add at least two waypoints to see the elevation profile.")

    ##
    #  \brief Return the distance under the mouse, or None.
    #
    # @return               distance from the start, metres
    #
    def hover_distance(self):
        return self._hover

    ##
    #  \brief Return the hover label: distance and elevation.
    #
    # @param distance       distance from the start, metres
    # @return               text such as "3.2 km · 1,245 m", in the locale
    #
    def hover_text(self, distance):
        _lat, _lon, height = self.profile.at(distance)
        locale = QtCore.QLocale()
        if self.profile.length < 1000.0:
            where = f"{locale.toString(float(round(distance)), 'f', 0)} m"
        else:
            where = f"{locale.toString(distance / 1000.0, 'f', 1)} km"
        return f"{where} · {locale.toString(float(round(height)), 'f', 0)} m"

    # ---------------------------------------------------------------- events

    ##
    #  \brief Draw the profile, or the state text.
    #
    # @param event          paint event
    #
    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        painter.fillRect(self.rect(), palette.color(QtGui.QPalette.ColorRole.Base))
        text = self.message()
        if text or self.profile is None:
            painter.setPen(palette.color(QtGui.QPalette.ColorRole.PlaceholderText))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)
        else:
            self._draw_profile(painter, palette)
        self._draw_attribution(painter, palette)
        painter.end()

    ##
    #  \brief Follow the mouse along the profile.
    #
    #       Inside the plot, the hover line moves and hovered is emitted with
    #       the position on the track.
    #
    # @param event          mouse event
    #
    def mouseMoveEvent(self, event):
        plot = self._plot_rect()
        x = _event_pos(event).x()
        if self.profile is None or not plot.left() <= x <= plot.right():
            self._clear_hover()
            return
        distance = (x - plot.left()) / plot.width() * self.profile.length
        self._hover = distance
        lat, lon, _height = self.profile.at(distance)
        self.update()
        self.hovered.emit(lat, lon)

    ##
    #  \brief Drop the hover when the mouse leaves the panel.
    #
    # @param event          leave event
    #
    def leaveEvent(self, event):
        self._clear_hover()
        super().leaveEvent(event)

    # ---------------------------------------------------------------- drawing

    ##
    #  \brief Remove the hover line and tell the map.
    #
    def _clear_hover(self):
        if self._hover is not None:
            self._hover = None
            self.update()
            self.left.emit()

    ##
    #  \brief Return the elevation axis: lowest, highest and step.
    #
    # @return               (low, high, step), metres
    #
    def _elevation_axis(self):
        return axis_range(
            self.profile.minimum, self.profile.maximum, ELEVATION_TICKS, MIN_ELEVATION_SPAN
        )

    ##
    #  \brief Return the elevation label of a tick.
    #
    # @param value          elevation, metres
    # @return               text such as "1,200 m", in the locale
    #
    def _elevation_label(self, value):
        return f"{QtCore.QLocale().toString(float(value), 'f', 0)} m"

    ##
    #  \brief Return the rectangle of the plot, inside the axis labels.
    #
    # @return               QRectF
    #
    def _plot_rect(self):
        left = MARGIN_LEFT
        if self.profile is not None:
            low, high, step = self._elevation_axis()
            metrics = self.fontMetrics()
            widest = max(
                metrics.horizontalAdvance(self._elevation_label(value))
                for value in ticks(low, high, step)
            )
            left += widest + 6
        return QtCore.QRectF(
            left,
            MARGIN_TOP,
            max(1.0, self.width() - left - MARGIN_RIGHT),
            max(1.0, self.height() - MARGIN_TOP - MARGIN_BOTTOM),
        )

    ##
    #  \brief Draw the axes, the waypoints, the curve and the hover.
    #
    # @param painter        QPainter on the widget
    # @param palette        widget palette
    #
    def _draw_profile(self, painter, palette):
        profile = self.profile
        plot = self._plot_rect()
        low, high, step = self._elevation_axis()
        length = max(profile.length, 1.0)

        def x_of(distance):
            return plot.left() + distance / length * plot.width()

        def y_of(height):
            return plot.bottom() - (height - low) / (high - low) * plot.height()

        text_color = palette.color(QtGui.QPalette.ColorRole.Text)
        grid = QtGui.QColor(text_color)
        grid.setAlpha(GRID_ALPHA)
        metrics = self.fontMetrics()

        # Elevation grid and labels.
        for value in ticks(low, high, step):
            y = y_of(value)
            painter.setPen(QtGui.QPen(grid, 1))
            painter.drawLine(QtCore.QPointF(plot.left(), y), QtCore.QPointF(plot.right(), y))
            label = self._elevation_label(value)
            painter.setPen(text_color)
            painter.drawText(
                QtCore.QPointF(
                    plot.left() - 6 - metrics.horizontalAdvance(label),
                    y + metrics.ascent() / 2.0 - 1,
                ),
                label,
            )

        # Distance labels.
        in_km = profile.length >= 1000.0
        unit = 1000.0 if in_km else 1.0
        d_step = nice_step(length / unit, DISTANCE_TICKS) * unit
        decimals = max(0, -int(math.floor(math.log10(d_step / unit)))) if in_km else 0
        locale = QtCore.QLocale()
        for value in ticks(0.0, profile.length, d_step):
            x = x_of(value)
            painter.setPen(QtGui.QPen(grid, 1))
            painter.drawLine(QtCore.QPointF(x, plot.bottom()), QtCore.QPointF(x, plot.bottom() + 3))
            number = locale.toString(value / unit, "f", decimals)
            label = f"{number} km" if in_km else f"{number} m"
            width = metrics.horizontalAdvance(label)
            left = min(max(x - width / 2.0, 0.0), self.width() - width)
            painter.setPen(text_color)
            painter.drawText(QtCore.QPointF(left, plot.bottom() + 4 + metrics.ascent()), label)

        # Waypoints: dashed vertical lines, numbered from 1 beside their top.
        # Marked waypoints: solid lines, with their label.
        dash = QtGui.QPen(QtGui.QColor(WAYPOINT_COLOR), 1, Qt.PenStyle.DashLine)
        solid = QtGui.QPen(QtGui.QColor(MARK_COLOR), 1.5)
        for number, distance in enumerate(profile.waypoints, start=1):
            x = x_of(distance)
            label, marked = self.waypoint_text(number)
            painter.setPen(solid if marked else dash)
            painter.drawLine(QtCore.QPointF(x, plot.top()), QtCore.QPointF(x, plot.bottom()))
            label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, MARK_LABEL_WIDTH)
            width = metrics.horizontalAdvance(label)
            left = x + 3 if x + 3 + width <= plot.right() else x - 3 - width
            painter.setPen(text_color)
            painter.drawText(QtCore.QPointF(left, plot.top() + metrics.ascent()), label)

        # Curve and filled area.
        curve = QtGui.QPainterPath()
        curve.moveTo(x_of(profile.distances[0]), y_of(profile.elevations[0]))
        for distance, height in zip(profile.distances[1:], profile.elevations[1:], strict=True):
            curve.lineTo(x_of(distance), y_of(height))
        area = QtGui.QPainterPath(curve)
        area.lineTo(x_of(profile.distances[-1]), plot.bottom())
        area.lineTo(x_of(profile.distances[0]), plot.bottom())
        area.closeSubpath()
        fill = QtGui.QColor(LINE_COLOR)
        fill.setAlpha(FILL_ALPHA)
        painter.fillPath(area, fill)
        pen = QtGui.QPen(QtGui.QColor(LINE_COLOR), 2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(curve)

        if self._hover is not None:
            self._draw_hover(painter, palette, plot, x_of, y_of)

    ##
    #  \brief Draw the hover line, its point and its label.
    #
    # @param painter        QPainter on the widget
    # @param palette        widget palette
    # @param plot           plot rectangle
    # @param x_of           distance → abscissa
    # @param y_of           elevation → ordinate
    #
    def _draw_hover(self, painter, palette, plot, x_of, y_of):
        _lat, _lon, height = self.profile.at(self._hover)
        x, y = x_of(self._hover), y_of(height)
        text_color = palette.color(QtGui.QPalette.ColorRole.Text)
        painter.setPen(QtGui.QPen(text_color, 1))
        painter.drawLine(QtCore.QPointF(x, plot.top()), QtCore.QPointF(x, plot.bottom()))
        painter.setBrush(palette.color(QtGui.QPalette.ColorRole.Base))
        painter.setPen(QtGui.QPen(QtGui.QColor(LINE_COLOR), 2))
        painter.drawEllipse(QtCore.QPointF(x, y), 4.0, 4.0)

        label = self.hover_text(self._hover)
        metrics = self.fontMetrics()
        box = QtCore.QRectF(
            0, 0, metrics.horizontalAdvance(label) + 10, metrics.height() + 4
        )
        left = x + 8 if x + 8 + box.width() <= plot.right() else x - 8 - box.width()
        box.moveTo(left, plot.top() + 2)
        painter.setPen(QtGui.QPen(text_color, 1))
        painter.setBrush(palette.color(QtGui.QPalette.ColorRole.ToolTipBase))
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(palette.color(QtGui.QPalette.ColorRole.ToolTipText))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

    ##
    #  \brief Write the source of the elevation data in the top right corner.
    #
    # @param painter        QPainter on the widget
    # @param palette        widget palette
    #
    def _draw_attribution(self, painter, palette):
        font = QtGui.QFont(self.font())
        font.setPointSizeF(max(6.0, font.pointSizeF() * 0.8))
        painter.setFont(font)
        painter.setPen(palette.color(QtGui.QPalette.ColorRole.PlaceholderText))
        text = self.tr("Elevation: {0}").format(ATTRIBUTION)
        rect = QtCore.QRectF(self.rect()).adjusted(0, 1, -MARGIN_RIGHT, 0)
        painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, text)
