import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "src", ROOT / "scripts", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import os

# The secret-code gate (api/gate.py) is off in tests; tests/test_gate.py turns it on.
os.environ.setdefault("MOMO_GATE", "off")
