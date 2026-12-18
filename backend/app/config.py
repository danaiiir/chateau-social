"""Central configuration. All values come from environment variables (.env)."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]   # .../backend
REPO_DIR = BACKEND_DIR.parent                        # .../chateau-social

try:  # python-dotenv is optional (Docker passes env vars directly)
    from dotenv import load_dotenv

    load_dotenv(REPO_DIR / ".env")
    load_dotenv()  # also a .env in the current folder, if any
except ImportError:  # pragma: no cover
    pass


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _gemini_key() -> str:
    """GEMINI_API_KEY from the environment (.env locally) or, on AWS, from Secrets Manager.
    On EC2 set AWS_SECRET_ID; the instance's IAM role gives access, so no key is stored on disk."""
    key = _env("GEMINI_API_KEY", "")
    secret_id = _env("AWS_SECRET_ID", "")
    if key or not secret_id:
        return key
    try:
        import json

        import boto3

        value = boto3.client("secretsmanager", region_name=_env("AWS_REGION", "eu-central-1")) \
            .get_secret_value(SecretId=secret_id)["SecretString"]
        try:
            return json.loads(value).get("GEMINI_API_KEY", "")
        except json.JSONDecodeError:
            return value.strip()
    except Exception as exc:  # noqa: BLE001 — the app starts; /api/health shows the key is missing
        logging.getLogger(__name__).error("Could not read secret %s: %s", secret_id, exc)
        return ""


@dataclass(frozen=True)
class Settings:
    # --- Gemini ---
    gemini_api_key: str = field(default_factory=_gemini_key)
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    gemini_model_quality: str = field(default_factory=lambda: _env("GEMINI_MODEL_QUALITY", "gemini-3.8-flash"))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "gemini-embedding-001"))
    gemini_rpm: int = field(default_factory=lambda: int(_env("GEMINI_RPM", "15")))
    gemini_max_retries: int = field(default_factory=lambda: int(_env("GEMINI_MAX_RETRIES", "3")))

    # --- Storage ---
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", "postgresql://chateau:chateau@localhost:5432/chateau")
    )
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", str(BACKEND_DIR / "data"))))
    frontend_dist: Path = field(
        default_factory=lambda: Path(_env("FRONTEND_DIST", str(REPO_DIR / "frontend" / "dist")))
    )
    knowledge_base_dir: Path = field(
        default_factory=lambda: Path(_env("KNOWLEDGE_BASE_DIR", str(REPO_DIR / "knowledge_base")))
    )

    # --- Upload validation ---
    min_photos: int = field(default_factory=lambda: int(_env("MIN_PHOTOS", "10")))
    max_photos: int = field(default_factory=lambda: int(_env("MAX_PHOTOS", "60")))
    max_file_mb: float = field(default_factory=lambda: float(_env("MAX_FILE_MB", "15")))

    # --- Quality thresholds (OpenCV) ---
    min_short_side: int = field(default_factory=lambda: int(_env("MIN_SHORT_SIDE", "1080")))
    min_sharpness: float = field(default_factory=lambda: float(_env("MIN_SHARPNESS", "120")))
    duplicate_max_distance: int = field(default_factory=lambda: int(_env("DUPLICATE_MAX_DISTANCE", "5")))

    # --- Vision step ---
    vision_top_n: int = field(default_factory=lambda: int(_env("VISION_TOP_N", "40")))
    vision_batch_size: int = field(default_factory=lambda: int(_env("VISION_BATCH_SIZE", "5")))
    min_brand_fit: int = field(default_factory=lambda: int(_env("MIN_BRAND_FIT", "5")))
    review_confidence: float = field(default_factory=lambda: float(_env("REVIEW_CONFIDENCE", "0.6")))

    # --- Knowledge base (RAG) ---
    kb_embedding_dim: int = field(default_factory=lambda: int(_env("KB_EMBEDDING_DIM", "768")))
    kb_top_k: int = field(default_factory=lambda: int(_env("KB_TOP_K", "4")))
    kb_min_score: float = field(default_factory=lambda: float(_env("KB_MIN_SCORE", "0.6")))

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


settings = Settings()
