# Test configuration shared by all tests.
#
# Tests run without a display (offscreen platform). The Qt binding under test
# follows HIKE_QT_API, and pytest-qt is told to use the same binding.

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_API = os.environ.get("HIKE_QT_API", "").strip().lower()
if _API:
    os.environ.setdefault("PYTEST_QT_API", _API)

# Run from the source tree without installing the package.
SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
