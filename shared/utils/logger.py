import logging
import sys

logger = logging.getLogger("karaoke")
logger.setLevel(logging.INFO)
logger.propagate = False  # Prevent propagation to root logger to avoid duplication

handler = logging.StreamHandler(sys.stdout)
formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(filename)s:%(lineno)d]: %(message)s")
handler.setFormatter(formatter)
logger.addHandler(handler)

# Usage: from shared.utils.logger import logger


def redact(text: str) -> str:
    """``text`` with secrets and personal data removed (not written yet)."""
    return text


def redact_access_log() -> None:
    """Redact uvicorn's own access and error logs (not written yet)."""
