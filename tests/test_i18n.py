# Translation loading tests.

import pytest

from hike.i18n import install_translators
from hike.qt import QtWidgets


##
#  \brief Provide the application object shared by the tests of this module.
#
# @return               existing QApplication, or a new one
#
@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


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
