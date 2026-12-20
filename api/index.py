from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.api.server import AegisHandler  # noqa: E402


class handler(AegisHandler):
    """Vercel Python Serverless Function entrypoint wrapping AegisHandler."""
    pass
