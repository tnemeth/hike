# Translation table of the error messages of the Qt-free modules.

import ast
import json
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from hike import messages, project  # noqa: E402
from hike.project import ProjectError  # noqa: E402
from hike.routing import NoRoute  # noqa: E402

SOURCE_DIR = Path(messages.__file__).resolve().parent


##
#  \brief Return the literal messages of the exceptions raised in a module.
#
#       Only "raise Name("literal", ...)" statements count, for the given
#       exception names.
#
# @param module         file name in src/hike
# @param names          exception class names
# @return               set of messages
#
def raised_messages(module, names):
    tree = ast.parse((SOURCE_DIR / module).read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
            continue
        func = node.exc.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        args = node.exc.args
        if name in names and args and isinstance(args[0], ast.Constant):
            found.add(args[0].value)
    return found


##
#  \brief Every message raised by the Qt-free modules is in the table.
#
def test_every_message_is_known():
    raised = (
        raised_messages("routing.py", {"NoRoute", "OverpassError"})
        | raised_messages("calibration.py", {"ValueError"})
        | raised_messages("project.py", {"ProjectError"})
        | raised_messages("gpx_import.py", {"GpxImportError"})
    )
    assert len(raised) == 19
    assert raised <= messages.known_messages()


##
#  \brief Without translator, messages stay in English, with their values.
#
# @param qapp           QApplication fixture from pytest-qt
# @param tmp_path       pytest temporary directory
#
def test_english_without_translator(qapp, tmp_path):
    assert messages.translated(NoRoute("no path joins the waypoints")) == (
        "no path joins the waypoints"
    )
    (tmp_path / project.PROJECT_FILE).write_text(
        json.dumps({"format": project.FORMAT_NAME, "version": 99}), encoding="utf-8"
    )
    with pytest.raises(ProjectError) as info:
        project.read_project(tmp_path)
    assert messages.translated(info.value) == str(info.value)
    assert "99" in str(info.value)


##
#  \brief Unknown messages are returned unchanged.
#
# @param qapp           QApplication fixture from pytest-qt
#
def test_unknown_message(qapp):
    assert messages.translated(ValueError("strange")) == "strange"
    assert messages.translated_text("strange") == "strange"


##
#  \brief "routing failed: <detail>" is a template whose detail is translated too.
#
# @param qapp           QApplication fixture from pytest-qt
# @param monkeypatch    pytest monkeypatch fixture
#
def test_routing_failed(qapp, monkeypatch):
    def fake(context, text):
        return "<" + text + ">"

    monkeypatch.setattr(messages.QtCore.QCoreApplication, "translate", fake)
    assert messages.translated_text("routing failed: Overpass is busy, retry later") == (
        "<routing failed: <Overpass is busy, retry later>>"
    )
    assert messages.translated_text("routing failed: boom") == "<routing failed: boom>"
    error = ProjectError("{0} is not a Hike project", "project.json")
    assert messages.translated(error) == "<project.json is not a Hike project>"
