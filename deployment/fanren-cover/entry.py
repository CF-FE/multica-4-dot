"""Isolated Python only prepends this installation's protected source directory."""
from pathlib import Path
import runpy
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
runpy.run_path(str(here / "cover_cycle.py"), run_name="__main__")
