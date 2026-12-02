# Lets `python3 -m pytest` run from the repository root as well as from this folder.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
