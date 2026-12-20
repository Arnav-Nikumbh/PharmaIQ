"""Central paths and settings. Import this rather than hardcoding paths."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
DB_PATH = DATA_DIR / "pharmaiq.db"
CHROMA_DIR = ROOT / "chroma_db"
MODEL_DIR = ROOT / "models"

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# Maximum rows any generated query may return.
SQL_ROW_LIMIT = 200


def live_ingest_enabled(env=os.environ) -> bool:
    """Whether the sidebar's disease pills may load research while the site runs.

    Loading embeds a few hundred extracts at once, which took the app past the
    512 MB of Render's free plan and got it restarted, and anything loaded then
    is lost at the next restart anyway. So on Render (which sets RENDER=true)
    it is off, and every disease is loaded at build time instead. Set
    LIVE_INGEST=true or false to override, e.g. on a plan with more memory.
    """
    value = env.get("LIVE_INGEST")
    if value is None:
        return not env.get("RENDER")
    return value.strip().lower() in ("1", "true", "yes")


LIVE_INGEST = live_ingest_enabled()

DATA_DIR.mkdir(exist_ok=True)
RAW_DIR.mkdir(exist_ok=True)
