from pathlib import Path
import sys


BACKEND_DIRECTORY = str(Path(__file__).resolve().parent / "backend")
if BACKEND_DIRECTORY not in sys.path:
    sys.path.insert(0, BACKEND_DIRECTORY)

from run import app
