# Main application window.

import tempfile

from hike import __version__
from hike.dialogs import GoToDialog
from hike.geocoder import PlaceSearch
from hike.image_editor import ImageEditor
from hike.image_panel import ImagePanel
from hike.image_view import ImageView
from hike.map_view import MapView
from hike.qt import (
    BINDING_VERSION,
    QT_API,
    QT_VERSION,
    QAction,
    QtCore,
    QtGui,
    QtWidgets,
    QUndoStack,
)
from hike.tiles import TileCache, TileLoader
from hike.track import Track, format_length
from hike.track_layer import TrackEditor, TrackLayer
from hike.underlay import UnderlayImage

# Zoom level used when a search result has no bounding box.
PLACE_ZOOM = 14
# Map opacity applied when an image is loaded over an opaque map, percent.
IMAGE_MAP_OPACITY = 50

# Settings keys of the start position (D13).
START_LAT_KEY = "start/lat"
START_LON_KEY = "start/lon"
START_ZOOM_KEY = "start/zoom"


##
#  \brief Main window: menus, toolbar, map view and status bar.
#
class MainWindow(QtWidgets.QMainWindow):
    ##
    #  \brief Build the window.
    #
    #       Without a project, tiles go to a temporary cache deleted when the
    #       window closes (D8). The map opens on the saved start position,
    #       if any (D13).
    #
    # @param tile_loader    TileLoader to use; None creates one downloading
    #                       OSM tiles into a temporary cache
    # @param place_search   PlaceSearch to use; None queries Nominatim
    # @param settings       QSettings holding the start position; None uses
    #                       the application settings
    # @param parent         parent widget, or None for a top-level window
    #
    def __init__(self, tile_loader=None, place_search=None, settings=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Hike")
        self.resize(1024, 768)
        self.settings = settings if settings is not None else QtCore.QSettings()

        self._temp_cache = None
        if tile_loader is None:
            self._temp_cache = tempfile.TemporaryDirectory(prefix="hike-tiles-")
            tile_loader = TileLoader(TileCache(self._temp_cache.name), parent=self)
        self.tile_loader = tile_loader
        self.place_search = place_search or PlaceSearch(parent=self)
        self.place_search.finished.connect(self._on_places_found)
        self.place_search.failed.connect(self._on_search_failed)

        self.map_view = MapView(self.tile_loader, self)
        self.underlay = UnderlayImage(self.map_view.scene(), self)
        self.image_view = ImageView(self.underlay, self)
        self.image_view.clicked.connect(self.underlay.handle_image_click)
        self.image_view.ctrl_clicked.connect(self.underlay.start_pair_at)
        self.image_view.hide()
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal, self)
        self.splitter.addWidget(self.map_view)
        self.splitter.addWidget(self.image_view)
        self.splitter.setChildrenCollapsible(False)
        self.setCentralWidget(self.splitter)
        self.underlay.image_changed.connect(self._share_splitter)

        self.image_editor = ImageEditor(self.underlay)
        self.image_panel = ImagePanel(self.underlay, self.map_view, self)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, self.image_panel)
        self._image_was_on_map = False

        self.track = Track()
        self.undo_stack = QUndoStack(self)
        self.track_layer = TrackLayer(self.track, self.map_view.scene(), self)
        self.track_editor = TrackEditor(self.track, self.undo_stack, self.map_view, self)
        self.map_view.clicked.connect(self._on_map_clicked)
        self.map_view.right_clicked.connect(self.track_editor.right_click)
        self.map_view.press_handler = self._on_map_pressed
        self.map_view.hover_handler = self._on_map_hovered

        self._create_actions()
        self._create_menus()
        self._create_toolbar()
        self._create_status_bar()
        self.underlay.changed.connect(self._update_image_actions)
        self._update_image_actions()
        self.track.subscribe(self._on_track_changed)
        self._on_track_changed()
        self.go_to_start_position()
        self.map_view.setFocus()

    # ------------------------------------------------------------ interface

    ##
    #  \brief Create the window actions.
    #
    def _create_actions(self):
        self.quit_action = QAction(self.tr("&Quit"), self)
        self.quit_action.setShortcut(QtGui.QKeySequence.StandardKey.Quit)
        self.quit_action.triggered.connect(self.close)

        self.zoom_in_action = QAction(self.tr("Zoom &in"), self)
        self.zoom_in_action.setShortcut(QtGui.QKeySequence.StandardKey.ZoomIn)
        self.zoom_in_action.triggered.connect(self.map_view.zoom_in)

        self.zoom_out_action = QAction(self.tr("Zoom &out"), self)
        self.zoom_out_action.setShortcut(QtGui.QKeySequence.StandardKey.ZoomOut)
        self.zoom_out_action.triggered.connect(self.map_view.zoom_out)

        self.go_to_action = QAction(self.tr("&Go to coordinates…"), self)
        self.go_to_action.setShortcut(QtGui.QKeySequence("Ctrl+G"))
        self.go_to_action.triggered.connect(self.show_go_to_dialog)

        self.go_to_start_action = QAction(self.tr("Go to &start position"), self)
        self.go_to_start_action.setShortcut(QtGui.QKeySequence("Alt+Home"))
        self.go_to_start_action.triggered.connect(self.go_to_start_position)

        self.set_start_action = QAction(self.tr("Set current view as start position"), self)
        self.set_start_action.triggered.connect(self.save_start_position)

        self.open_image_action = QAction(self.tr("&Open image…"), self)
        self.open_image_action.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        self.open_image_action.triggered.connect(self.open_image)

        self.show_image_action = QAction(self.tr("Show &image"), self)
        self.show_image_action.setCheckable(True)
        self.show_image_action.setChecked(True)
        self.show_image_action.toggled.connect(self.underlay.set_visible)

        self.remove_image_action = QAction(self.tr("&Remove image"), self)
        self.remove_image_action.triggered.connect(self.underlay.remove)

        self.undo_action = self.undo_stack.createUndoAction(self, self.tr("&Undo"))
        self.undo_action.setShortcut(QtGui.QKeySequence.StandardKey.Undo)
        self.redo_action = self.undo_stack.createRedoAction(self, self.tr("&Redo"))
        self.redo_action.setShortcut(QtGui.QKeySequence.StandardKey.Redo)

        self.draw_action = QAction(self.tr("&Draw track"), self)
        self.draw_action.setCheckable(True)
        self.draw_action.setShortcut(QtGui.QKeySequence("T"))
        self.draw_action.setToolTip(
            self.tr(
                "Click: add a waypoint (on the track: insert it). "
                "Drag a waypoint: move it. Right-click: delete it."
            )
        )
        self.draw_action.toggled.connect(self._set_draw_mode)

        self.cancel_pair_action = QAction(self.tr("Cancel pair"), self)
        self.cancel_pair_action.setShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape))
        self.cancel_pair_action.triggered.connect(self.underlay.cancel_pair)
        self.addAction(self.cancel_pair_action)

        self.clear_track_action = QAction(self.tr("&Clear track"), self)
        self.clear_track_action.triggered.connect(self.track_editor.clear)

        self.about_action = QAction(self.tr("&About Hike"), self)
        self.about_action.triggered.connect(self.show_about)

    ##
    #  \brief Create the menu bar.
    #
    def _create_menus(self):
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        file_menu.addAction(self.open_image_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        edit_menu = self.menuBar().addMenu(self.tr("&Edit"))
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.draw_action)
        edit_menu.addAction(self.clear_track_action)

        view_menu = self.menuBar().addMenu(self.tr("&View"))
        view_menu.addAction(self.zoom_in_action)
        view_menu.addAction(self.zoom_out_action)
        view_menu.addSeparator()
        view_menu.addAction(self.go_to_action)
        view_menu.addSeparator()
        view_menu.addAction(self.go_to_start_action)
        view_menu.addAction(self.set_start_action)
        view_menu.addSeparator()
        view_menu.addAction(self.image_panel.preview_action)
        view_menu.addAction(self.image_panel.merge_action)
        view_menu.addAction(self.show_image_action)
        view_menu.addAction(self.remove_image_action)
        view_menu.addAction(self.image_panel.toggleViewAction())

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        help_menu.addAction(self.about_action)

    ##
    #  \brief Create the main toolbar: zoom buttons, track drawing, place
    #         search and map opacity.
    #
    def _create_toolbar(self):
        self.main_toolbar = self.addToolBar(self.tr("Main"))
        self.main_toolbar.setObjectName("main_toolbar")
        self.main_toolbar.addAction(self.zoom_in_action)
        self.main_toolbar.addAction(self.zoom_out_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.draw_action)
        self.main_toolbar.addAction(self.undo_action)
        self.main_toolbar.addAction(self.redo_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.image_panel.merge_action)
        self.main_toolbar.addSeparator()

        self.search_field = QtWidgets.QLineEdit(self)
        self.search_field.setPlaceholderText(self.tr("Search a place…"))
        self.search_field.setClearButtonEnabled(True)
        self.search_field.setMaximumWidth(320)
        self.search_field.returnPressed.connect(self.search_place)
        self.main_toolbar.addWidget(self.search_field)
        self.main_toolbar.addSeparator()

        self.opacity_label = QtWidgets.QLabel(self)
        self.main_toolbar.addWidget(self.opacity_label)
        self.opacity_slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal, self)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(100)
        self.opacity_slider.setMaximumWidth(160)
        self.opacity_slider.setToolTip(
            self.tr("Opacity of the top layer: lower it to see the layer below")
        )
        self.opacity_slider.valueChanged.connect(self._apply_opacity)
        self.main_toolbar.addWidget(self.opacity_slider)
        self._apply_opacity()

    ##
    #  \brief Create the status bar: track length, cursor coordinates and
    #         zoom level.
    #
    def _create_status_bar(self):
        self.length_label = QtWidgets.QLabel(self)
        self.zoom_label = QtWidgets.QLabel(self)
        self.cursor_label = QtWidgets.QLabel(self)
        self.statusBar().addPermanentWidget(self.length_label)
        self.statusBar().addPermanentWidget(self.cursor_label)
        self.statusBar().addPermanentWidget(self.zoom_label)
        self.map_view.zoom_changed.connect(self._show_zoom)
        self.map_view.cursor_moved.connect(self._show_cursor)
        self._show_zoom(self.map_view.zoom())
        self.statusBar().showMessage(self.tr("Ready"))
        self.underlay.message.connect(self._show_underlay_message)

    # -------------------------------------------------------------- actions

    ##
    #  \brief Ask for coordinates and move the map there.
    #
    def show_go_to_dialog(self):
        lat, lon = self.map_view.center()
        dialog = GoToDialog(lat, lon, self.map_view.zoom(), self)
        if dialog.exec():
            self.go_to(*dialog.values())

    ##
    #  \brief Centre the map on coordinates.
    #
    # @param lat            latitude, degrees
    # @param lon            longitude, degrees
    # @param zoom           zoom level, [0, 19]
    #
    def go_to(self, lat, lon, zoom):
        self.map_view.set_center(lat, lon, zoom)

    ##
    #  \brief Ask for an image file and load it under the map.
    #
    def open_image(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            self.tr("Open image"),
            "",
            self.tr("Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.webp)"),
        )
        if path:
            self.load_image(path)

    ##
    #  \brief Load an image beside the map, ready for the calibration pairs
    #         (F7, D16).
    #
    # @param path           image file
    # @return               True on success
    #
    def load_image(self, path):
        if not self.underlay.load(path):
            QtWidgets.QMessageBox.warning(
                self, self.tr("Open image"), self.tr("Cannot read the image “{0}”.").format(path)
            )
            return False
        self.show_image_action.setChecked(True)
        self.image_panel.show()
        self.statusBar().showMessage(self.tr("Image loaded: {0}").format(path), 10000)
        return True

    ##
    #  \brief Follow the underlay state: image view, actions and opacity.
    #
    #       The image view shows while the pairs are edited. The first time
    #       the image appears on the map, a fully opaque top layer is made
    #       half transparent so that both layers show (F8).
    #
    def _update_image_actions(self):
        underlay = self.underlay
        loaded = underlay.has_image()
        self.show_image_action.setEnabled(loaded)
        self.remove_image_action.setEnabled(loaded)
        self.image_view.setVisible(loaded and not underlay.is_merged())
        if not loaded:
            self._image_was_on_map = False
        elif underlay.is_on_map() and not self._image_was_on_map:
            self._image_was_on_map = True
            if self.opacity_slider.value() == 100:
                self.opacity_slider.setValue(IMAGE_MAP_OPACITY)
        self._apply_opacity()

    ##
    #  \brief Share the central area equally between map and image views
    #         when an image is loaded.
    #
    def _share_splitter(self):
        if self.underlay.has_image():
            self.image_view.show()
            half = max(self.splitter.width() // 2, 1)
            self.splitter.setSizes([half, half])

    ##
    #  \brief Apply the opacity slider to the top layer.
    #
    #       The top layer is the map, or the image when it is drawn above
    #       the map. The other layer stays opaque.
    #
    def _apply_opacity(self):
        opacity = self.opacity_slider.value() / 100.0
        if self.underlay.is_above():
            self.opacity_label.setText(self.tr("Image opacity:"))
            self.map_view.set_map_opacity(1.0)
            self.underlay.set_opacity(opacity)
        else:
            self.opacity_label.setText(self.tr("Map opacity:"))
            self.map_view.set_map_opacity(opacity)
            self.underlay.set_opacity(1.0)

    ##
    #  \brief Return the saved start position.
    #
    # @return               (lat, lon, zoom), or None when none is saved or
    #                       the saved values are unreadable
    #
    def start_position(self):
        settings = self.settings
        keys = (START_LAT_KEY, START_LON_KEY, START_ZOOM_KEY)
        if not all(settings.contains(key) for key in keys):
            return None
        try:
            lat = float(settings.value(START_LAT_KEY))
            lon = float(settings.value(START_LON_KEY))
            zoom = int(settings.value(START_ZOOM_KEY))
        except (TypeError, ValueError):
            return None
        return lat, lon, zoom

    ##
    #  \brief Centre the map on the saved start position, if any.
    #
    # @return               True when a start position was applied
    #
    def go_to_start_position(self):
        position = self.start_position()
        if position is None:
            return False
        self.go_to(*position)
        return True

    ##
    #  \brief Save the current view (centre and zoom) as start position.
    #
    def save_start_position(self):
        lat, lon = self.map_view.center()
        zoom = self.map_view.zoom()
        self.settings.setValue(START_LAT_KEY, lat)
        self.settings.setValue(START_LON_KEY, lon)
        self.settings.setValue(START_ZOOM_KEY, zoom)
        self.settings.sync()
        self.statusBar().showMessage(
            self.tr("Start position saved: {0:.5f}°, {1:.5f}°, zoom {2}").format(lat, lon, zoom),
            10000,
        )

    ##
    #  \brief Start a search for the text of the search field.
    #
    def search_place(self):
        query = self.search_field.text()
        if self.place_search.search(query):
            self.statusBar().showMessage(self.tr("Searching “{0}”…").format(query.strip()))

    ##
    #  \brief Move the map to a place, fitting its extent when known.
    #
    # @param place          geocoder.Place
    #
    def show_place(self, place):
        if place.bounds:
            self.map_view.fit_bounds(*place.bounds)
        else:
            self.map_view.set_center(place.lat, place.lon, PLACE_ZOOM)
        self.statusBar().showMessage(place.name, 10000)

    ##
    #  \brief Let the user pick one place among several results.
    #
    # @param places         list of geocoder.Place (two or more)
    # @return               chosen Place, or None when cancelled
    #
    def choose_place(self, places):
        names = [place.name for place in places]
        name, ok = QtWidgets.QInputDialog.getItem(
            self, self.tr("Search results"), self.tr("Places found:"), names, 0, False
        )
        if not ok:
            return None
        return places[names.index(name)]

    ##
    #  \brief Show the "About" dialog with version information.
    #
    def show_about(self):
        QtWidgets.QMessageBox.about(self, self.tr("About Hike"), self.about_text())

    ##
    #  \brief Build the text of the "About" dialog.
    #
    # @return               application, Qt and binding versions
    #
    def about_text(self):
        return self.tr("Hike {0}\nQt {1}, {2} {3}\nMap data © OpenStreetMap contributors").format(
            __version__, QT_VERSION, QT_API, BINDING_VERSION
        )

    # ---------------------------------------------------------------- slots

    ##
    #  \brief Handle search results.
    #
    # @param query          text searched
    # @param places         list of geocoder.Place
    #
    def _on_places_found(self, query, places):
        if not places:
            self.statusBar().showMessage(self.tr("No place found for “{0}”.").format(query))
            return
        place = places[0] if len(places) == 1 else self.choose_place(places)
        if place is None:
            self.statusBar().clearMessage()
            return
        self.show_place(place)

    ##
    #  \brief Report a failed search.
    #
    # @param query          text searched
    # @param message        error description
    #
    def _on_search_failed(self, query, message):
        self.statusBar().showMessage(self.tr("Search failed: {0}").format(message))

    ##
    #  \brief Route a map click: calibration pair entry first, then track.
    #
    # @param x              world abscissa of the click
    # @param y              world ordinate of the click
    #
    def _on_map_clicked(self, x, y):
        if not self.underlay.handle_click(x, y):
            self.track_editor.click(x, y)

    ##
    #  \brief Route a press: nothing during a calibration pair entry, then
    #         a waypoint of the track, then the merged image ("advanced"
    #         mode).
    #
    # @param x              world abscissa of the press
    # @param y              world ordinate of the press
    # @return               gesture, or None to pan the map
    #
    def _on_map_pressed(self, x, y):
        if self.underlay.is_picking():
            return None
        return self.track_editor.press(x, y) or self.image_editor.press(x, y)

    ##
    #  \brief Return the cursor to show over the map.
    #
    # @param x              world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               cursor shape or QCursor, or None for the default
    #
    def _on_map_hovered(self, x, y):
        if self.underlay.waits_for_map():
            return QtCore.Qt.CursorShape.CrossCursor
        if self.underlay.is_picking():
            return None
        return self.image_editor.hover(x, y)

    ##
    #  \brief Turn the "Draw track" mode on or off.
    #
    # @param enabled        True to draw the track
    #
    def _set_draw_mode(self, enabled):
        self.track_editor.set_enabled(enabled)
        if enabled:
            self.statusBar().showMessage(self.draw_action.toolTip(), 10000)
        else:
            self.statusBar().clearMessage()

    ##
    #  \brief Show the track length and update the track actions.
    #
    def _on_track_changed(self):
        self.length_label.setText(
            self.tr("Length: {0}").format(format_length(self.track.length_metres()))
        )
        self.clear_track_action.setEnabled(len(self.track) > 0)

    ##
    #  \brief Show a pair entry hint in the status bar.
    #
    # @param text           hint; empty clears the status bar
    #
    def _show_underlay_message(self, text):
        if text:
            self.statusBar().showMessage(text)
        else:
            self.statusBar().clearMessage()

    ##
    #  \brief Show the zoom level in the status bar.
    #
    # @param zoom           zoom level
    #
    def _show_zoom(self, zoom):
        self.zoom_label.setText(self.tr("Zoom {0}").format(zoom))

    ##
    #  \brief Show the cursor coordinates in the status bar.
    #
    # @param lat            latitude, degrees
    # @param lon            longitude, degrees
    #
    def _show_cursor(self, lat, lon):
        self.cursor_label.setText(f"{lat:.5f}°, {lon:.5f}°")

    ##
    #  \brief Stop background work and remove the temporary cache on close.
    #
    # @param event          close event
    #
    def closeEvent(self, event):
        self.tile_loader.shutdown()
        self.place_search.shutdown()
        if self._temp_cache is not None:
            self._temp_cache.cleanup()
            self._temp_cache = None
        super().closeEvent(event)
