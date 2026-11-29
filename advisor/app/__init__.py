"""Make `shared/` (repo root) importable when running from the advisor/ folder without Docker.

In Docker the layout is /app/app and /app/shared, so `shared` is already importable and nothing is added.
"""
import sys
from pathlib import Path

_root = Path(__file__).resolve().parents[2]
if (_root / "shared").is_dir() and str(_root) not in sys.path:
    sys.path.append(str(_root))