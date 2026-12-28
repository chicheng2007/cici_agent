"""hub_tui 测试：把 cici_agentui 加进 sys.path（便于 import agentui / hub_tui）。"""
import sys
from pathlib import Path

UI_ROOT = Path(__file__).resolve().parents[2]
if str(UI_ROOT) not in sys.path:
    sys.path.insert(0, str(UI_ROOT))
