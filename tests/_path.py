from __future__ import annotations

import os
import sys

_SCRIPTS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "skills", "generate", "scripts"
)
_SCRIPTS = os.path.normpath(_SCRIPTS)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)
