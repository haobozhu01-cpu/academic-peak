"""Shared cache and snapshot location for both local and CI builds."""

import os
from pathlib import Path

ROOT = Path(
    os.environ.get(
        "PEAK_SOURCE_DIR", Path(__file__).resolve().parents[2] / "data" / "peak-source"
    )
)
