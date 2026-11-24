# Translation loading tests, and checks of the French translation.

import importlib
import inspect
import re
import xml.etree.ElementTree as ET

import pytest

from hike import i18n
from hike.i18n import install_translators
from hike.qt import QtCore, QtWidgets

FRENCH_TS = i18n.TRANSLATIONS_DIR / "hike_fr.ts"
FRENCH_QM = i18n.TRANSLATIONS_DIR / "hike_fr.qm"
PLACEHOLDER = re.compile(r"\{\d+(?::[^}]*)?\}")


##
#  \brief Provide the application object shared by the tests of this module.
#
# @return               existing QApplication, or a new one
#
@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


##
#  \brief Restore the default locale and remove the translators after a test.
#
#       install_translators() changes the default QLocale and installs
#       translators on the application; other tests expect neither.
#
# @param app            application object
#
@pytest.fixture(autouse=True)
def clean_language(app):
    locale = QtCore.QLocale()
    installed = []
    yield installed
    for translator in installed:
        app.removeTranslator(translator)
    QtCore.QLocale.setDefault(locale)


##
#  \brief English is the source language: no translator is installed.
#
# @param app            application object
# @param language       English language code, or empty string
#
@pytest.mark.parametrize("language", ["en", "en_GB", ""])
def test_english_installs_nothing(app, language):
    assert install_translators(app, language) == []


##
#  \brief An unknown language has no file: the interface stays in English.
#
# @param app            application object
#
def test_unknown_language_falls_back_to_english(app):
    assert install_translators(app, "xx") == []


##
#  \brief The first English or translated language of the list wins.
#
# @param languages      preferred languages, most wanted first
# @param expected       chosen language
#
@pytest.mark.skipif(not FRENCH_QM.exists(), reason="run tools/docker.sh tr first")
@pytest.mark.parametrize(
    ("languages", "expected"),
    [
        (["fr-FR", "fr", "en-US"], "fr_FR"),
        (["de-DE", "fr", "en"], "fr"),
        (["en-GB", "fr-FR"], "en_GB"),
        (["de-DE", "de"], "en"),
        (["C"], "en"),
        ([], "en"),
    ],
)
def test_choose_language(languages, expected):
    assert i18n.choose_language(languages) == expected


##
#  \brief A regional variant uses the translation of its language.
#
@pytest.mark.skipif(not FRENCH_QM.exists(), reason="run tools/docker.sh tr first")
def test_has_translation():
    assert i18n.has_translation("fr")
    assert i18n.has_translation("fr_CA")
    assert not i18n.has_translation("de_DE")


##
#  \brief Without a language, the default locale is left to the system.
#
# @param app            application object
# @param clean_language translators to remove after the test
#
def test_system_language_keeps_number_format(app, clean_language):
    QtCore.QLocale.setDefault(QtCore.QLocale("de_DE"))
    clean_language.extend(install_translators(app))
    assert QtCore.QLocale().name() == "de_DE"


##
#  \brief Return the messages of the French translation source.
#
# @return               list of (context name, source, translation element)
#
def french_messages():
    root = ET.parse(FRENCH_TS).getroot()
    return [
        (context.findtext("name"), message.findtext("source"), message.find("translation"))
        for context in root.iter("context")
        for message in context.iter("message")
    ]


##
#  \brief Every French message is translated and keeps the placeholders.
#
def test_french_translation_complete():
    entries = french_messages()
    assert entries
    for context, source, translation in entries:
        where = f"{context}: {source!r}"
        assert translation.get("type") is None, where
        assert translation.text, where
        assert sorted(PLACEHOLDER.findall(source)) == sorted(
            PLACEHOLDER.findall(translation.text)
        ), where


##
#  \brief Every context is a QObject class of the code, "Messages" or "Kinds".
#
#       Qt looks translations up under the class name of the object whose
#       tr() is called. A tr() call written in another class would end up in
#       a context that Qt never asks for. The error messages and the kinds of
#       marks are translated with explicit contexts.
#
def test_french_contexts_are_qobject_classes():
    classes = {"Messages", "Kinds"}
    for path in i18n.TRANSLATIONS_DIR.parent.glob("*.py"):
        if path.stem == "__main__":
            continue
        module = importlib.import_module(f"hike.{path.stem}")
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == module.__name__ and issubclass(cls, QtCore.QObject):
                classes.add(name)
    contexts = {context for context, _, _ in french_messages()}
    assert contexts <= classes


##
#  \brief With the compiled file, the interface and the messages are in French.
#
# @param app            application object
# @param clean_language translators to remove after the test
#
@pytest.mark.skipif(not FRENCH_QM.exists(), reason="run tools/docker.sh tr first")
def test_french_installed(app, clean_language):
    from hike import messages

    clean_language.extend(install_translators(app, "fr"))
    assert clean_language
    translate = QtCore.QCoreApplication.translate
    assert translate("MainWindow", "&File") != "&File"
    assert messages.translated_text("no path joins the waypoints") != (
        "no path joins the waypoints"
    )
    assert QtCore.QLocale().decimalPoint() == ","
