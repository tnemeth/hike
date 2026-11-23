# Interface translation loading (see D3).
#
# The interface is written in English. Translations are compiled Qt files
# named hike_<language>.qm, stored in the "translations" package directory.

from pathlib import Path

from hike.qt import QtCore, qt_translations_path

TRANSLATIONS_DIR = Path(__file__).resolve().parent / "translations"


##
#  \brief Load the translators matching a language and install them.
#
#       English needs no translator. For any other language, Qt's own
#       translation (standard dialogs) and the application translation are
#       loaded when their files exist; missing files are silently skipped
#       so the interface falls back to English. The language also becomes
#       the default QLocale, so numbers use its decimal separator.
#
# @param app            running QApplication; translators are installed on it
# @param language       language code such as "fr" or "fr_FR"; None selects
#                       the system locale
# @return               list of installed QTranslator objects (they must stay
#                       referenced for the application lifetime)
#
def install_translators(app, language=None):
    if language is None:
        language = QtCore.QLocale.system().name()
    language = language.strip()
    if language:
        QtCore.QLocale.setDefault(QtCore.QLocale(language))
    if not language or language.split("_")[0].lower() == "en":
        return []

    installed = []
    candidates = [
        ("qtbase", qt_translations_path()),
        ("hike", str(TRANSLATIONS_DIR)),
    ]
    for prefix, directory in candidates:
        translator = QtCore.QTranslator(app)
        if translator.load(f"{prefix}_{language}", directory):
            app.installTranslator(translator)
            installed.append(translator)
    return installed
