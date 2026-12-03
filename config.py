"""Configuration shared by local Discord and Railway deployment.
Railway mounts a persistent volume at BOWLING_DATA_DIR (normally /data).
"""
import os
from pathlib import Path
ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv('BOWLING_DATA_DIR') or (ROOT / 'data')).expanduser()
DB_PATH = DATA_DIR / 'gutter_saints.db'
DEFAULT_STAT_BUDGET = 90
MAX_STAT = 50
CREATION_MIN_STAT = 5
CREATION_MAX_STAT = 25
DEFAULT_GAMES_PER_SERIES = 3
