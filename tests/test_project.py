# Project folder tests: project.json round trip, format checks, image copy
# and cache moves (no Qt).

import json

import pytest

from hike import project
from hike.project import ImageState, ProjectData, ProjectError
from hike.track import Mark, Poi


##
#  \brief Build a project with every field set.
#
# @param image          absolute path of the image
# @return               ProjectData
#
def full_project(image):
    return ProjectData(
        start=(45.18, 5.72, 14),
        image=ImageState(
            file=str(image),
            pairs=[((0.0, 0.0), (45.2, 5.7)), ((400.0, 300.0), (45.1, 5.8))],
            transform=[[0.1, 0.0, 104.0], [0.0, 0.1, 53.0]],
            retouched=True,
            merged=True,
            preview=False,
            visible=False,
            above=False,
            advanced=True,
            opacity=35,
        ),
        waypoints=[(45.0, 5.0), (45.1, 5.1)],
        segments=[("routed", ((45.0, 5.0), (45.05, 5.02), (45.1, 5.1)), "ok")],
        marks=[Mark("Col", "pass"), None],
        pois=[Poi((45.05, 5.1), Mark("", "water"))],
    )


##
#  \brief A written project reads back identical.
#
# @param tmp_path       pytest temporary directory
#
def test_round_trip(tmp_path):
    data = full_project(tmp_path / "image.png")
    project.write_project(tmp_path, data)
    assert project.is_project(tmp_path)
    assert project.read_project(tmp_path) == data


##
#  \brief The image path is stored relative to the project folder.
#
# @param tmp_path       pytest temporary directory
#
def test_image_path_is_relative(tmp_path):
    project.write_project(tmp_path, full_project(tmp_path / "image.png"))
    content = json.loads((tmp_path / project.PROJECT_FILE).read_text(encoding="utf-8"))
    assert content["image"]["file"] == "image.png"
    assert content["format"] == project.FORMAT_NAME
    assert content["version"] == project.FORMAT_VERSION


##
#  \brief A segment without status (lot 6 projects) reads as "ok".
#
# @param tmp_path       pytest temporary directory
#
def test_segment_status_defaults_to_ok(tmp_path):
    content = {
        "format": project.FORMAT_NAME,
        "version": 1,
        "track": {
            "waypoints": [[45.0, 5.0], [45.1, 5.1]],
            "segments": [{"mode": "straight", "geometry": [[45.0, 5.0], [45.1, 5.1]]}],
        },
    }
    (tmp_path / project.PROJECT_FILE).write_text(json.dumps(content), encoding="utf-8")
    data = project.read_project(tmp_path)
    assert data.segments == [("straight", ((45.0, 5.0), (45.1, 5.1)), "ok")]
    assert data.marks == [] and data.pois == []


##
#  \brief An unknown type of mark reads as "other".
#
# @param tmp_path       pytest temporary directory
#
def test_unknown_mark_type(tmp_path):
    content = {
        "format": project.FORMAT_NAME,
        "version": 2,
        "track": {
            "waypoints": [[45.0, 5.0]],
            "marks": [{"name": "Lac", "type": "lake"}],
            "pois": [{"lat": 45.1, "lon": 5.1, "name": "Gîte", "type": "inn"}],
        },
    }
    (tmp_path / project.PROJECT_FILE).write_text(json.dumps(content), encoding="utf-8")
    data = project.read_project(tmp_path)
    assert data.marks == [Mark("Lac", "other")]
    assert data.pois == [Poi((45.1, 5.1), Mark("Gîte", "other"))]


##
#  \brief An empty project (no start, no image, no track) round-trips.
#
# @param tmp_path       pytest temporary directory
#
def test_empty_project(tmp_path):
    project.write_project(tmp_path, ProjectData())
    assert project.read_project(tmp_path) == ProjectData()


##
#  \brief Missing, invalid, foreign, too recent or damaged files raise ProjectError.
#
# @param tmp_path       pytest temporary directory
#
def test_read_errors(tmp_path):
    with pytest.raises(ProjectError):
        project.read_project(tmp_path)
    path = tmp_path / project.PROJECT_FILE
    contents = [
        "{not json",
        json.dumps({"format": "other", "version": 1}),
        json.dumps({"format": project.FORMAT_NAME, "version": "one"}),
        json.dumps({"format": project.FORMAT_NAME, "version": project.FORMAT_VERSION + 1}),
        json.dumps({"format": project.FORMAT_NAME, "version": 1, "start": {"lat": 1}}),
        json.dumps(
            {
                "format": project.FORMAT_NAME,
                "version": 1,
                "image": {"file": "image.png", "transform": [[1, 0], [0, 1]]},
            }
        ),
    ]
    for text in contents:
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ProjectError):
            project.read_project(tmp_path)


##
#  \brief A too recent format names both versions.
#
# @param tmp_path       pytest temporary directory
#
def test_newer_version_message(tmp_path):
    (tmp_path / project.PROJECT_FILE).write_text(
        json.dumps({"format": project.FORMAT_NAME, "version": 99}), encoding="utf-8"
    )
    with pytest.raises(ProjectError, match="99"):
        project.read_project(tmp_path)


##
#  \brief Only a missing folder or an empty one can receive a new project.
#
# @param tmp_path       pytest temporary directory
#
def test_usable_new_folder(tmp_path):
    assert project.is_usable_new_folder(tmp_path / "new")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert project.is_usable_new_folder(empty)
    (empty / "file").write_text("x")
    assert not project.is_usable_new_folder(empty)
    assert not project.is_usable_new_folder(empty / "file")


##
#  \brief The image is copied as image.<ext>, replacing any older copy.
#
# @param tmp_path       pytest temporary directory
#
def test_copy_image(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    png = tmp_path / "Scan.PNG"
    png.write_bytes(b"png data")
    copy = project.copy_image(png, folder)
    assert copy == folder / "image.png"
    assert copy.read_bytes() == b"png data"
    assert project.copy_image(copy, folder) == copy

    jpeg = tmp_path / "photo.jpg"
    jpeg.write_bytes(b"jpeg data")
    copy = project.copy_image(jpeg, folder)
    assert copy == folder / "image.jpg"
    assert sorted(path.name for path in folder.iterdir()) == ["image.jpg"]

    project.remove_image_copies(folder)
    assert not any(folder.iterdir())


##
#  \brief Moving a cache merges it into the target and empties the source.
#
#       Files already in the target are kept.
#
# @param tmp_path       pytest temporary directory
#
def test_move_cache(tmp_path):
    source = tmp_path / "temp"
    target = tmp_path / "project" / "cache" / "tiles"
    (source / "12" / "2100").mkdir(parents=True)
    (source / "12" / "2100" / "1400.png").write_bytes(b"a")
    (source / "12" / "2100" / "1401.png").write_bytes(b"source")
    (source / "13" / "4200").mkdir(parents=True)
    (source / "13" / "4200" / "2800.png").write_bytes(b"c")
    (target / "12" / "2100").mkdir(parents=True)
    (target / "12" / "2100" / "1401.png").write_bytes(b"target")

    project.move_cache(source, target)
    assert (target / "12" / "2100" / "1400.png").read_bytes() == b"a"
    assert (target / "12" / "2100" / "1401.png").read_bytes() == b"target"
    assert (target / "13" / "4200" / "2800.png").read_bytes() == b"c"
    assert source.is_dir() and not any(source.iterdir())

    project.move_cache(tmp_path / "missing", target)


##
#  \brief Copying a cache leaves the source untouched.
#
# @param tmp_path       pytest temporary directory
#
def test_copy_cache(tmp_path):
    source = tmp_path / "a"
    (source / "3" / "4").mkdir(parents=True)
    (source / "3" / "4" / "5.png").write_bytes(b"tile")
    target = tmp_path / "b"
    project.copy_cache(source, target)
    assert (target / "3" / "4" / "5.png").read_bytes() == b"tile"
    assert (source / "3" / "4" / "5.png").exists()


##
#  \brief An imported segment keeps its mode and its whole geometry.
#
# @param tmp_path       pytest temporary directory
#
def test_imported_segment_round_trip(tmp_path):
    geometry = ((45.0, 5.0), (45.01, 5.02), (45.03, 5.01), (45.1, 5.1))
    data = project.ProjectData(
        start=None,
        image=None,
        waypoints=[(45.0, 5.0), (45.1, 5.1)],
        segments=[("imported", geometry, "ok")],
    )
    project.write_project(tmp_path, data)
    assert project.read_project(tmp_path).segments == [("imported", geometry, "ok")]
