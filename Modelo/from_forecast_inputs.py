"""Backward-compatible entry point for running the forecast-backed optimizer."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from Modelo.run_forecast import main


if __name__ == "__main__":
    main()
