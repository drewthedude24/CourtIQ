"""The backend's settings. Used as config.NAME, so a test can change one in a single place."""
import os
from pathlib import Path


# The default matches docker-compose.yml, so local runs need no setup.
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://courtiq:courtiq@localhost:5432/courtiq"
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
UPLOAD_ROOT = PROJECT_ROOT / "storage" / "uploads"
RESULT_ROOT = PROJECT_ROOT / "storage" / "results"
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

ALLOWED_EXTENSIONS = {".mov", ".mp4", ".m4v"}
MAX_UPLOAD_BYTES = 1_000_000_000
# A live session whose phone has sent nothing for this long counts as stopped. Otherwise a
# phone that went away would keep its job waiting forever, and that job blocks every upload.
LIVE_SILENCE_S = 60
