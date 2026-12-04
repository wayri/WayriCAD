#!/usr/bin/env python3
"""Location-independent CLI entry point; does not launch the GUI unless asked."""
from pathlib import Path
import sys

_PKG_DIR = str(Path(__file__).resolve().parent)
if _PKG_DIR not in sys.path:
    sys.path.insert(0, _PKG_DIR)

from bomstudio.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
