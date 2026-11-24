# Main application window.

import tempfile
from pathlib import Path

from hike import __version__, elevation, geo, gpx_import, messages
from hike import project as project_io
from hike.dialogs import GoToDialog, GpxFileDialog, kind_label
from hike.geocoder import PlaceSearch
from hike.gpx_export import track_points, track_to_gpx
from hike.image_editor import ImageEditor
from hike.image_panel import ImagePanel
from hike.image_view import ImageView
from hike.map_view import MapView
from hike.profile_view import ProfileView
from hike.profiler import ProfileController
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
from hike.router import RouteController, Router
from hike.routing import OverpassCache
from hike.tiles import TileCache, TileLoader
from hike.track import FAILED, ROUTED, STRAIGHT, Track, format_length
from hike.track_layer import POI, TrackCommand, TrackEditor, TrackLayer
from hike.underlay import UnderlayImage

# Zoom level used when a search result has no bounding box.
PLACE_ZOOM = 14
# Free space kept around the track when the map frames it, fraction of its size.
FRAME_MARGIN = 0.05
# Map opacity applied when an image is loaded over an opaque map, percent.
IMAGE_MAP_OPACITY = 50

# Settings keys of the start position.
START_LAT_KEY = "start/lat"
START_LON_KEY = "start/lon"
START_ZOOM_KEY = "start/zoom"

# Answers of ask_save_changes().
SAVE = "save"
DISCARD = "discard"
CANCEL = "cancel"

# Answers of ask_import_mode().
REPLACE = "replace"
APPEND = "append"


##
#  \brief Return the user's documents folder.
#
#       It follows the XDG user folders: "~/Documents" by default. When it
#       does not exist, the home folder is returned instead.
#
# @return               Path of an existing folder
#
def documents_dir():
    location = QtCore.QStandardPaths.StandardLocation.DocumentsLocation
    path = QtCore.QStandardPaths.writableLocation(location)
    if path and Path(path).is_dir():
        return Path(path)
    return Path.home()


##
#  \brief Main window: menus, toolbar, map view and status bar.
#
#       It ties the map, the image underlay and the track editor together.
#       It also opens, saves and closes projects and exports the track as GPX.
#
class MainWindow(QtWidgets.QMainWindow):
    ##
    #  \brief Build the window.
    #
    #       Without a project, tiles go to a temporary cache deleted when the
    #       window closes. The map opens on the saved start position,
    #       if any.
    #
    # @param tile_loader    TileLoader to use; None creates one downloading
    #                       OSM tiles into a temporary cache. The cache of
    #                       the loader is used without a project; its tiles
    #                       move into the first project saved.
    # @param place_search   PlaceSearch to use; None queries Nominatim
    # @param settings       QSettings holding the start position; None uses
    #                       the application settings
    # @param router         Router to use; None creates one downloading
    #                       Overpass data into a temporary cache, used like
    #                       the tile cache
    # @param elevation_loader TileLoader of the elevation tiles; None creates
    #                       one downloading Terrarium tiles into a temporary
    #                       cache, used like the tile cache
    # @param parent         parent widget, or None for a top-level window
    #
    def __init__(
        self,
        tile_loader=None,
        place_search=None,
        settings=None,
        router=None,
        elevation_loader=None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Hike[*]")
        self.resize(1024, 768)
        self.settings = settings if settings is not None else QtCore.QSettings()

        self._temp_dirs = []
        if tile_loader is None:
            directory = self._temp_dir("hike-tiles-")
            tile_loader = TileLoader(TileCache(directory), parent=self)
        self.tile_loader = tile_loader
        self._scratch_cache = tile_loader.cache
        if router is None:
            router = Router(OverpassCache(self._temp_dir("hike-overpass-")), parent=self)
        self.router = router
        self._scratch_overpass = router.cache
        if elevation_loader is None:
            elevation_loader = TileLoader(
                TileCache(self._temp_dir("hike-elevation-")),
                fetch=lambda zoom, x, y: elevation.fetch_terrarium_tile(zoom, x, y),
                parent=self,
            )
        self.elevation_loader = elevation_loader
        self._scratch_elevation = elevation_loader.cache
        ## Folder of the open project (Path), or None.
        self.project_dir = None
        self._project_start = None
        self._saved_state = None
        self._gpx_waypoints = False
        self._import_name = None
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
        self.route_controller = RouteController(self.track, self.router, self)
        self.profile_controller = ProfileController(self.track, self.elevation_loader, self)
        self.profile_view = ProfileView(self)
        self.profile_controller.profile_changed.connect(self.profile_view.set_profile)
        self.profile_controller.state_changed.connect(self.profile_view.set_state)
        self.profile_view.set_state(self.profile_controller.state)
        self.track.subscribe(self._update_profile_marks)
        self.profile_view.hovered.connect(self.track_layer.show_marker)
        self.profile_view.left.connect(self.track_layer.hide_marker)
        self.profile_dock = QtWidgets.QDockWidget(self.tr("Profile"), self)
        self.profile_dock.setObjectName("profile_dock")
        self.profile_dock.setWidget(self.profile_view)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, self.profile_dock)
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
        self.underlay.changed.connect(self._update_modified)
        self.track.subscribe(self._update_modified)
        self.opacity_slider.valueChanged.connect(self._update_modified)
        self._mark_saved()
        self.go_to_start_position()
        self.map_view.setFocus()

    # ------------------------------------------------------------ interface

    ##
    #  \brief Create the window actions.
    #
    #       Each action gets its shortcut and is connected to its handler.
    #       "Follow paths" starts checked, and "Close project" starts disabled.
    #       Escape cancels a calibration pair entry, or else the placing of a
    #       point of interest, or else drops the selected point; Delete
    #       deletes that point.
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

        self.open_project_action = QAction(self.tr("&Open project…"), self)
        self.open_project_action.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        self.open_project_action.triggered.connect(self.open_project)

        self.save_project_action = QAction(self.tr("&Save project"), self)
        self.save_project_action.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        self.save_project_action.triggered.connect(self.save_project)

        self.save_project_as_action = QAction(self.tr("Save project &as…"), self)
        self.save_project_as_action.setShortcut(QtGui.QKeySequence("Ctrl+Shift+S"))
        self.save_project_as_action.triggered.connect(self.save_project_as)

        self.close_project_action = QAction(self.tr("&Close project"), self)
        self.close_project_action.triggered.connect(self.close_project)
        self.close_project_action.setEnabled(False)

        self.open_image_action = QAction(self.tr("Open &image…"), self)
        self.open_image_action.setShortcut(QtGui.QKeySequence("Ctrl+I"))
        self.open_image_action.triggered.connect(self.open_image)

        self.export_gpx_action = QAction(self.tr("&Export GPX…"), self)
        self.export_gpx_action.setShortcut(QtGui.QKeySequence("Ctrl+E"))
        self.export_gpx_action.triggered.connect(self.export_gpx_dialog)

        self.import_gpx_action = QAction(self.tr("Im&port GPX…"), self)
        self.import_gpx_action.setShortcut(QtGui.QKeySequence("Ctrl+Shift+I"))
        self.import_gpx_action.triggered.connect(self.import_gpx_dialog)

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
                "Click: add a waypoint at the end. "
                "Drag the track: insert a waypoint. Click a point: select it; drag it: move it. "
                "Right-click a point: name or delete it; a segment: follow paths or straight line."
            )
        )
        self.draw_action.toggled.connect(self._set_draw_mode)

        self.add_poi_action = QAction(self.tr("Add &POI"), self)
        self.add_poi_action.setCheckable(True)
        self.add_poi_action.setShortcut(QtGui.QKeySequence("P"))
        self.add_poi_action.setToolTip(
            self.tr("Add a point of interest off the track: click its place on the map")
        )
        self.add_poi_action.toggled.connect(self._set_poi_mode)

        self.follow_paths_action = QAction(self.tr("&Follow paths"), self)
        self.follow_paths_action.setCheckable(True)
        self.follow_paths_action.setShortcut(QtGui.QKeySequence("R"))
        self.follow_paths_action.setToolTip(
            self.tr("New segments follow the paths of the map instead of straight lines")
        )
        self.follow_paths_action.toggled.connect(self._set_follow_paths)
        self.follow_paths_action.setChecked(True)

        self.retry_routes_action = QAction(self.tr("Retry &failed routes"), self)
        self.retry_routes_action.triggered.connect(self.route_controller.retry_failed)

        self.cancel_pair_action = QAction(self.tr("Cancel"), self)
        self.cancel_pair_action.setShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape))
        self.cancel_pair_action.triggered.connect(self.cancel)
        self.addAction(self.cancel_pair_action)

        self.delete_point_action = QAction(self.tr("&Delete selected point"), self)
        self.delete_point_action.setShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Delete))
        self.delete_point_action.setEnabled(False)
        self.delete_point_action.triggered.connect(self.track_editor.delete_selection)
        self.track_editor.selection_changed.connect(self._on_selection_changed)

        self.clear_track_action = QAction(self.tr("&Clear track"), self)
        self.clear_track_action.triggered.connect(self.track_editor.clear)

        self.about_action = QAction(self.tr("&About Hike"), self)
        self.about_action.triggered.connect(self.show_about)

    ##
    #  \brief Create the menu bar.
    #
    #       The File, Edit, View and Help menus group the actions created by
    #       _create_actions() and those of the image panel.
    #
    def _create_menus(self):
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        file_menu.addAction(self.open_project_action)
        file_menu.addAction(self.save_project_action)
        file_menu.addAction(self.save_project_as_action)
        file_menu.addAction(self.close_project_action)
        file_menu.addSeparator()
        file_menu.addAction(self.open_image_action)
        file_menu.addAction(self.import_gpx_action)
        file_menu.addAction(self.export_gpx_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        edit_menu = self.menuBar().addMenu(self.tr("&Edit"))
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.draw_action)
        edit_menu.addAction(self.add_poi_action)
        edit_menu.addAction(self.follow_paths_action)
        edit_menu.addAction(self.retry_routes_action)
        edit_menu.addAction(self.delete_point_action)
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
        view_menu.addAction(self.profile_dock.toggleViewAction())

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        help_menu.addAction(self.about_action)

    ##
    #  \brief Give the toolbar actions an icon from the desktop icon theme.
    #
    #       The icons also show in the menus. An icon missing from the theme
    #       leaves the action without icon: its button then shows its text.
    #
    def _set_toolbar_icons(self):
        icons = {
            self.zoom_in_action: "zoom-in",
            self.zoom_out_action: "zoom-out",
            self.draw_action: "draw-path",
            self.add_poi_action: "mark-location",
            self.follow_paths_action: "routeplanning",
            self.undo_action: "edit-undo",
            self.redo_action: "edit-redo",
            self.image_panel.merge_action: "merge",
        }
        for action, name in icons.items():
            action.setIcon(QtGui.QIcon.fromTheme(name))

    ##
    #  \brief Create the main toolbar.
    #
    #       It holds the zoom buttons, the track drawing actions, the merge
    #       action, the place search field and the opacity slider. Return in
    #       the search field starts a search; the slider applies the opacity.
    #       The toolbar stays fixed: it can be neither moved nor detached.
    #       Its buttons follow the desktop setting (icons only, text only,
    #       text beside or under the icons).
    #
    def _create_toolbar(self):
        self.main_toolbar = self.addToolBar(self.tr("Main"))
        self.main_toolbar.setObjectName("main_toolbar")
        self.main_toolbar.setMovable(False)
        self.main_toolbar.setFloatable(False)
        self.main_toolbar.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonFollowStyle)
        self._set_toolbar_icons()
        self.main_toolbar.addAction(self.zoom_in_action)
        self.main_toolbar.addAction(self.zoom_out_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.draw_action)
        self.main_toolbar.addAction(self.add_poi_action)
        self.main_toolbar.addAction(self.follow_paths_action)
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
    #  \brief Create the status bar and connect the signals that feed it.
    #
    #       It shows the drawing hint, the routing progress, the track length,
    #       the climb, the cursor coordinates and the zoom level. Underlay
    #       hints, routing and elevation failures appear as temporary messages.
    #
    def _create_status_bar(self):
        self.hint_label = QtWidgets.QLabel(self)
        self.statusBar().addWidget(self.hint_label, 1)
        self._show_draw_hint(self.draw_action.isChecked())
        self.routing_label = QtWidgets.QLabel(self)
        self.length_label = QtWidgets.QLabel(self)
        self.elevation_label = QtWidgets.QLabel(self)
        self.zoom_label = QtWidgets.QLabel(self)
        self.cursor_label = QtWidgets.QLabel(self)
        self.statusBar().addPermanentWidget(self.routing_label)
        self.statusBar().addPermanentWidget(self.length_label)
        self.statusBar().addPermanentWidget(self.elevation_label)
        self.statusBar().addPermanentWidget(self.cursor_label)
        self.statusBar().addPermanentWidget(self.zoom_label)
        self.map_view.zoom_changed.connect(self._show_zoom)
        self.map_view.cursor_moved.connect(self._show_cursor)
        self._show_zoom(self.map_view.zoom())
        self.underlay.message.connect(self._show_underlay_message)
        self.route_controller.pending_changed.connect(self._show_routing)
        self.route_controller.message.connect(self._show_routing_failure)
        self._show_routing(len(self.track.pending_routes()))
        self.profile_controller.profile_changed.connect(self._show_elevation)
        self.profile_controller.message.connect(self._show_elevation_failure)
        self._show_elevation(self.profile_controller.profile)

    # -------------------------------------------------------------- actions

    ##
    #  \brief Ask for coordinates and move the map there.
    #
    #       The dialog starts on the current centre and zoom. Cancelling it
    #       leaves the map unchanged.
    #
    def show_go_to_dialog(self):
        lat, lon = self.map_view.center()
        dialog = GoToDialog(lat, lon, self.map_view.zoom(), self)
        if dialog.exec():
            self.go_to(*dialog.values())

    ##
    #  \brief Centre the map on coordinates.
    #
    #       The map view moves and takes the given zoom level.
    #
    # @param lat           latitude, degrees
    # @param lon            longitude, degrees
    # @param zoom           zoom level, [0, 19]
    #
    def go_to(self, lat, lon, zoom):
        self.map_view.set_center(lat, lon, zoom)

    ##
    #  \brief Ask for an image file and load it under the map.
    #
    #       The file dialog lists the common image formats. Nothing happens
    #       when it is cancelled.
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
    #  \brief Load an image beside the map, ready for the calibration pairs.
    #
    #       On success the image is made visible, the image panel shows and the
    #       status bar names the file. An unreadable file shows an
    #       error dialog.
    #
    # @param path          image file
    # @return               True on success
    #
    def load_image(self, path):
        if not self.underlay.load(path):
            self.show_error(
                self.tr("Open image"), self.tr("Cannot read the image “{0}”.").format(path)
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
    #       half transparent so that both layers show.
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
    #  \brief Share the central area equally between map and image views.
    #
    #       Called when the image changes. Without a loaded image, the splitter
    #       is left as it is.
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
    #  \brief Return the start position of the project or of the settings.
    #
    #       With a project open, this is the start position of the project.
    #       Otherwise it is read from the settings; a missing or
    #       non-numeric value gives None.
    #
    # @return              (lat, lon, zoom), or None when none is saved or
    #                       the saved values are unreadable
    #
    def start_position(self):
        if self.project_dir is not None:
            return self._project_start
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
    #       The position comes from start_position(). Without one, the map
    #       does not move.
    #
    # @return              True when a start position was applied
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
    #       With a project open, the position belongs to the project and is
    #       written with it. Otherwise it goes to the settings.
    #
    def save_start_position(self):
        lat, lon = self.map_view.center()
        zoom = self.map_view.zoom()
        if self.project_dir is not None:
            self._project_start = (lat, lon, zoom)
            self._update_modified()
            self.statusBar().showMessage(
                self.tr("Project start position set: {0:.5f}°, {1:.5f}°, zoom {2}").format(
                    lat, lon, zoom
                ),
                10000,
            )
            return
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
    #       The search runs in the background; results arrive through
    #       _on_places_found(). The status bar says the search started.
    #
    def search_place(self):
        query = self.search_field.text()
        if self.place_search.search(query):
            self.statusBar().showMessage(self.tr("Searching “{0}”…").format(query.strip()))

    ##
    #  \brief Move the map to a place, fitting its extent when known.
    #
    #       Without a bounding box, the map centres on the place at zoom
    #       PLACE_ZOOM. The status bar shows the place name.
    #
    # @param place         geocoder.Place
    #
    def show_place(self, place):
        if place.bounds:
            self.map_view.fit_bounds(*place.bounds)
        else:
            self.map_view.set_center(place.lat, place.lon, PLACE_ZOOM)
        self.statusBar().showMessage(place.name, 10000)

    ##
    #  \brief Show the whole track and its points of interest.
    #
    #       The map fits the waypoints, the path of each segment and the
    #       points of interest, with a margin. A single point is centred at
    #       zoom PLACE_ZOOM. Nothing happens without any point.
    #
    def frame_track(self):
        points = self.track.points()
        for segment in self.track.segments():
            points.extend(segment.geometry)
        points.extend(poi.point for poi in self.track.pois())
        if not points:
            return
        lats = [lat for lat, _lon in points]
        lons = [lon for _lat, lon in points]
        if min(lats) == max(lats) and min(lons) == max(lons):
            self.map_view.set_center(lats[0], lons[0], PLACE_ZOOM)
            return
        self.map_view.fit_bounds(min(lats), min(lons), max(lats), max(lons), FRAME_MARGIN)

    ##
    #  \brief Let the user pick one place among several results.
    #
    #       A list dialog shows the place names, the first one selected.
    #
    # @param places        list of geocoder.Place (two or more)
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
    #       The text comes from about_text().
    #
    def show_about(self):
        QtWidgets.QMessageBox.about(self, self.tr("About Hike"), self.about_text())

    ##
    #  \brief Build the text of the "About" dialog.
    #
    #       It also credits the OpenStreetMap contributors for the map data and
    #       the sources of the elevation data.
    #
    # @return              application, Qt and binding versions
    #
    def about_text(self):
        return (
            self.tr("Hike {0}\nQt {1}, {2} {3}\nMap data © OpenStreetMap contributors").format(
                __version__, QT_VERSION, QT_API, BINDING_VERSION
            )
            + "\n"
            + self.tr("Elevation data: {0}, from {1}").format(
                elevation.ATTRIBUTION, elevation.SOURCES
            )
        )

    # -------------------------------------------------------------- project

    ##
    #  \brief Tell whether the work differs from the last saved state.
    #
    #       The current project_state() is compared with the one taken by
    #       _mark_saved(). Before any mark, nothing counts as modified.
    #
    # @return              True when there are unsaved changes
    #
    def is_modified(self):
        return self._saved_state is not None and self.project_state() != self._saved_state

    ##
    #  \brief Collect the state saved in a project.
    #
    #       It gathers the start position, the waypoints and segments of the
    #       track and, when an image is loaded, its calibration pairs (in
    #       lat/lon), transform, display choices and the opacity slider value.
    #
    # @return              project.ProjectData; the image path is the one
    #                       currently loaded
    #
    def project_state(self):
        underlay = self.underlay
        image = None
        if underlay.has_image():
            matrix = underlay.transform()
            image = project_io.ImageState(
                file=str(underlay.path()),
                pairs=[
                    ((float(u), float(v)), tuple(map(float, geo.world_to_latlon(x, y))))
                    for (u, v), (x, y) in underlay.pairs()
                ],
                transform=None if matrix is None else matrix.tolist(),
                retouched=underlay.is_retouched(),
                merged=underlay.is_merged(),
                preview=underlay.is_preview(),
                visible=underlay.is_visible(),
                above=underlay.is_above(),
                advanced=underlay.is_advanced(),
                opacity=self.opacity_slider.value(),
            )
        return project_io.ProjectData(
            start=self._project_start,
            image=image,
            waypoints=self.track.points(),
            segments=[
                (segment.mode, tuple(segment.geometry), segment.status)
                for segment in self.track.segments()
            ],
            marks=self.track.marks() if any(self.track.marks()) else [],
            pois=self.track.pois(),
        )

    ##
    #  \brief Save the project; without a project, ask for a folder first.
    #
    #       An open project is written in place. Otherwise this behaves like
    #       save_project_as().
    #
    # @return              True when saved
    #
    def save_project(self):
        if self.project_dir is None:
            return self.save_project_as()
        return self._write_project(self.project_dir)

    ##
    #  \brief Ask for a new or empty folder and save the work there.
    #
    #       The saving itself is done by save_project_to(). Cancelling the
    #       folder dialog saves nothing.
    #
    # @return              True when saved
    #
    def save_project_as(self):
        folder = self.choose_project_folder(new=True)
        if not folder:
            return False
        return self.save_project_to(folder)

    ##
    #  \brief Save the work in a folder, which becomes the open project.
    #
    #       The folder must be new or empty, unless it is the open project.
    #       The tiles and Overpass data cached so far go along: moved from
    #       the temporary caches, or copied from the previous project.
    #       A new project starts on the current view.
    #
    # @param folder         project folder
    # @return               True when saved
    #
    def save_project_to(self, folder):
        folder = Path(folder).resolve()
        if folder == self.project_dir:
            return self.save_project()
        if not project_io.is_usable_new_folder(folder):
            self.show_error(
                self.tr("Save project"),
                self.tr("Choose a new or empty folder for the project: “{0}” is not empty.").format(
                    folder
                ),
            )
            return False
        previous_start = self._project_start
        if previous_start is None:
            lat, lon = self.map_view.center()
            self._project_start = (lat, lon, self.map_view.zoom())
        if not self._write_project(folder):
            self._project_start = previous_start
            return False

        transfer = project_io.move_cache if self.project_dir is None else project_io.copy_cache
        old_tiles = self.tile_loader.cache.directory
        old_overpass = self.router.cache.directory
        old_elevation = self.elevation_loader.cache.directory
        self._use_caches(folder)
        try:
            transfer(old_tiles, project_io.tiles_dir(folder))
            transfer(old_overpass, project_io.overpass_dir(folder))
            transfer(old_elevation, project_io.elevation_dir(folder))
        except OSError as error:
            self.statusBar().showMessage(
                self.tr("Cached map data not moved into the project: {0}").format(error), 10000
            )
        self.project_dir = folder
        self._project_changed()
        return True

    ##
    #  \brief Ask for a project folder and open it.
    #
    #       Unsaved changes are handled first; cancelling then, or in the
    #       folder dialog, keeps the current work.
    #
    # @return              True when a project was opened
    #
    def open_project(self):
        if not self.confirm_discard():
            return False
        folder = self.choose_project_folder(new=False)
        if not folder:
            return False
        return self.open_project_from(folder, confirm=False)

    ##
    #  \brief Open the project of a folder.
    #
    #       The image, its calibration and display choices, the track and
    #       the start position are restored, and the map goes to the start
    #       position.
    #
    # @param folder         project folder
    # @param confirm        True to ask first what to do with unsaved changes
    # @return               True when the project was opened
    #
    def open_project_from(self, folder, confirm=True):
        if confirm and not self.confirm_discard():
            return False
        folder = Path(folder).resolve()
        try:
            data = project_io.read_project(folder)
        except project_io.ProjectError as error:
            self.show_error(self.tr("Open project"), messages.translated(error))
            return False

        self._use_caches(folder)
        self.underlay.remove()
        if data.image is not None:
            self._restore_image(data.image)
        self.track.load(data.waypoints, data.segments, data.marks, data.pois)
        self.undo_stack.clear()
        self._import_name = None
        self.project_dir = folder
        self._project_start = data.start
        self._project_changed()
        self.go_to_start_position()
        return True

    ##
    #  \brief Close the project and start again from an empty window.
    #
    #       The temporary cache and the start position of the settings
    #       are used again.
    #
    # @return               True when closed
    #
    def close_project(self):
        if not self.confirm_discard():
            return False
        self.underlay.remove()
        self.track.load([], [])
        self.undo_stack.clear()
        self._import_name = None
        self._use_caches(None)
        self.project_dir = None
        self._project_start = None
        self._project_changed()
        self.go_to_start_position()
        return True

    ##
    #  \brief Ask for a GPX file and export the track there.
    #
    #       The proposed file is named after the last imported GPX file, or
    #       after the project, or "track.gpx". It goes in the project folder,
    #       or in the documents folder without a project. The "Include
    #       waypoints" choice is remembered for the next export.
    #
    # @return              True when exported
    #
    def export_gpx_dialog(self):
        name = self.project_dir.name if self.project_dir is not None else "track"
        if self._import_name:
            name = self._import_name
        directory = self.project_dir if self.project_dir is not None else documents_dir()
        choice = self.choose_gpx_file(directory / f"{name}.gpx", self._gpx_waypoints)
        if choice is None:
            return False
        path, waypoints = choice
        self._gpx_waypoints = waypoints
        return self.export_gpx(path, waypoints)

    ##
    #  \brief Export the track as a GPX 1.1 file.
    #
    #       The track is named after the project, if any. Elevations are
    #       written when every elevation tile of the track is known;
    #       otherwise the file has none and the status bar says so. A write
    #       error shows an error dialog; success is reported in the status
    #       bar.
    #
    # @param path          GPX file to write
    # @param waypoints      True to add the unmarked waypoints as wpt
    #                       elements too
    # @return               True when written
    #
    def export_gpx(self, path, waypoints=False):
        name = self.project_dir.name if self.project_dir is not None else ""
        known = self.profile_controller.elevations(track_points(self.track)) is not None
        elevations = self.profile_controller.elevations if known else None
        try:
            Path(path).write_text(
                track_to_gpx(self.track, name, waypoints, elevations), encoding="utf-8"
            )
        except OSError as error:
            self.show_error(
                self.tr("Export GPX"),
                self.tr("Cannot write “{0}”: {1}").format(path, error.strerror or error),
            )
            return False
        if known:
            text = self.tr("Track exported: {0}").format(path)
        else:
            text = self.tr("Track exported without elevations: {0}").format(path)
        self.statusBar().showMessage(text, 10000)
        return True

    ##
    #  \brief Ask for a GPX file and import it.
    #
    # @return              True when a track was imported
    #
    def import_gpx_dialog(self):
        path = self.choose_gpx_import_file()
        if not path:
            return False
        return self.import_gpx(path)

    ##
    #  \brief Import a track or a route of a GPX file.
    #
    #       With several tracks or routes, one is chosen in a list. A track
    #       already drawn is replaced or extended, as the user chooses; the
    #       points of interest of the file replace the current ones or are
    #       added to them the same way. The import is one undoable command,
    #       and the file name is proposed by the next export. A file that
    #       cannot be read shows an error dialog.
    #
    # @param path          GPX file
    # @return               True when a track was imported
    #
    def import_gpx(self, path):
        try:
            content = gpx_import.read_gpx(path)
        except gpx_import.GpxImportError as error:
            self.show_error(self.tr("Import GPX"), messages.translated(error))
            return False
        candidates = content.candidates
        candidate = candidates[0] if len(candidates) == 1 else self.choose_gpx_candidate(candidates)
        if candidate is None:
            return False
        mode = REPLACE
        if len(self.track) or self.track.pois():
            mode = self.ask_import_mode()
            if mode is None:
                return False
        points, segments, marks, pois = gpx_import.to_track(candidate, content)
        before = self.track.snapshot()
        if mode == APPEND:
            self.track.extend(points, segments, self.track.default_mode, marks, pois)
        else:
            self.track.load(points, segments, marks, pois)
        self.undo_stack.push(
            TrackCommand(self.track, self.tr("Import GPX"), before, self.track.snapshot())
        )
        self._import_name = Path(path).stem
        self.frame_track()
        self.statusBar().showMessage(
            self.tr("Track imported: {0} waypoints").format(len(points)), 10000
        )
        return True

    ##
    #  \brief Ask for the GPX file to import.
    #
    # @return              file path (str), empty when cancelled
    #
    def choose_gpx_import_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, self.tr("Import GPX"), str(Path.home()), self.tr("GPX files (*.gpx)")
        )
        return path

    ##
    #  \brief Ask which track or route of a GPX file to import.
    #
    #       Each entry gives the name, the kind and the number of points.
    #
    # @param candidates    list of gpx_import.Candidate
    # @return               chosen Candidate, or None when cancelled
    #
    def choose_gpx_candidate(self, candidates):
        labels = []
        for number, candidate in enumerate(candidates, start=1):
            kind = self.tr("Track") if candidate.kind == gpx_import.TRACK else self.tr("Route")
            name = candidate.name or f"{kind} {number}"
            labels.append(
                self.tr("{0} ({1}, {2} points)").format(name, kind.lower(), candidate.size)
            )
        label, ok = QtWidgets.QInputDialog.getItem(
            self, self.tr("Import GPX"), self.tr("Tracks in the file:"), labels, 0, False
        )
        if not ok:
            return None
        return candidates[labels.index(label)]

    ##
    #  \brief Ask whether the imported track replaces the current one or follows it.
    #
    # @return              REPLACE, APPEND, or None when cancelled
    #
    def ask_import_mode(self):
        box = QtWidgets.QMessageBox(self)
        box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        box.setWindowTitle(self.tr("Import GPX"))
        box.setText(
            self.tr("A track is already drawn. Replace it, or add the imported track after it?")
        )
        role = QtWidgets.QMessageBox.ButtonRole
        replace = box.addButton(self.tr("&Replace"), role.AcceptRole)
        append = box.addButton(self.tr("&Add after"), role.AcceptRole)
        box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(replace)
        box.exec()
        clicked = box.clickedButton()
        if clicked is replace:
            return REPLACE
        if clicked is append:
            return APPEND
        return None

    ##
    #  \brief Ask what to do with unsaved changes, then do it.
    #
    #       Without changes, nothing is asked. "Save" saves the project, which
    #       may ask for a folder; a failed save keeps the work.
    #
    # @return              True when the work can be dropped: no change,
    #                       saved, or discarded
    #
    def confirm_discard(self):
        if not self.is_modified():
            return True
        answer = self.ask_save_changes()
        if answer == SAVE:
            return self.save_project()
        return answer == DISCARD

    # -------------------------------------------------------------- dialogs

    ##
    #  \brief Ask whether to save the unsaved changes.
    #
    #       A message box offers Save (the default), Discard and Cancel.
    #       Closing the box counts as Cancel.
    #
    # @return              SAVE, DISCARD or CANCEL
    #
    def ask_save_changes(self):
        buttons = QtWidgets.QMessageBox.StandardButton
        answer = QtWidgets.QMessageBox.question(
            self,
            self.tr("Unsaved changes"),
            self.tr("The project has unsaved changes. Save them?"),
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Save,
        )
        if answer == buttons.Save:
            return SAVE
        if answer == buttons.Discard:
            return DISCARD
        return CANCEL

    ##
    #  \brief Ask for a project folder.
    #
    #       The folder dialog starts beside the open project, if any. Its title
    #       depends on whether the folder is for saving or opening.
    #
    # @param new           True to choose a folder for a new project
    # @return               folder path (str), empty when cancelled
    #
    def choose_project_folder(self, new):
        title = self.tr("Save project in a new or empty folder") if new else self.tr("Open project")
        start = str(self.project_dir.parent) if self.project_dir is not None else ""
        return QtWidgets.QFileDialog.getExistingDirectory(self, title, start)

    ##
    #  \brief Ask for the GPX file to write.
    #
    #       A GpxFileDialog is shown. An empty file name counts as cancelled.
    #
    # @param path          proposed file
    # @param waypoints      initial state of the "Include waypoints" option
    # @return               (path, waypoints), or None when cancelled
    #
    def choose_gpx_file(self, path, waypoints):
        dialog = GpxFileDialog(path, waypoints, self)
        if not dialog.exec() or not dialog.path():
            return None
        return dialog.path(), dialog.include_waypoints()

    ##
    #  \brief Report an error to the user.
    #
    #       A modal warning box is shown, parented to the window.
    #
    # @param title         dialog title
    # @param text           error description
    #
    def show_error(self, title, text):
        QtWidgets.QMessageBox.warning(self, title, text)

    # -------------------------------------------------------- project tools

    ##
    #  \brief Write the work into a project folder.
    #
    #       The image is copied into the folder first, and the copy becomes
    #       the loaded image.
    #
    # @param folder         project folder
    # @return               True when written
    #
    def _write_project(self, folder):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            project_io.tiles_dir(folder).mkdir(parents=True, exist_ok=True)
            if self.underlay.has_image():
                copy = project_io.copy_image(self.underlay.path(), folder)
                self.underlay.set_path(copy)
            else:
                project_io.remove_image_copies(folder)
            project_io.write_project(folder, self.project_state())
        except OSError as error:
            self.show_error(
                self.tr("Save project"),
                self.tr("Cannot save the project in “{0}”: {1}").format(
                    folder, error.strerror or error
                ),
            )
            return False
        self._mark_saved()
        self.statusBar().showMessage(self.tr("Project saved: {0}").format(folder), 10000)
        return True

    ##
    #  \brief Load the image of a project with its calibration and display choices.
    #
    #       The pairs are converted from lat/lon to world coordinates. Then the
    #       visibility, layer order, advanced mode and opacity are restored and
    #       the image panel shows. An unreadable image shows an error dialog.
    #
    # @param state         project.ImageState
    #
    def _restore_image(self, state):
        pairs = [(image, geo.latlon_to_world(*latlon)) for image, latlon in state.pairs]
        if not self.underlay.restore(
            state.file, pairs, state.transform, state.retouched, state.merged, state.preview
        ):
            self.show_error(
                self.tr("Open project"),
                self.tr("Cannot read the image “{0}”.").format(state.file),
            )
            return
        self.show_image_action.setChecked(state.visible)
        self.underlay.set_above(state.above)
        self.underlay.set_advanced(state.advanced)
        self.opacity_slider.setValue(state.opacity)
        self.image_panel.show()

    ##
    #  \brief Send the next downloads to a project or to temporary caches.
    #
    #       With a folder, new caches are made on its tiles, Overpass and
    #       elevation directories. Without one, the temporary caches made at start are
    #       used again. Existing files are not moved.
    #
    # @param folder        project folder, or None without project
    #
    def _use_caches(self, folder):
        if folder is None:
            self.tile_loader.set_cache(self._scratch_cache)
            self.router.set_cache(self._scratch_overpass)
            self.profile_controller.set_cache(self._scratch_elevation)
        else:
            self.tile_loader.set_cache(TileCache(project_io.tiles_dir(folder)))
            self.router.set_cache(OverpassCache(project_io.overpass_dir(folder)))
            self.profile_controller.set_cache(TileCache(project_io.elevation_dir(folder)))

    ##
    #  \brief Create a temporary directory removed when the window closes.
    #
    #       The directory is kept in a list that closeEvent() cleans up.
    #
    # @param prefix        directory name prefix
    # @return               directory path (str)
    #
    def _temp_dir(self, prefix):
        directory = tempfile.TemporaryDirectory(prefix=prefix)
        self._temp_dirs.append(directory)
        return directory.name

    ##
    #  \brief Follow a change of the open project: title, actions and saved state.
    #
    #       "Close project" is enabled only with a project open. The current
    #       state becomes the saved one, which also updates the title.
    #
    def _project_changed(self):
        self.close_project_action.setEnabled(self.project_dir is not None)
        self._mark_saved()

    ##
    #  \brief Take the current state as the saved one.
    #
    #       The window title is refreshed and the modified marker cleared.
    #
    def _mark_saved(self):
        self._saved_state = self.project_state()
        self._update_title()
        self._update_modified()

    ##
    #  \brief Show the project name in the window title.
    #
    #       Without a project, the title is just "Hike". The "[*]" placeholder
    #       lets Qt show the modified marker.
    #
    def _update_title(self):
        if self.project_dir is None:
            self.setWindowTitle("Hike[*]")
        else:
            self.setWindowTitle(f"Hike — {self.project_dir.name}[*]")

    ##
    #  \brief Show whether there are unsaved changes (asterisk in the title).
    #
    #       Called on every change of the track, the underlay or the opacity.
    #
    def _update_modified(self):
        self.setWindowModified(self.is_modified())

    # ---------------------------------------------------------------- slots

    ##
    #  \brief Handle search results.
    #
    #       No result is reported in the status bar. A single place is shown
    #       at once; several ones are offered in a list. Cancelling the list
    #       clears the status bar.
    #
    # @param query         text searched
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
    #       The error message stays in the status bar until replaced.
    #
    # @param query         text searched
    # @param message        error description
    #
    def _on_search_failed(self, query, message):
        self.statusBar().showMessage(self.tr("Search failed: {0}").format(message))

    ##
    #  \brief Route a map click: calibration pair entry first, then track.
    #
    #       When the underlay does not use the click, it places the point of
    #       interest awaited by "Add POI", or else goes to the track editor.
    #
    # @param x             world abscissa of the click
    # @param y              world ordinate of the click
    #
    def _on_map_clicked(self, x, y):
        if self.underlay.handle_click(x, y):
            return
        if self.add_poi_action.isChecked():
            self.place_poi(x, y)
        else:
            self.track_editor.click(x, y)

    ##
    #  \brief Route a press on the map to the track editor or the image editor.
    #
    #       During a calibration pair entry, or while "Add POI" waits for its
    #       place, no gesture starts. Otherwise the track editor is asked
    #       first, then the image editor, which moves the merged image in
    #       "advanced" mode.
    #
    # @param x             world abscissa of the press
    # @param y              world ordinate of the press
    # @return               gesture, or None to pan the map
    #
    def _on_map_pressed(self, x, y):
        if self.underlay.is_picking() or self.add_poi_action.isChecked():
            return None
        return self.track_editor.press(x, y) or self.image_editor.press(x, y)

    ##
    #  \brief Return the cursor to show over the map.
    #
    #       A cross shows while a pair waits for its map point. During another
    #       pair step the default cursor is kept. A cross also shows while
    #       "Add POI" waits for its place. Otherwise the image editor is
    #       asked first, then the track editor.
    #
    # @param x             world abscissa of the cursor
    # @param y              world ordinate of the cursor
    # @return               cursor shape or QCursor, or None for the default
    #
    def _on_map_hovered(self, x, y):
        if self.underlay.waits_for_map():
            return QtCore.Qt.CursorShape.CrossCursor
        if self.underlay.is_picking():
            return None
        if self.add_poi_action.isChecked():
            return QtCore.Qt.CursorShape.CrossCursor
        cursor = self.image_editor.hover(x, y)
        if cursor is None:
            cursor = self.track_editor.hover(x, y)
        return cursor

    ##
    #  \brief Cancel what is under way (Escape).
    #
    #       A calibration pair entry is cancelled first, then the placing of
    #       a point of interest; otherwise the selected point is dropped.
    #
    def cancel(self):
        if self.underlay.is_picking():
            self.underlay.cancel_pair()
        elif self.add_poi_action.isChecked():
            self.add_poi_action.setChecked(False)
        else:
            self.track_editor.clear_selection()

    ##
    #  \brief Place a point of interest where the map was clicked.
    #
    #       The "Add POI" action is unchecked, then the name and kind are
    #       asked. The point is added as one undoable step, and selected in
    #       "Draw track" mode. Cancelling the dialog adds nothing.
    #
    # @param x             world abscissa of the click
    # @param y              world ordinate of the click
    # @return               True when a point of interest was added
    #
    def place_poi(self, x, y):
        self.add_poi_action.setChecked(False)
        mark = self.track_editor.edit_mark(POI, None)
        if mark is None:
            return False
        before = self.track.snapshot()
        index = self.track.add_poi(geo.world_to_latlon(x, y), mark)
        self.track_editor.push(self.tr("Add POI"), before)
        if self.track_editor.is_enabled():
            self.track_editor.select(POI, index)
        return True

    ##
    #  \brief Wait, or stop waiting, for the place of a point of interest.
    #
    #       The status bar tells what to do while waiting.
    #
    # @param enabled       True when "Add POI" is checked
    #
    def _set_poi_mode(self, enabled):
        if enabled:
            self.hint_label.setText(self.tr("Click the place of the point of interest."))
        else:
            self._show_draw_hint(self.draw_action.isChecked())

    ##
    #  \brief Give the profile the labels of the marked waypoints.
    #
    #       A marked waypoint is labelled by its name, or by its kind when
    #       it has no name.
    #
    def _update_profile_marks(self):
        self.profile_view.set_marks(
            None if mark is None else mark.name or kind_label(mark.kind)
            for mark in self.track.marks()
        )

    ##
    #  \brief Follow the selection of the track editor.
    #
    #       The map rings the selected point, and "Delete selected point" is
    #       enabled only with a selection.
    #
    def _on_selection_changed(self):
        selection = self.track_editor.selection
        self.track_layer.set_selection(selection)
        self.delete_point_action.setEnabled(selection is not None)

    ##
    #  \brief Turn the "Draw track" mode on or off.
    #
    #       The track editor is enabled or disabled and the status bar hint
    #       is updated.
    #
    # @param enabled       True to draw the track
    #
    def _set_draw_mode(self, enabled):
        self.track_editor.set_enabled(enabled)
        self._show_draw_hint(enabled)

    ##
    #  \brief Show in the status bar how to draw the track.
    #
    #       In draw mode the hint is the tooltip of "Draw track". Otherwise it
    #       tells how to enter that mode.
    #
    # @param enabled       True when the "Draw track" mode is on
    #
    def _show_draw_hint(self, enabled):
        if enabled:
            self.hint_label.setText(self.draw_action.toolTip())
        else:
            self.hint_label.setText(self.tr('Press T or click "Draw track" to edit the track.'))

    ##
    #  \brief Choose the mode of the new segments.
    #
    #       Only the default mode of the track changes; existing segments
    #       keep their mode.
    #
    # @param enabled       True to follow the paths, False for straight
    #                       lines
    #
    def _set_follow_paths(self, enabled):
        self.track.default_mode = ROUTED if enabled else STRAIGHT

    ##
    #  \brief Show how many segments wait for their route.
    #
    #       The routing label hides when nothing is pending. "Retry failed
    #       routes" is enabled only while a segment has failed.
    #
    # @param count         number of pending segments
    #
    def _show_routing(self, count):
        self.routing_label.setText(self.tr("Routing… ({0})").format(count) if count else "")
        self.routing_label.setVisible(bool(count))
        self.retry_routes_action.setEnabled(
            any(segment.status == FAILED for segment in self.track.segments())
        )

    ##
    #  \brief Report a segment left as a straight line.
    #
    #       The reason shows in the status bar for ten seconds.
    #
    # @param text          reason given by the router
    #
    def _show_routing_failure(self, text):
        self.statusBar().showMessage(self.tr("No route: {0}").format(text), 10000)

    ##
    #  \brief Show the track length and update the track actions.
    #
    #       "Clear track" needs at least one waypoint, "Export GPX" at least
    #       two.
    #
    def _on_track_changed(self):
        locale = QtCore.QLocale()
        length = format_length(
            self.track.length_metres(),
            lambda value, decimals: locale.toString(float(value), "f", decimals),
        )
        self.length_label.setText(self.tr("Length: {0}").format(length))
        self.clear_track_action.setEnabled(len(self.track) > 0)
        self.export_gpx_action.setEnabled(len(self.track) >= 2)

    ##
    #  \brief Show the climb, descent and elevation range of the track.
    #
    #       The label hides without profile.
    #
    # @param profile        elevation.Profile, or None
    #
    def _show_elevation(self, profile):
        if profile is None:
            self.elevation_label.setText("")
            self.elevation_label.hide()
            return
        locale = QtCore.QLocale()

        def metres(value):
            return locale.toString(float(round(value)), "f", 0)

        self.elevation_label.setText(
            self.tr("↑ {0} m ↓ {1} m · {2}–{3} m").format(
                metres(profile.climb),
                metres(profile.descent),
                metres(profile.minimum),
                metres(profile.maximum),
            )
        )
        self.elevation_label.show()

    ##
    #  \brief Report elevation data that could not be downloaded.
    #
    #       The reason shows in the status bar for ten seconds.
    #
    # @param text          error message
    #
    def _show_elevation_failure(self, text):
        self.statusBar().showMessage(self.tr("No elevation data: {0}").format(text), 10000)

    ##
    #  \brief Show a pair entry hint in the status bar.
    #
    #       The hint stays until the underlay sends another one or an empty
    #       text.
    #
    # @param text          hint; empty clears the status bar
    #
    def _show_underlay_message(self, text):
        if text:
            self.statusBar().showMessage(text)
        else:
            self.statusBar().clearMessage()

    ##
    #  \brief Show the zoom level in the status bar.
    #
    #       Called when the map view changes its zoom.
    #
    # @param zoom          zoom level
    #
    def _show_zoom(self, zoom):
        self.zoom_label.setText(self.tr("Zoom {0}").format(zoom))

    ##
    #  \brief Show the cursor coordinates in the status bar.
    #
    #       The coordinates are written in degrees with five decimals.
    #
    # @param lat           latitude, degrees
    # @param lon            longitude, degrees
    #
    def _show_cursor(self, lat, lon):
        self.cursor_label.setText(f"{lat:.5f}°, {lon:.5f}°")

    ##
    #  \brief Ask about unsaved changes, then clean up before the window closes.
    #
    #       Cancelling keeps the window open. Otherwise the tile loaders, place
    #       search and router are shut down and the temporary caches removed.
    #
    # @param event         close event
    #
    def closeEvent(self, event):
        if not self.confirm_discard():
            event.ignore()
            return
        self.tile_loader.shutdown()
        self.elevation_loader.shutdown()
        self.place_search.shutdown()
        self.router.shutdown()
        for directory in self._temp_dirs:
            directory.cleanup()
        self._temp_dirs = []
        super().closeEvent(event)
