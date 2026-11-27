"""Where the notes live.

Its own module so main.py, db.py and scripts can all share it without importing
each other.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Here as well as in main.py, so a script sees the same UPLOADS_DIR the app does.
load_dotenv()

BASE_DIR = Path(__file__).parent

# On Railway, mount a Volume and set UPLOADS_DIR to its mount path so
# notes survive redeploys. Defaults to a local folder for dev.
UPLOADS_DIR = Path(os.environ.get("UPLOADS_DIR", BASE_DIR / "uploads"))

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
