# Interface translation loading.
#
# The interface is written in English. Translations are compiled Qt files
# named hike_<language>.qm, stored in the "translations" package directory.

from pathlib import Path

from hike.qt import QtCore, qt_translations_path

TRANSLATIONS_DIR = Path(__file__).resolve().parent / "translations"
ENGLISH = "en"


##
#  \brief Tell whether the application has a translation for a language.
#
#       Follows the lookup of QTranslator.load(): "fr_FR" also matches
#       hike_fr.qm.
#
# @param language       language code such as "fr" or "fr_FR"
# @return               True when a compiled translation file exists
#
def has_translation(language):
    parts = language.split("_")
    while parts:
        if (TRANSLATIONS_DIR / f"hike_{'_'.join(parts)}.qm").is_file():
            return True
        parts.pop()
    return False


##
#  \brief Choose the interface language from a list of preferred languages.
#
#       The first language that is English or has a translation wins;
#       English is the fallback.
#
# @param languages      preferred languages, most wanted first, such as
#                       QLocale.uiLanguages() returns ("fr-FR", "fr", "en")
# @return               language code such as "fr_FR", or "en"
#
def choose_language(languages):
    for name in languages:
        language = name.replace("-", "_")
        if language.split("_")[0].lower() == ENGLISH or has_translation(language):
            return language
    return ENGLISH


##
#  \brief Load the translators matching a language and install them.
#
#       English needs no translator. For any other language, Qt's own
#       translation (standard dialogs) and the application translation are
#       loaded when their files exist; missing files are silently skipped
#       so the interface falls back to English.
#
#       Without a language, the interface follows the user's languages
#       (LANGUAGE, then LC_ALL, LC_MESSAGES and LANG), and numbers keep the
#       system format. An explicit language also becomes the default QLocale,
#       so numbers use its decimal separator.
#
# @param app            running QApplication; translators are installed on it
# @param language       language code such as "fr" or "fr_FR"; None selects
#                       the user's languages
# @return               list of installed QTranslator objects (they must stay
#                       referenced for the application lifetime)
#
def install_translators(app, language=None):
    if language is None:
        language = choose_language(QtCore.QLocale.system().uiLanguages())
    else:
        language = language.strip()
        if language:
            QtCore.QLocale.setDefault(QtCore.QLocale(language))
    if not language or language.split("_")[0].lower() == ENGLISH:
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
