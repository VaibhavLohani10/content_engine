import runpy
from pathlib import Path
import sys

SCRIPT = Path(__file__).resolve().parent / "Scripts" / "run_all.py"
if not SCRIPT.exists():
    raise SystemExit(f"Missing runner: {SCRIPT}")

sys.path.insert(0, str(SCRIPT.parent))
runpy.run_path(str(SCRIPT), run_name="__main__")
