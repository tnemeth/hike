# Project folder: project.json, a copy of the image and the caches.
#
# <folder>/
#     project.json      start position, image calibration, track
#     image.<ext>       copy of the image
#     cache/tiles/      map tiles, kept as long as the project exists
#     cache/overpass/   paths downloaded for the routing
#     cache/elevation/  elevation tiles
#
# This module does not use Qt, so it can be tested without a display.

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from hike.track import OTHER, Mark, Poi, as_mark

PROJECT_FILE = "project.json"
CACHE_DIR = "cache"
TILES_DIR = "tiles"
OVERPASS_DIR = "overpass"
ELEVATION_DIR = "elevation"
IMAGE_STEM = "image"
FORMAT_NAME = "hike-project"
FORMAT_VERSION = 2


##
#  \brief Error raised when a project cannot be read.
#
#       Its message is meant for the user: it names project.json and the cause,
#       such as an I/O error, invalid JSON or an unsupported format version.
#       The English template and its values are kept apart, so that the
#       interface can translate the message (see hike.messages).
#
class ProjectError(Exception):
    ##
    #  \brief Build the error from a message template and its values.
    #
    #       The message, str(error), is the template filled with the values.
    #
    # @param template       English message with {0}, {1}… placeholders
    # @param values         values of the placeholders
    #
    def __init__(self, template, *values):
        super().__init__(template.format(*values))
        ## English message template.
        self.template = template
        ## Values of the placeholders, in order.
        self.values = values


##
#  \brief State of the underlay image in a project.
#
#       It holds the calibration and the display options of the image, so that
#       reopening a project restores the image as it was left.
#
@dataclass
class ImageState:
    ## Absolute path of the image file.
    file: str
    ## Calibration pairs: list of ((u, v) image pixel, (lat, lon) map point).
    pairs: list = field(default_factory=list)
    ## 2×3 transform (image → world) as nested lists, or None.
    transform: list = None
    ## True when the transform was retouched by hand ("advanced" mode).
    retouched: bool = False
    ## True when the image is merged with the map.
    merged: bool = False
    ## True when the preview is on.
    preview: bool = False
    ## True when the image may be shown on the map.
    visible: bool = True
    ## True when the image is drawn above the map tiles.
    above: bool = True
    ## True when the "advanced" mode is on.
    advanced: bool = False
    ## Opacity slider value, percent.
    opacity: int = 100


##
#  \brief Content of a project.
#
#       This is the in-memory form of project.json, without the format header.
#       Every field has an empty default, which describes a blank project.
#
@dataclass
class ProjectData:
    ## Start position (lat, lon, zoom), or None.
    start: tuple = None
    ## ImageState, or None without image.
    image: ImageState = None
    ## Waypoints, list of (lat, lon).
    waypoints: list = field(default_factory=list)
    ## Segments, list of (mode, geometry, status); geometry is a tuple of
    #  (lat, lon).
    segments: list = field(default_factory=list)
    ## Marks of the waypoints, list of hike.track.Mark or None; empty when
    #  no waypoint is marked.
    marks: list = field(default_factory=list)
    ## Points of interest, list of hike.track.Poi.
    pois: list = field(default_factory=list)


# ------------------------------------------------------------------ folders


##
#  \brief Return the project file of a folder.
#
#       Only builds the path; the file may not exist.
#
# @param folder         project folder
# @return               Path of project.json
#
def project_file(folder):
    return Path(folder) / PROJECT_FILE


##
#  \brief Return the tile cache directory of a project.
#
#       Only builds the path; the directory is not created here.
#
# @param folder         project folder
# @return               Path of cache/tiles
#
def tiles_dir(folder):
    return Path(folder) / CACHE_DIR / TILES_DIR


##
#  \brief Return the Overpass cache directory of a project.
#
#       Only builds the path; the directory is not created here.
#
# @param folder         project folder
# @return               Path of cache/overpass
#
def overpass_dir(folder):
    return Path(folder) / CACHE_DIR / OVERPASS_DIR


##
#  \brief Return the elevation tile cache directory of a project.
#
#       Only builds the path; the directory is not created here.
#
# @param folder         project folder
# @return               Path of cache/elevation
#
def elevation_dir(folder):
    return Path(folder) / CACHE_DIR / ELEVATION_DIR


##
#  \brief Tell whether a folder holds a project.
#
#       Only the presence of project.json is checked, not its content.
#
# @param folder         folder to check
# @return               True when project.json exists
#
def is_project(folder):
    return project_file(folder).is_file()


##
#  \brief Tell whether a folder can receive a new project.
#
#       This avoids mixing a new project with unrelated files. A path to an
#       existing regular file is refused.
#
# @param folder         folder to check
# @return               True when it does not exist yet or is an empty
#                       directory
#
def is_usable_new_folder(folder):
    folder = Path(folder)
    if not folder.exists():
        return True
    return folder.is_dir() and not any(folder.iterdir())


# ------------------------------------------------------------- read, write


##
#  \brief Write a project file, atomically.
#
#       The file is written under a temporary name, then renamed. The image
#       path is stored relative to the folder when the image lies in it.
#
# @param folder         project folder (created when needed)
# @param data           ProjectData
#
def write_project(folder, data):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_to_dict(folder, data), indent=2, ensure_ascii=False) + "\n"
    path = project_file(folder)
    tmp = path.with_name(f"{path.name}.part")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


##
#  \brief Read a project file.
#
#       The format name and version are checked before the content is decoded.
#       Every read or decoding error is turned into a ProjectError.
#
# @param folder         project folder
# @return               ProjectData; the image path is absolute
# @throws ProjectError  when the file is missing, invalid or too recent
#
def read_project(folder):
    folder = Path(folder)
    try:
        content = json.loads(project_file(folder).read_text(encoding="utf-8"))
    except OSError as error:
        reason = error.strerror or error
        raise ProjectError("cannot read {0}: {1}", PROJECT_FILE, reason) from error
    except ValueError as error:
        raise ProjectError("{0} is not valid JSON: {1}", PROJECT_FILE, error) from error
    if not isinstance(content, dict) or content.get("format") != FORMAT_NAME:
        raise ProjectError("{0} is not a Hike project", PROJECT_FILE)
    version = content.get("version")
    if not isinstance(version, int) or version < 1:
        raise ProjectError("{0} has no valid format version", PROJECT_FILE)
    if version > FORMAT_VERSION:
        raise ProjectError(
            "{0} uses format version {1}; this version of Hike reads up to version {2}",
            PROJECT_FILE,
            version,
            FORMAT_VERSION,
        )
    try:
        return _from_dict(folder, content)
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise ProjectError("{0} is damaged: {1}", PROJECT_FILE, repr(error)) from error


# ---------------------------------------------------------------- contents


##
#  \brief Copy an image into a project folder.
#
#       The copy is named image.<ext>, with the extension of the source in
#       lower case. Older copies with another extension are removed.
#
# @param source         image file
# @param folder         project folder
# @return               Path of the copy
#
def copy_image(source, folder):
    source = Path(source)
    target = Path(folder) / f"{IMAGE_STEM}{source.suffix.lower()}"
    if not _same_file(source, target):
        tmp = target.with_name(f"{target.name}.part")
        shutil.copyfile(source, tmp)
        tmp.replace(target)
    remove_image_copies(folder, keep=target)
    return target


##
#  \brief Remove the image copies of a project folder.
#
#       Every regular file named image.* is deleted, except the one with the
#       same name as keep.
#
# @param folder         project folder
# @param keep           copy to keep (Path), or None to remove them all
#
def remove_image_copies(folder, keep=None):
    for path in Path(folder).glob(f"{IMAGE_STEM}.*"):
        if path.is_file() and (keep is None or path.name != Path(keep).name):
            path.unlink()


##
#  \brief Move the content of a cache directory into another one.
#
#       Existing files of the target are kept; the source duplicates are
#       dropped. The source directory itself stays, empty.
#
# @param source         cache directory to empty
# @param target         cache directory receiving the files
#
def move_cache(source, target):
    source, target = Path(source), Path(target)
    if not source.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir():
        destination = target / entry.name
        if entry.is_dir() and not entry.is_symlink():
            if destination.exists():
                move_cache(entry, destination)
                shutil.rmtree(entry, ignore_errors=True)
            else:
                shutil.move(str(entry), str(destination))
        elif destination.exists():
            entry.unlink()
        else:
            shutil.move(str(entry), str(destination))


##
#  \brief Copy the content of a cache directory into another one.
#
#       The target is created when needed and files with the same name are
#       overwritten. A missing source does nothing.
#
# @param source         cache directory to copy
# @param target         cache directory receiving the files
#
def copy_cache(source, target):
    source = Path(source)
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)


# ---------------------------------------------------------------- helpers


##
#  \brief Tell whether two paths name the same existing file.
#
#       A missing file or any other OS error gives False instead of raising.
#
# @param a              first path
# @param b              second path
# @return               True when both exist and are the same file
#
def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


##
#  \brief Convert a project to its JSON form.
#
#       Adds the format name and version. Values are cast to plain floats, ints
#       and bools, and an image inside the folder is stored by its name only.
#
# @param folder         project folder
# @param data           ProjectData
# @return               dict ready for json.dumps
#
def _to_dict(folder, data):
    start = None
    if data.start is not None:
        lat, lon, zoom = data.start
        start = {"lat": float(lat), "lon": float(lon), "zoom": int(zoom)}
    image = None
    if data.image is not None:
        state = data.image
        path = Path(state.file)
        name = path.name if path.parent.resolve() == Path(folder).resolve() else str(path)
        image = {
            "file": name,
            "pairs": [
                {"image": [float(u), float(v)], "map": [float(lat), float(lon)]}
                for (u, v), (lat, lon) in state.pairs
            ],
            "transform": state.transform,
            "retouched": bool(state.retouched),
            "merged": bool(state.merged),
            "preview": bool(state.preview),
            "visible": bool(state.visible),
            "above": bool(state.above),
            "advanced": bool(state.advanced),
            "opacity": int(state.opacity),
        }
    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "start": start,
        "image": image,
        "track": {
            "waypoints": [[float(lat), float(lon)] for lat, lon in data.waypoints],
            "segments": [
                {
                    "mode": mode,
                    "status": status,
                    "geometry": [[float(lat), float(lon)] for lat, lon in geometry],
                }
                for mode, geometry, status in data.segments
            ],
            "marks": [_mark_to_dict(mark) for mark in data.marks],
            "pois": [
                {"lat": float(poi.point[0]), "lon": float(poi.point[1]), **_mark_to_dict(poi.mark)}
                for poi in data.pois
            ],
        },
    }


##
#  \brief Convert a mark to its JSON form.
#
# @param mark           hike.track.Mark, or None
# @return               {"name", "type"}, or None
#
def _mark_to_dict(mark):
    if mark is None:
        return None
    return {"name": str(mark.name), "type": str(mark.kind)}


##
#  \brief Build a mark from its JSON form.
#
#       An unknown type becomes "other".
#
# @param values         {"name", "type"}, or None
# @return               hike.track.Mark, or None
#
def _mark_from_dict(values):
    if values is None:
        return None
    return as_mark(Mark(str(values.get("name", "")), str(values.get("type", OTHER))))


##
#  \brief Build a project from its JSON form.
#
#       Missing optional keys take their defaults and the opacity is clamped to
#       [0, 100]. Malformed data raises KeyError, TypeError, ValueError or
#       IndexError, which read_project() turns into a ProjectError.
#
# @param folder         project folder
# @param content        dict read from project.json
# @return               ProjectData
#
def _from_dict(folder, content):
    start = content.get("start")
    if start is not None:
        start = (float(start["lat"]), float(start["lon"]), int(start["zoom"]))
    image = content.get("image")
    if image is not None:
        transform = image.get("transform")
        if transform is not None:
            transform = [[float(value) for value in row] for row in transform]
            if len(transform) != 2 or any(len(row) != 3 for row in transform):
                raise ValueError("the image transform must be 2×3")
        image = ImageState(
            file=str(Path(folder) / image["file"]),
            pairs=[
                (_pair_point(pair["image"]), _pair_point(pair["map"]))
                for pair in image.get("pairs", [])
            ],
            transform=transform,
            retouched=bool(image.get("retouched", False)),
            merged=bool(image.get("merged", False)),
            preview=bool(image.get("preview", False)),
            visible=bool(image.get("visible", True)),
            above=bool(image.get("above", True)),
            advanced=bool(image.get("advanced", False)),
            opacity=min(100, max(0, int(image.get("opacity", 100)))),
        )
    track = content.get("track") or {}
    waypoints = [_pair_point(point) for point in track.get("waypoints", [])]
    segments = [
        (
            str(segment["mode"]),
            tuple(_pair_point(point) for point in segment["geometry"]),
            str(segment.get("status", "ok")),
        )
        for segment in track.get("segments", [])
    ]
    marks = [_mark_from_dict(mark) for mark in track.get("marks", [])]
    pois = [
        Poi((float(poi["lat"]), float(poi["lon"])), _mark_from_dict(poi))
        for poi in track.get("pois", [])
    ]
    return ProjectData(
        start=start, image=image, waypoints=waypoints, segments=segments, marks=marks, pois=pois
    )


##
#  \brief Read a pair of numbers.
#
#       A list of another length raises ValueError, and a non-number raises
#       TypeError or ValueError.
#
# @param values         list of two numbers
# @return               (float, float)
#
def _pair_point(values):
    first, second = values
    return float(first), float(second)
