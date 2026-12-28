""""""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_UI_ROOT = _HERE.parent
if str(_UI_ROOT) not in sys.path:
    sys.path.insert(0, str(_UI_ROOT))

from hub_tui.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
