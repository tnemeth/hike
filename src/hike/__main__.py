# Command-line entry point: python3 -m hike [options]

import argparse
import os
import sys


##
#  \brief Build the command-line argument parser.
#
#       It knows two options: --lang for the interface language and --qt-api
#       to force PyQt6 or PyQt5. Both default to None when absent.
#
# @return               configured argparse.ArgumentParser
#
def build_parser():
    parser = argparse.ArgumentParser(
        prog="hike",
        description="Draw a hiking track on an OpenStreetMap map and export it as GPX.",
    )
    parser.add_argument(
        "--lang",
        metavar="CODE",
        help="interface language, e.g. 'fr' or 'en' (default: the user's languages)",
    )
    parser.add_argument(
        "--qt-api",
        choices=("pyqt6", "pyqt5"),
        help="force the Qt binding (default: PyQt5 first in a Plasma 5 session, "
        "PyQt6 first elsewhere)",
    )
    return parser


##
#  \brief Parse the command line and run the application.
#
#       The Qt binding is selected before any Qt module is imported, which
#       is why the application module is imported here and not at the top.
#
# @param argv           command-line arguments without the program name;
#                       None reads sys.argv
# @return               process exit code (0 on success)
#
def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.qt_api:
        os.environ["HIKE_QT_API"] = args.qt_api

    from hike.app import run

    return run(language=args.lang)


if __name__ == "__main__":
    sys.exit(main())
