#!/usr/bin/env python3
# Make the screenshots of the README files, in English and in French.
#
# Usage: python3 tools/screenshots.py [OUTPUT_FOLDER]
#
# The images go to doc/screenshots/ by default. The windows are drawn
# offscreen: no display is needed. The hike, the points and the scanned map
# are examples made by this script; user settings and projects are never
# read. Map tiles, paths and elevations are downloaded, so the network is
# needed. Compile the translations first (tools/docker.sh tr).

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from hike import geo, i18n, profiler  # noqa: E402
from hike.app import setup_identity  # noqa: E402
from hike.main_window import MainWindow  # noqa: E402
from hike.qt import QtCore, QtGui, QtWidgets  # noqa: E402
from hike.track import OK, ROUTED, Mark  # noqa: E402

LANGUAGES = ("en", "fr")
WINDOW_SIZE = (1280, 860)
TIMEOUT = 120

# Example hike: from the Ceyssat pass to the top of the Puy de Dôme (France).
WAYPOINTS = (
    ((45.7637, 2.9553), Mark("Col de Ceyssat", "parking")),
    ((45.7690, 2.9610), None),
    ((45.7722, 2.9640), Mark("Puy de Dôme", "summit")),
)
POIS = (((45.7712, 2.9668), Mark("Panorama", "viewpoint")),)

SCAN_SIZE = (900, 1000)
SCAN_MARGIN = 170
SCAN_ANGLE = -4.0


##
#  \brief Run the event loop until a condition holds.
#
#       The condition must hold twice in a row, half a second apart, because
#       the downloads start a moment after the change that needs them.
#
# @param condition      function without argument, returning a bool
# @param what           what is awaited, for the error message
# @throws RuntimeError  when TIMEOUT seconds pass first
#
def wait_for(condition, what):
    limit = time.monotonic() + TIMEOUT
    held = None
    while time.monotonic() < limit:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.02)
        if not condition():
            held = None
        elif held is None:
            held = time.monotonic()
        elif time.monotonic() - held > 0.5:
            return
    raise RuntimeError(f"timeout while waiting for {what}")


##
#  \brief Wait until every visible tile is downloaded.
#
# @param window         MainWindow
#
def wait_for_tiles(window):
    wait_for(lambda: window.tile_loader.pending_count() == 0, "the map tiles")


##
#  \brief Draw the example hike and wait for its paths and its profile.
#
# @param window         MainWindow
# @throws RuntimeError  when a path or the elevations cannot be computed
#
def draw_track(window):
    track = window.track
    track.default_mode = ROUTED
    for index, (point, mark) in enumerate(WAYPOINTS):
        track.append(point)
        if mark is not None:
            track.set_mark(index, mark)
    for point, mark in POIS:
        track.add_poi(point, mark)
    wait_for(lambda: not track.pending_routes(), "the paths")
    if any(segment.status != OK for segment in track.segments()):
        raise RuntimeError("a path could not be computed")
    controller = window.profile_controller
    wait_for(lambda: controller.state in (profiler.READY, profiler.FAILED), "the elevations")
    if controller.state == profiler.FAILED:
        raise RuntimeError("the elevations could not be read")


##
#  \brief Draw an old-looking map of the hike, slightly rotated.
#
#       The map shows the path, its ends and invented contour lines. Its
#       transform is known, so exact calibration pairs come with it.
#
# @param window         MainWindow holding the example hike
# @param path           PNG file to write
# @return               list of ((u, v), (x, y)): image pixel, world point
#
def draw_scan(window, path):
    line = [
        geo.latlon_to_world(*point)
        for segment in window.track.segments()
        for point in segment.geometry
    ]
    xs = [x for x, _y in line]
    ys = [y for _x, y in line]
    width, height = SCAN_SIZE
    scale = min(
        (width - 2 * SCAN_MARGIN) / (max(xs) - min(xs)),
        (height - 2 * SCAN_MARGIN) / (max(ys) - min(ys)),
    )
    transform = QtGui.QTransform()
    transform.translate(width / 2, height / 2)
    transform.rotate(SCAN_ANGLE)
    transform.scale(scale, scale)
    transform.translate(-(min(xs) + max(xs)) / 2, -(min(ys) + max(ys)) / 2)

    pixels = [transform.map(QtCore.QPointF(x, y)) for x, y in line]
    start, summit = pixels[0], pixels[-1]

    image = QtGui.QImage(width, height, QtGui.QImage.Format.Format_RGB32)
    image.fill(QtGui.QColor("#f3e7c9"))
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

    painter.setPen(QtGui.QPen(QtGui.QColor("#c49a6c"), 2))
    for ring in range(1, 14):
        painter.drawEllipse(summit, 62.0 * ring, 50.0 * ring)

    pen = QtGui.QPen(QtGui.QColor("#5b3a1e"), 5)
    pen.setStyle(QtCore.Qt.PenStyle.DashLine)
    painter.setPen(pen)
    painter.drawPolyline(QtGui.QPolygonF(pixels))

    painter.setPen(QtGui.QPen(QtGui.QColor("#2d1d0f"), 3))
    painter.setBrush(QtGui.QColor("#a63d2f"))
    font = QtGui.QFont("DejaVu Serif")
    font.setPixelSize(34)
    font.setItalic(True)
    painter.setFont(font)
    for point, name in ((start, "Col de Ceyssat"), (summit, "Puy de Dôme")):
        painter.drawEllipse(point, 10.0, 10.0)
        # Names stay inside the frame: on the left of a point near the right.
        left = 20.0
        if point.x() > width / 2:
            left = -20.0 - painter.fontMetrics().boundingRect(name).width()
        painter.drawText(point + QtCore.QPointF(left, -18.0), name)

    painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    painter.setPen(QtGui.QPen(QtGui.QColor("#5b3a1e"), 4))
    painter.drawRect(24, 24, width - 48, height - 48)
    painter.end()
    if not image.save(str(path)):
        raise RuntimeError(f"cannot write {path}")

    world = [line[0], line[len(line) // 2], line[-1]]
    pairs = []
    for x, y in world:
        pixel = transform.map(QtCore.QPointF(x, y))
        pairs.append(((pixel.x(), pixel.y()), (x, y)))
    return pairs


##
#  \brief Save the window as a PNG file.
#
# @param window         MainWindow
# @param path           PNG file to write
#
def save(window, path):
    window.statusBar().clearMessage()
    wait_for_tiles(window)
    if not window.grab().save(str(path)):
        raise RuntimeError(f"cannot write {path}")
    print(path)


##
#  \brief Make the images of one language.
#
#       Writes track-LANGUAGE.png (track, points and profile) and
#       scan-LANGUAGE.png (scanned map beside the map).
#
# @param language       "en" or "fr"
# @param output         existing output folder
#
def make_screenshots(language, output):
    app = QtWidgets.QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    setup_identity(app)
    QtCore.QLocale.setDefault(QtCore.QLocale(language))
    if language != i18n.ENGLISH and not i18n.has_translation(language):
        raise RuntimeError("translations not compiled: run tools/docker.sh tr")
    app.hike_translators = i18n.install_translators(app, language)

    with tempfile.TemporaryDirectory(prefix="hike-screenshots-") as folder:
        settings = QtCore.QSettings(
            str(Path(folder) / "Hike.conf"), QtCore.QSettings.Format.IniFormat
        )
        window = MainWindow(settings=settings)
        window.image_panel.hide()
        window.resize(*WINDOW_SIZE)
        window.show()
        try:
            window.go_to(*WAYPOINTS[1][0], 15)
            draw_track(window)
            window.frame_track()
            save(window, output / f"track-{language}.png")

            scan = Path(folder) / "scan.png"
            pairs = draw_scan(window, scan)
            window.profile_dock.hide()
            if not window.underlay.restore(str(scan), pairs):
                raise RuntimeError("the scanned map could not be loaded")
            window.image_panel.show()
            QtWidgets.QApplication.processEvents()
            window._share_splitter()
            QtWidgets.QApplication.processEvents()
            window.image_view.fit()
            window.frame_track()
            save(window, output / f"scan-{language}.png")
        finally:
            window._mark_saved()
            window.close()


##
#  \brief Make every image, one process per language.
#
#       A process holds a single QApplication, hence a single language.
#
# @return               exit code
#
def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--language":
        make_screenshots(sys.argv[2], Path(sys.argv[3]))
        return 0
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "doc" / "screenshots"
    output.mkdir(parents=True, exist_ok=True)
    for language in LANGUAGES:
        command = [sys.executable, __file__, "--language", language, str(output)]
        if subprocess.run(command, check=False).returncode:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
